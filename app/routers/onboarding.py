from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status

from app.auth import get_current_user_id
from app.clients.geocoding import reverse_geocode, search_places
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
        matches = await search_places(f"{body.place_name}, {body.place_country}")
        matches = [m for m in matches if m.name.casefold() == body.place_name.strip().casefold()
                   and m.country.casefold() == body.place_country.strip().casefold()]
        geocoded = min(matches, key=lambda m: (m.latitude-body.latitude)**2 + (m.longitude-body.longitude)**2) if matches else None
    else:
        geocoded = await reverse_geocode(body.latitude, body.longitude)
    if geocoded is None:
        raise HTTPException(status_code=400, detail="Couldn't resolve a canonical city. Try searching instead.")
    place_name, place_country = geocoded.name, geocoded.country

    pool = get_pool()
    async with pool.acquire() as conn:
        city_id, city_status, was_created = await get_or_create_city(
            conn,
            name=place_name,
            country=place_country,
            latitude=geocoded.latitude,
            longitude=geocoded.longitude,
        )

        await conn.execute(
            """
            insert into user_profiles
                (user_id, first_name, last_name, date_of_birth, city_id, interests, timezone)
            values ($1, $2, $3, $4, $5, $6, $7)
            on conflict (user_id) do update set
                first_name = excluded.first_name,
                last_name = excluded.last_name,
                date_of_birth = excluded.date_of_birth,
                city_id = excluded.city_id,
                interests = excluded.interests,
                timezone = excluded.timezone,
                updated_at = now()
            """,
            user_id,
            body.first_name,
            body.last_name,
            body.date_of_birth,
            city_id,
            body.interests,
            body.timezone,
        )

    if was_created or city_status == "failed":
        background_tasks.add_task(
            populate_city, pool, city_id
        )

    return OnboardingResponse(
        city_id=city_id,
        city_name=place_name,
        city_status=city_status,
    )
