"""
Populates a city's persistent POI dataset. Runs once per city, triggered
async from onboarding, not on every curator quest
request.

Per the spec: target ~100 POIs within a configurable radius (25km by default). Grid-based collection
(splitting the radius into sub-cells and merging results) is explicitly
deferred until we know Overpass actually needs it for coverage — a single
query is simpler and sufficient to start.
"""

import logging
import json

import asyncpg

from app.clients.places import PlaceCandidate, get_places_client
from app.config import settings

logger = logging.getLogger(__name__)


_TARGET_POI_COUNT = 100


async def populate_city(pool: asyncpg.Pool, city_id: str) -> None:
    try:
        async with pool.acquire() as conn:
            city = await conn.fetchrow("select latitude, longitude from cities where id = $1", city_id)
        if city is None:
            return
        latitude, longitude = city["latitude"], city["longitude"]
        candidates = await get_places_client().search_area(
            latitude=latitude, longitude=longitude, radius_m=settings.poi_search_radius_m
        )
        selected = _select_up_to_target(candidates)
        if not selected:
            raise ValueError("Discovery returned no usable places; preserving previous catalogue")

        async with pool.acquire() as conn:
            async with conn.transaction():
                # Replace the active catalogue only after discovery succeeded. Old
                # rows remain available to quest history and foreign keys.
                await conn.execute("update curated_places set active = false where city_id = $1", city_id)
                for place in selected:
                    await conn.execute(
                        """
                        insert into curated_places
                            (city_id, external_id, source, name, description,
                             category, latitude, longitude, location, address, facts)
                        values
                            ($1, $2, $3, $4, $5, $6, $7, $8,
                             ST_SetSRID(ST_MakePoint($8, $7), 4326)::geography, $9, $10::jsonb)
                        on conflict (city_id, source, external_id) do update set
                            name = excluded.name, category = excluded.category,
                            latitude = excluded.latitude, longitude = excluded.longitude, location = excluded.location,
                            description = excluded.description, address = excluded.address, facts = excluded.facts,
                            active = true
                        """,
                        city_id,
                        place.external_id,
                        place.source,
                        place.name,
                        place.description,
                        place.category,
                        place.latitude,
                        place.longitude,
                        place.address,
                        json.dumps(place.facts),
                    )

                await conn.execute(
                    "update cities set status = 'ready' where id = $1", city_id
                )

        logger.info(
            "Populated city %s with %d POIs (of %d candidates found)",
            city_id,
            len(selected),
            len(candidates),
        )
    except Exception:
        logger.exception("POI discovery failed for city %s", city_id)
        async with pool.acquire() as conn:
            await conn.execute(
                """update cities set status = case when exists (
                    select 1 from curated_places where city_id = $1 and active
                ) then 'ready' else 'failed' end where id = $1""", city_id
            )
        return


def _select_up_to_target(candidates: list[PlaceCandidate]) -> list[PlaceCandidate]:
    """
    Simple category-diverse trim to ~100. Not a quality-ranking model —
    just avoids the result set becoming 90 parks and 10 everything-else if
    one category is overrepresented in a given area.
    """
    if len(candidates) <= _TARGET_POI_COUNT:
        return candidates

    by_category: dict[str, list[PlaceCandidate]] = {}
    for c in candidates:
        by_category.setdefault(c.category or "other", []).append(c)

    selected: list[PlaceCandidate] = []
    category_lists = list(by_category.values())
    i = 0
    while len(selected) < _TARGET_POI_COUNT and any(category_lists):
        for lst in category_lists:
            if lst:
                selected.append(lst.pop(0))
                if len(selected) >= _TARGET_POI_COUNT:
                    break
        i += 1
        if i > _TARGET_POI_COUNT * 2:  # safety valve, shouldn't trigger
            break

    return selected
