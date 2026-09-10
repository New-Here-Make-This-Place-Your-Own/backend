"""
Curator quest pipeline, per the spec:

    User's city -> persistent POI dataset -> exclude visited -> match
    interests -> select one -> generate riddle -> persist -> show.

Selection is deterministic (no AI, no scoring model). The LLM is only
invoked once a specific POI has already been chosen — see clients/openrouter.py.
"""

from datetime import datetime, timedelta, timezone

import asyncpg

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

    place = await _select_candidate_place(conn, user_id, prefs["city_id"], prefs["interests"])
    if place is None:
        return {"quest": None, "reason": "no_eligible_places"}

    riddle = await generate_riddle(
        name=place["name"], category=place["category"], description=place["description"], address=place["address"], trusted_facts=place["facts"]
    )

    issued_at = datetime.now(timezone.utc)
    expires_at = issued_at + timedelta(days=_QUEST_DURATION_DAYS)

    row = await conn.fetchrow(
        """
        insert into curator_quests (user_id, place_id, riddle, issued_at, expires_at)
        values ($1, $2, $3, $4, $5)
        returning id, riddle, status, issued_at, expires_at
        """,
        user_id,
        place["id"],
        riddle,
        issued_at,
        expires_at,
    )
    return {"quest": dict(row)}


async def _select_candidate_place(
    conn: asyncpg.Connection, user_id: str, city_id: str, interests: list[str]
) -> dict | None:
    candidates = await conn.fetch(
        """
        select cp.id, cp.name, cp.category, cp.description, cp.address, cp.facts
        from curated_places cp
        where cp.city_id = $1
          and cp.active = true
          and (nullif(trim(cp.description), '') is not null or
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
    preferred = [c for c in candidates if c["category"] in interests]
    pool = preferred or candidates

    # Deterministic pick: first by id ordering keeps this stable/testable
    # rather than random — swap for random.choice(pool) if variety across
    # repeated test runs matters more than reproducibility to you.
    return sorted(pool, key=lambda c: c["id"])[0]
