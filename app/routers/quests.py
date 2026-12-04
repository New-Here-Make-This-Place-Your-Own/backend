import random
from datetime import datetime, timezone

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.auth import get_current_user_id
from app.db import get_pool
from app.schemas import (
    CompleteCuratorRequest,
    CompleteCuratorResponse,
    CompleteQuestRequest,
    CompleteQuestResponse,
    CuratorQuestOut,
    CuratorQuestResponse,
    DailyQuestOut,
    DailyQuestsResponse,
)
from app.services.quest_time import daily_period
from app.services.curator import get_or_issue_curator_quest
from app.services.hints import build_hints

router = APIRouter(prefix="/quests", tags=["quests"])



@router.get("/daily", response_model=DailyQuestsResponse)
async def get_daily_quests(user_id: str = Depends(get_current_user_id)):
    pool = get_pool()
    async with pool.acquire() as conn:
        async with conn.transaction():
            await conn.execute("select pg_advisory_xact_lock(hashtextextended($1, 0))", user_id)
            profile = await conn.fetchrow("select timezone from user_profiles where user_id = $1", user_id)
            quest_date, expires_at = daily_period(datetime.now(timezone.utc), profile["timezone"] if profile else "UTC")
            query = """
                select udq.id, dq.prompt, dq.category, udq.status, udq.expires_at
                from user_daily_quests udq join daily_quests dq on dq.id = udq.quest_id
                where udq.user_id = $1 and udq.quest_date = $2
                order by udq.issued_at, udq.id
            """
            existing = await conn.fetch(query, user_id, quest_date)
            if len(existing) < 2:
                selected = await _select_two_quests(conn, user_id)
                for quest in selected[:2 - len(existing)]:
                    await conn.execute(
                        """insert into user_daily_quests (user_id, quest_id, quest_date, expires_at)
                           values ($1, $2, $3, $4)""", user_id, quest["id"], quest_date, expires_at)
            rows = await conn.fetch(query, user_id, quest_date)
    return DailyQuestsResponse(quests=[DailyQuestOut(**{**dict(r), "id": str(r["id"])}) for r in rows], quest_date=quest_date)


async def _select_two_quests(conn: asyncpg.Connection, user_id: str) -> list[dict]:
    prefs_row = await conn.fetchrow(
        "select interests from user_profiles where user_id = $1", user_id
    )
    interests = prefs_row["interests"] if prefs_row else []

    assigned_ids = {
        r["quest_id"]
        for r in await conn.fetch(
            """
            select quest_id from user_daily_quests
            where user_id = $1
            """,
            user_id,
        )
    }

    library = await conn.fetch(
        "select id, prompt, category from daily_quests where active = true"
    )
    available = [dict(q) for q in library if q["id"] not in assigned_ids]

    if not available:
        return []

    preferred = [q for q in available if q["category"] in interests]
    pool_to_pick_from = preferred if len(preferred) >= 2 else available

    random.shuffle(pool_to_pick_from)

    first = pool_to_pick_from[0]
    second = next(
        (q for q in pool_to_pick_from[1:] if q["category"] != first["category"]),
        None,
    )
    if second is None:
        # Not enough category diversity available — fall back to any second pick.
        remaining = [q for q in pool_to_pick_from[1:] if q["id"] != first["id"]]
        second = remaining[0] if remaining else None

    return [first, second] if second else [first]


@router.post("/daily/{quest_id}/complete", response_model=CompleteQuestResponse)
async def complete_daily_quest(
    quest_id: str,
    body: CompleteQuestRequest,
    user_id: str = Depends(get_current_user_id),
):
    pool = get_pool()

    async with pool.acquire() as conn:
        async with conn.transaction():
            quest_row = await conn.fetchrow(
                """
                select id, status from user_daily_quests
                where id = $1 and user_id = $2 for update
                """,
                quest_id,
                user_id,
            )

            if quest_row is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Quest not found for this user.",
                )

            if quest_row["status"] == "completed":
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Quest already completed.",
                )

            await conn.execute(
                """
                update user_daily_quests
                set status = 'completed', completed_at = now()
                where id = $1 and user_id = $2
                """,
                quest_id,
                user_id,
            )

            memory_row = await conn.fetchrow(
                """
                insert into memories (user_id, daily_quest_id, photo_path, caption, latitude, longitude, is_ghost)
                values ($1, $2, $3, $4, $5, $6, $7)
                returning id
                """,
                user_id,
                quest_id,
                body.photo_path,
                body.caption,
                body.latitude,
                body.longitude,
                body.is_ghost,
            )

    return CompleteQuestResponse(memory_id=str(memory_row["id"]), status="completed")


