from fastapi import APIRouter, Depends, HTTPException, status

from app.auth import get_current_user_id
from app.db import get_pool
from app.schemas import CityStatusResponse

router = APIRouter(prefix="/cities", tags=["cities"])


@router.get("/{city_id}", response_model=CityStatusResponse)
async def get_city_status(
    city_id: str,
    _user_id: str = Depends(get_current_user_id),
):
    pool = get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "select id, name, status from cities where id = $1", city_id
        )

    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="City not found."
        )

    return CityStatusResponse(id=str(row["id"]), name=row["name"], status=row["status"])
