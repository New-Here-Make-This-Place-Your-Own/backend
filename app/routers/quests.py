"""
Daily quest endpoints.

Selection logic (deterministic, per the spec — no ML, no scoring):

    1. Load the user's onboarding preferences.
    2. Load every quest_id the user has ever completed (so we never repeat).
    3. Load the active quest library, minus completed quests.
    4. Prefer quests matching onboarding interests; fall back to the general
       library if there aren't enough preferred ones.
    5. Pick 2, avoiding two quests from the same category where possible.
    6. Persist the assignment for today. If a concurrent request already
       persisted one (race condition), the unique index on
       (user_id, quest_date) rejects the second insert — we catch that and
       just return the row that won.
"""

import random
from datetime import date, datetime, timedelta, timezone

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.auth import get_current_user_id
from app.db import get_pool
from app.schemas import (
    CompleteQuestRequest,
    CompleteQuestResponse,
    DailyQuestOut,
    DailyQuestsResponse,
)

router = APIRouter(prefix="/quests", tags=["quests"])


@router.get("/daily", response_model=DailyQuestsResponse)
async def get_daily_quests(
    user_id: str = Depends(get_current_user_id),
    local_date: date | None = Query(
        default=None,
        description=(
            "The user's current local date (client computes this off the "
            "08:00 local refresh boundary). Defaults to server UTC date if "
            "omitted — fine for early testing, but the client should pass "
            "this explicitly once the reset-timer UI is built."
        ),
    ),
):
    quest_date = local_date or datetime.now(timezone.utc).date()
    pool = get_pool()

    async with pool.acquire() as conn:
        existing = await conn.fetch(
            """
            select udq.id, dq.prompt, dq.category, udq.status, udq.expires_at
            from user_daily_quests udq
            join daily_quests dq on dq.id = udq.quest_id
            where udq.user_id = $1 and udq.quest_date = $2
            order by udq.issued_at asc
            """,
            user_id,
            quest_date,
        )

        if existing:
            return DailyQuestsResponse(
                quests=[
                    DailyQuestOut(
                        id=str(row["id"]),
                        prompt=row["prompt"],
                        category=row["category"],
                        status=row["status"],
                        expires_at=row["expires_at"],
                    )
                    for row in existing
                ],
                quest_date=quest_date,
            )

        selected = await _select_two_quests(conn, user_id)

        expires_at = datetime.combine(
            quest_date + timedelta(days=1), datetime.min.time(), tzinfo=timezone.utc
        )

        inserted_rows = []
        for quest in selected:
            try:
                row = await conn.fetchrow(
                    """
                    insert into user_daily_quests
                        (user_id, quest_id, quest_date, expires_at)
                    values ($1, $2, $3, $4)
                    returning id, status, expires_at
                    """,
                    user_id,
                    quest["id"],
                    quest_date,
                    expires_at,
                )
                inserted_rows.append(
                    {
                        "id": row["id"],
                        "prompt": quest["prompt"],
                        "category": quest["category"],
                        "status": row["status"],
                        "expires_at": row["expires_at"],
                    }
                )
            except asyncpg.UniqueViolationError:
                # Another request beat us to it for this user_date pair.
                # Someone else already inserted today's quests — fetch and
                # return those instead of erroring.
                existing = await conn.fetch(
                    """
                    select udq.id, dq.prompt, dq.category, udq.status, udq.expires_at
                    from user_daily_quests udq
                    join daily_quests dq on dq.id = udq.quest_id
                    where udq.user_id = $1 and udq.quest_date = $2
                    order by udq.issued_at asc
                    """,
                    user_id,
                    quest_date,
                )
                return DailyQuestsResponse(
                    quests=[
                        DailyQuestOut(
                            id=str(row["id"]),
                            prompt=row["prompt"],
                            category=row["category"],
                            status=row["status"],
                            expires_at=row["expires_at"],
                        )
                        for row in existing
                    ],
                    quest_date=quest_date,
                )

        return DailyQuestsResponse(
            quests=[
                DailyQuestOut(
                    id=str(r["id"]),
                    prompt=r["prompt"],
                    category=r["category"],
                    status=r["status"],
                    expires_at=r["expires_at"],
                )
                for r in inserted_rows
            ],
            quest_date=quest_date,
        )


async def _select_two_quests(conn: asyncpg.Connection, user_id: str) -> list[dict]:
    prefs_row = await conn.fetchrow(
        "select interests from user_preferences where user_id = $1", user_id
    )
    interests = prefs_row["interests"] if prefs_row else []

    completed_ids = {
        r["quest_id"]
        for r in await conn.fetch(
            """
            select quest_id from user_daily_quests
            where user_id = $1 and status = 'completed'
            """,
            user_id,
        )
    }

    library = await conn.fetch(
        "select id, prompt, category from daily_quests where active = true"
    )
    available = [dict(q) for q in library if q["id"] not in completed_ids]

    if not available:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="No quests available — the user has exhausted the library.",
        )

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
        second = remaining[0] if remaining else first

    return [first, second]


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
                where id = $1 and user_id = $2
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
                where id = $1
                """,
                quest_id,
            )

            memory_row = await conn.fetchrow(
                """
                insert into memories (user_id, daily_quest_id, photo_path, caption)
                values ($1, $2, $3, $4)
                returning id
                """,
                user_id,
                quest_id,
                body.photo_path,
                body.caption,
            )

    return CompleteQuestResponse(memory_id=str(memory_row["id"]), status="completed")
