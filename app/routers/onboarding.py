from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status

from app.auth import get_current_user_id
from app.clients.geocoding import reverse_geocode
from app.db import get_pool
from app.schemas import OnboardingRequest, OnboardingResponse
from app.services.city import get_or_create_city
from app.services.poi import populate_city

router = APIRouter(prefix="/users", tags=["users"])


@router.post("/onboarding", response_model=OnboardingResponse)
async def complete_onboarding(
    body: OnboardingRequest,
    background_tasks: BackgroundTasks,
    user_id: str = Depends(get_current_user_id),
):
    if body.place_name and body.place_country:
        # Client already resolved this via typeahead — use it directly.
        place_name = body.place_name
        place_country = body.place_country
    else:
        # GPS auto-detect path — reverse-geocode once to get a display name.
        geocoded = await reverse_geocode(body.latitude, body.longitude)
        if geocoded is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Couldn't determine a place name from that location. Try searching instead.",
            )
        place_name = geocoded.name
        place_country = geocoded.country

    pool = get_pool()
    async with pool.acquire() as conn:
        city_id, city_status, was_created = await get_or_create_city(
            conn,
            name=place_name,
            country=place_country,
            latitude=body.latitude,
            longitude=body.longitude,
        )

        await conn.execute(
            """
            insert into user_preferences
                (user_id, first_name, last_name, date_of_birth, city_id, interests)
            values ($1, $2, $3, $4, $5, $6)
            on conflict (user_id) do update set
                first_name = excluded.first_name,
                last_name = excluded.last_name,
                date_of_birth = excluded.date_of_birth,
                city_id = excluded.city_id,
                interests = excluded.interests,
                updated_at = now()
            """,
            user_id,
            body.first_name,
            body.last_name,
            body.date_of_birth,
            city_id,
            body.interests,
        )

    if was_created:
        background_tasks.add_task(
            populate_city, pool, city_id, body.latitude, body.longitude
        )

    return OnboardingResponse(
        city_id=city_id,
        city_name=place_name,
        city_status=city_status,
    )
