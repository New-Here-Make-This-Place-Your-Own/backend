"""
Resolves a city: if one already exists near these coordinates, reuse it.
Otherwise create it. This is what makes "100 users type Port Louis
slightly differently" collapse to one shared city row instead of N
duplicate ones.
"""

import asyncpg

# Two geocoded results within this distance are treated as "the same
# city" — handles minor geocoding variance without merging genuinely
# different nearby towns.
_DEDUP_RADIUS_M = 15_000


async def get_or_create_city(
    conn: asyncpg.Connection,
    name: str,
    country: str,
    latitude: float,
    longitude: float,
) -> tuple[str, str, bool]:
    """Returns (city_id, status, was_created)."""

    existing = await conn.fetchrow(
        """
        select id, status
        from cities
        where ST_DWithin(
            location,
            ST_SetSRID(ST_MakePoint($1, $2), 4326)::geography,
            $3
        )
        order by ST_Distance(
            location,
            ST_SetSRID(ST_MakePoint($1, $2), 4326)::geography
        ) asc
        limit 1
        """,
        longitude,
        latitude,
        _DEDUP_RADIUS_M,
    )

    if existing:
        return str(existing["id"]), existing["status"], False

    row = await conn.fetchrow(
        """
        insert into cities (name, country, latitude, longitude, location, status)
        values ($1, $2, $3, $4, ST_SetSRID(ST_MakePoint($4, $3), 4326)::geography, 'initializing')
        returning id, status
        """,
        name,
        country,
        latitude,
        longitude,
    )
    return str(row["id"]), row["status"], True
