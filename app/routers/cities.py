from uuid import UUID
from fastapi import BackgroundTasks, APIRouter, Depends, HTTPException, status

from app.auth import get_current_user_id
from app.db import get_pool
from app.schemas import CityStatusResponse
from app.services.poi import populate_city

router = APIRouter(prefix="/cities", tags=["cities"])


@router.get("/{city_id}", response_model=CityStatusResponse)
async def get_city_status(
    city_id: str,
    _user_id: str = Depends(get_current_user_id),
):
    pool = get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "select id, name, status, latitude, longitude from cities where id = $1", city_id
        )

    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="City not found."
        )

    return CityStatusResponse(id=str(row["id"]), name=row["name"], status=row["status"],
                              latitude=row["latitude"], longitude=row["longitude"])


@router.post("/{city_id}/retry-discovery", response_model=CityStatusResponse)
async def retry_city_discovery(
    city_id: UUID,
    background_tasks: BackgroundTasks,
    user_id: str = Depends(get_current_user_id),
):
    pool = get_pool()
    async with pool.acquire() as conn:
        # Atomically claim the failed city; concurrent retries cannot enqueue duplicates.
        claimed = await conn.fetchrow(
            """update cities c set status = 'initializing'
               where c.id = $1 and c.status = 'failed'
                 and exists (select 1 from user_profiles p where p.user_id = $2 and p.city_id = c.id)
               returning c.id, c.name, c.status""", city_id, user_id)
        row = claimed or await conn.fetchrow(
            """select c.id, c.name, c.status from cities c
               join user_profiles p on p.city_id = c.id
               where c.id = $1 and p.user_id = $2""", city_id, user_id)
    if row is None:
        raise HTTPException(status_code=404, detail="City not found for this user.")
    if claimed:
        background_tasks.add_task(populate_city, pool, str(city_id))
    return CityStatusResponse(id=str(row["id"]), name=row["name"], status=row["status"])