@router.get("/curator", response_model=CuratorQuestResponse)
async def get_curator_quest(
    user_id: str = Depends(get_current_user_id),
    latitude: float | None = Query(None, ge=-90, le=90),
    longitude: float | None = Query(None, ge=-180, le=180),
):
    pool = get_pool()
    async with pool.acquire() as conn:
        async with conn.transaction():
            await conn.execute("select pg_advisory_xact_lock(hashtextextended($1, 0))", user_id)
            result = await get_or_issue_curator_quest(conn, user_id)
            quest = result.get("quest")
            hint_row = None
            if quest:
                hint_row = await conn.fetchrow(
                    """select cp.category, cp.latitude as place_lat, cp.longitude as place_lon,
                              c.latitude as city_lat, c.longitude as city_lon
                       from curator_quests cq
                       join curated_places cp on cp.id = cq.place_id
                       left join cities c on c.id = cp.city_id
                       where cq.id = $1""", quest["id"])

    hints = []
    if quest and hint_row:
        user = (latitude, longitude) if latitude is not None and longitude is not None else None
        centre = (hint_row["city_lat"], hint_row["city_lon"]) if hint_row["city_lat"] is not None else None
        hints = build_hints(quest["issued_at"], datetime.now(timezone.utc), hint_row["category"],
                            (hint_row["place_lat"], hint_row["place_lon"]), centre, user)
    return CuratorQuestResponse(
        quest=CuratorQuestOut(**{**quest, "id": str(quest["id"]), "hints": hints}) if quest else None,
        reason=result.get("reason"),
        next_available_at=result.get("next_available_at"),
    )


@router.post("/curator/{quest_id}/complete", response_model=CompleteCuratorResponse)
async def complete_curator_quest(
    quest_id: str,
    body: CompleteCuratorRequest,
    user_id: str = Depends(get_current_user_id),
):
    pool = get_pool()

    async with pool.acquire() as conn:
        async with conn.transaction():
            quest_row = await conn.fetchrow(
                """
                select cq.id, cq.status, cq.place_id, cp.latitude, cp.longitude,
                       ST_Distance(
                           cp.location,
                           ST_SetSRID(ST_MakePoint($3, $4), 4326)::geography
                       ) as distance_meters
                from curator_quests cq
                join curated_places cp on cp.id = cq.place_id
                where cq.id = $1 and cq.user_id = $2 for update of cq
                """,
                quest_id,
                user_id,
                body.longitude,
                body.latitude,
            )

            if quest_row is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Curator quest not found for this user.",
                )

            if quest_row["status"] == "completed":
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Quest already completed.",
                )

            await conn.execute(
                """
                update curator_quests
                set status = 'completed', completed_at = now()
                where id = $1 and user_id = $2
                """,
                quest_id,
                user_id,
            )

            await conn.execute(
                """
                insert into user_place_visits (user_id, place_id, latitude, longitude)
                values ($1, $2, $3, $4)
                on conflict (user_id, place_id) do nothing
                """,
                user_id,
                quest_row["place_id"],
                body.latitude,
                body.longitude,
            )

            memory_row = await conn.fetchrow(
                """
                insert into memories (user_id, curator_quest_id, photo_path, caption, latitude, longitude, is_ghost)
                values ($1, $2, $3, $4, $5, $6, $7)
                returning id
                """,
                user_id,
                quest_id,
                body.photo_path,
                body.caption,
                body.latitude,
                body.longitude,
                body.is_ghost,
            )

    return CompleteCuratorResponse(
        memory_id=str(memory_row["id"]),
        status="completed",
    )


@router.get("/past")
async def get_past_quests(
    user_id: str = Depends(get_current_user_id),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
):
    async with get_pool().acquire() as conn:
        rows = await conn.fetch(
            """select id, kind, category, prompt, status, issued_at, expires_at from (
                select udq.id, 'daily' as kind, dq.category, dq.prompt, udq.status, udq.issued_at, udq.expires_at
                from user_daily_quests udq join daily_quests dq on dq.id = udq.quest_id
                where udq.user_id = $1 and udq.expires_at <= now()
                union all
                select id, 'curator', 'curator', riddle, status, issued_at, expires_at
                from curator_quests where user_id = $1 and expires_at <= now()
            ) history order by expires_at desc, id limit $2 offset $3""", user_id, limit, offset)
    return {"quests": [dict(row) for row in rows]}
