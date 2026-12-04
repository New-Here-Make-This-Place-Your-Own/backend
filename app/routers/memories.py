from fastapi import APIRouter, Depends, Query
from app.auth import get_current_user_id
from app.db import get_pool

router = APIRouter(tags=["memories"])

@router.get("/memories")
async def library(user_id: str = Depends(get_current_user_id), limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0)):
    async with get_pool().acquire() as conn:
        rows = await conn.fetch("""select m.id, m.caption, m.photo_path, m.latitude, m.longitude, m.is_ghost, m.created_at,
                   case when m.curator_quest_id is not null then 'curator' else dq.category end as category,
                   coalesce(dq.prompt, cq.riddle) as prompt
            from memories m
            left join user_daily_quests udq on udq.id = m.daily_quest_id
            left join daily_quests dq on dq.id = udq.quest_id
            left join curator_quests cq on cq.id = m.curator_quest_id
            where m.user_id=$1 order by m.created_at desc, m.id limit $2 offset $3""", user_id, limit, offset)
    return {"memories": [dict(row) for row in rows]}

@router.get("/ghost-notes")
async def ghost_notes(user_id: str = Depends(get_current_user_id), limit: int = Query(100, ge=1, le=200), offset: int = Query(0, ge=0)):
    async with get_pool().acquire() as conn:
        rows = await conn.fetch("""select id, caption, latitude, longitude, created_at
            from memories where is_ghost=true and latitude is not null and longitude is not null
            order by created_at desc, id limit $1 offset $2""", limit, offset)
    # Explicit allowlist also protects the response if the query is extended later.
    fields = ("id", "caption", "latitude", "longitude", "created_at")
    return {"notes": [{key: row[key] for key in fields} for row in rows]}
