from fastapi import APIRouter, Depends, Query

from app.auth import get_current_user_id
from app.clients.geocoding import search_places

router = APIRouter(prefix="/places", tags=["places"])


@router.get("/search")
async def search(
    q: str = Query(..., min_length=2, description="Debounce this client-side — see note below"),
    _user_id: str = Depends(get_current_user_id),
):
    """
    Typeahead search for the onboarding "Which place are you exploring?"
    screen. The client should debounce calls to this (e.g. 300-400ms after
    the user stops typing) rather than firing on every keystroke — both to
    be a good citizen of the free Photon instance, and because it avoids a
    flood of in-flight requests racing each other on a fast typer.

    Returns full place data (name, country, lat, lon) per result — once the
    user taps one, send it straight to /users/onboarding. The server resolves canonical city coordinates during onboarding.
    """
    results = await search_places(q)
    return {
        "results": [
            {
                "name": r.name,
                "country": r.country,
                "region": r.region,
                "latitude": r.latitude,
                "longitude": r.longitude,
            }
            for r in results
        ]
    }
