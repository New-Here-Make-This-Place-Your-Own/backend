"""
Two distinct jobs, two distinct usage patterns:

1. Typeahead search (search_places) — called on nearly every keystroke from
   the client (debounced). Uses Photon, a geocoder built specifically for
   autocomplete. Public instance is free; Nominatim's usage policy
   explicitly discourages this rapid-fire query pattern, which is why this
   isn't built on Nominatim.

2. Reverse geocoding (reverse_geocode) — called once per onboarding, to
   turn a GPS point from the auto-detect flow into a display name. Low
   volume regardless of provider; Photon handles this too, so there's no
   need for a second provider/dependency.
"""

from dataclasses import dataclass

import httpx

_PHOTON_SEARCH_URL = "https://photon.komoot.io/api"
_PHOTON_REVERSE_URL = "https://photon.komoot.io/reverse"

_CITY_LAYERS = {"city", "town", "village", "hamlet", "locality"}


@dataclass
class GeocodedPlace:
    name: str
    country: str
    latitude: float
    longitude: float


async def search_places(query: str, limit: int = 5) -> list[GeocodedPlace]:
    """Typeahead search — called on debounced keystrokes from the client."""
    if not query or len(query.strip()) < 2:
        return []

    async with httpx.AsyncClient(timeout=5) as client:
        response = await client.get(
            _PHOTON_SEARCH_URL,
            params={"q": query, "limit": limit, "layer": list(_CITY_LAYERS)},
        )
        response.raise_for_status()
        data = response.json()

    results = []
    for feature in data.get("features", []):
        place = _feature_to_place(feature)
        if place:
            results.append(place)
    return results


async def reverse_geocode(latitude: float, longitude: float) -> GeocodedPlace | None:
    """Used once per onboarding, for the GPS auto-detect path only."""
    async with httpx.AsyncClient(timeout=5) as client:
        response = await client.get(
            _PHOTON_REVERSE_URL, params={"lat": latitude, "lon": longitude, "layer": sorted(_CITY_LAYERS)}
        )
        response.raise_for_status()
        data = response.json()

    features = data.get("features", [])
    if not features:
        return None

    return _feature_to_place(features[0])


def _feature_to_place(feature: dict) -> GeocodedPlace | None:
    props = feature.get("properties", {})
    name = props.get("name") or props.get("city") or props.get("town")
    country = props.get("country")
    coords = feature.get("geometry", {}).get("coordinates")  # [lon, lat]

    if not name or not country or not coords:
        return None

    return GeocodedPlace(
        name=name,
        country=country,
        latitude=coords[1],
        longitude=coords[0],
    )
