"""
Curator quest pipeline, per the spec:

    User's city -> persistent POI dataset -> exclude visited -> match
    interests -> select one -> generate riddle -> persist -> show.

Selection is deterministic (no AI, no scoring model). The LLM is only
invoked once a specific POI has already been chosen — see clients/openrouter.py.
"""

from datetime import datetime, timedelta, timezone

import asyncpg
import json
import hashlib
import asyncio
import httpx
from fastapi import HTTPException
from app.clients.places import GooglePlacesClient
from app.services.enrichment import enrich_place
from app.config import settings

from app.clients.openrouter import generate_riddle

_QUEST_DURATION_DAYS = 7
_MIN_DAYS_BETWEEN_QUESTS = 7


async def get_or_issue_curator_quest(conn: asyncpg.Connection, user_id: str) -> dict:
    """
    Caller must hold the per-user advisory lock inside a transaction.

    Returns one of:
      {"quest": {...}}                              - an active quest exists or was just issued
      {"quest": None, "reason": "no_city"}          - user hasn't completed onboarding
      {"quest": None, "reason": "city_not_ready"}   - POI discovery still running
      {"quest": None, "reason": "no_eligible_places"} - no unassigned places with sufficient facts
      {"quest": None, "reason": "not_yet", "next_available_at": datetime}  - weekly cooldown
    """
    existing_active = await conn.fetchrow(
        """
        select cq.id, cq.riddle, cq.status, cq.issued_at, cq.expires_at
        from curator_quests cq
        where cq.user_id = $1 and cq.status = 'assigned' and cq.expires_at > now()
        """,
        user_id,
    )
    if existing_active:
        return {"quest": dict(existing_active)}

    prefs = await conn.fetchrow(
        "select city_id, interests from user_profiles where user_id = $1", user_id
    )
    if prefs is None or prefs["city_id"] is None:
        return {"quest": None, "reason": "no_city"}

    city = await conn.fetchrow(
        "select status from cities where id = $1", prefs["city_id"]
    )
    if city is None or city["status"] != "ready":
        return {"quest": None, "reason": "city_not_ready"}

    last_quest = await conn.fetchrow(
        """
        select issued_at from curator_quests
        where user_id = $1
        order by issued_at desc
        limit 1
        """,
        user_id,
    )
    if last_quest:
        next_available_at = last_quest["issued_at"] + timedelta(days=_MIN_DAYS_BETWEEN_QUESTS)
        if next_available_at > datetime.now(timezone.utc):
            return {"quest": None, "reason": "not_yet", "next_available_at": next_available_at}

    try:
        async with asyncio.timeout(settings.enrichment_selection_timeout_seconds):
            place = await _select_candidate_place(conn, user_id, prefs["city_id"], prefs["interests"])
    except TimeoutError as exc:
        raise HTTPException(status_code=503, detail="Place research is taking longer than expected. Please retry.") from exc
    if place is None:
        return {"quest": None, "reason": "no_eligible_places"}

    shared = await _get_or_generate_riddle(conn, place)
    riddle = shared["riddle"]

    issued_at = datetime.now(timezone.utc)
    expires_at = issued_at + timedelta(days=_QUEST_DURATION_DAYS)

    row = await conn.fetchrow(
        """
        insert into curator_quests (user_id, place_id, riddle, issued_at, expires_at, source_references)
        values ($1, $2, $3, $4, $5, $6::jsonb)
        returning id, riddle, status, issued_at, expires_at
        """,
        user_id,
        place["id"],
        riddle,
        issued_at,
        expires_at,
        shared["source_references"],
    )
    return {"quest": dict(row)}


async def _get_or_generate_riddle(conn: asyncpg.Connection, place: dict) -> dict:
    # The caller holds a transaction. A POI lock works across users/processes;
    # re-read after waiting so only the winner calls the model.
    await conn.execute("select pg_advisory_xact_lock(hashtextextended($1, 1))",
                       "place-riddle:" + str(place["id"]))
    cached = await conn.fetchrow(
        "select riddle, source_references from place_riddles where place_id = $1", place["id"])
    if cached:
        return dict(cached)
    try:
        riddle = await generate_riddle(
            name=place["name"], category=place["category"], description=place["description"],
            address=place["address"], trusted_facts=place["facts"])
    except (httpx.HTTPError, ValueError, KeyError, IndexError) as exc:
        raise HTTPException(status_code=503, detail="Unable to write a suitable riddle right now. Please retry.") from exc
    sources = json.dumps(place.get("source_references", []))
    await conn.execute(
        """insert into place_riddles (place_id, riddle, source_references, model)
           values ($1, $2, $3::jsonb, $4)""",
        place["id"], riddle, sources, settings.riddle_model)
    return {"riddle": riddle, "source_references": sources}


async def _select_candidate_place(
    conn: asyncpg.Connection, user_id: str, city_id: str, interests: list[str]
) -> dict | None:
    candidates = await conn.fetch(
        """
        select cp.id, cp.name, cp.category, cp.description, cp.address, cp.facts, cp.source, cp.external_id, pr.riddle as cached_riddle
        from curated_places cp
        left join place_riddles pr on pr.place_id = cp.id
        where cp.city_id = $1
          and cp.active = true
          and (pr.place_id is not null or cp.source = 'google' or nullif(trim(cp.description), '') is not null or
               (nullif(trim(cp.address), '') is not null and cp.facts <> '{}'::jsonb))
          and not exists (select 1 from curator_quests cq where cq.user_id = $2 and cq.place_id = cp.id)
          and not exists (
              select 1 from user_place_visits upv
              where upv.user_id = $2 and upv.place_id = cp.id
          )
        """,
        city_id,
        user_id,
    )
    if not candidates:
        return None

    candidates = [dict(c) for c in candidates]
    def affinity(place):
        groups = set((place.get("category") or "").split("|"))
        # Existing OSM labels also map to the app's interest vocabulary.
        aliases = {"museum": {"history", "culture"}, "gallery": {"art"},
                   "park": {"nature"}, "historic": {"history", "architecture"},
                   "attraction": {"culture"}, "viewpoint": {"nature", "sensory"}}
        for group in tuple(groups):
            groups.update(aliases.get(group, set()))
        return len(groups.intersection(interests or []))

    ranked = sorted(candidates, key=lambda c: (-affinity(c), hashlib.sha256(f"{user_id}:{c['id']}".encode()).hexdigest()))
    google = GooglePlacesClient()
    # Knowledge context is optional; ordinary places remain eligible using
    # current Google fields. Google details remain request-local.
    for start in range(0, min(len(ranked), 9), 3):
        batch = ranked[start:start + min(3, 9 - start)]
        async def hydrate(candidate):
            if candidate.get("cached_riddle"):
                return candidate
            if candidate.get("source") != "google":
                return candidate
            details = await google.get_details(candidate["external_id"])
            if details is None or not details.address or not details.category:
                return None
            enrichment = await enrich_place(details)
            facts = dict(details.facts or {})
            if enrichment:
                facts["sourced_facts"] = [fact.text for fact in enrichment.facts]
            return {**candidate, "name": details.name, "category": details.category,
                    "description": None, "address": details.address,
                    "facts": json.dumps(facts),
                    "source_references": list(enrichment.sources) if enrichment else []}
        hydrated = await asyncio.gather(*(hydrate(candidate) for candidate in batch), return_exceptions=True)
        for candidate in hydrated:
            if isinstance(candidate, dict):
                return candidate
        errors = [result for result in hydrated if isinstance(result, Exception)]
        if errors:
            raise HTTPException(status_code=503, detail="Place research is temporarily unavailable. Please retry.") from errors[0]
    return None
