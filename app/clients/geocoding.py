"""Canonical city lookup with a fallback when the Photon demo is unavailable."""
from collections import OrderedDict
from dataclasses import dataclass
import logging
import math
import time

import httpx
from fastapi import HTTPException

from app.config import settings

logger = logging.getLogger(__name__)
_CITY_LAYERS = ["city", "town", "village", "hamlet", "locality"]
_photon_retry_at = 0.0


@dataclass(frozen=True)
class GeocodedPlace:
    name: str
    country: str
    latitude: float
    longitude: float
    region: str | None = None


_SELECTION_TTL_SECONDS = 15 * 60
_SELECTION_CACHE_LIMIT = 512
_verified_selections: OrderedDict[tuple, tuple[float, GeocodedPlace]] = OrderedDict()


def _selection_key(name: str, country: str, latitude: float, longitude: float) -> tuple:
    return (name.strip().casefold(), country.strip().casefold(), latitude, longitude)


def _remember_places(places: list[GeocodedPlace]) -> list[GeocodedPlace]:
    expires_at = time.monotonic() + _SELECTION_TTL_SECONDS
    for place in places:
        key = _selection_key(place.name, place.country, place.latitude, place.longitude)
        _verified_selections[key] = (expires_at, place)
        _verified_selections.move_to_end(key)
    while len(_verified_selections) > _SELECTION_CACHE_LIMIT:
        _verified_selections.popitem(last=False)
    return places


async def resolve_selected_place(name: str, country: str, latitude: float, longitude: float) -> GeocodedPlace | None:
    # Only reuse exact provider-issued selections, never arbitrary client coordinates.
    key = _selection_key(name, country, latitude, longitude)
    cached = _verified_selections.get(key)
    if cached and cached[0] > time.monotonic():
        return cached[1]
    _verified_selections.pop(key, None)
    matches = await search_places(f"{name}, {country}")
    matches = [place for place in matches if place.name.strip().casefold() == name.strip().casefold()
               and place.country.strip().casefold() == country.strip().casefold()]
    return min(matches, key=lambda place: (place.latitude-latitude)**2 + (place.longitude-longitude)**2) if matches else None


async def _get_json(url: str, params: dict) -> dict:
    async with httpx.AsyncClient(timeout=5) as client:
        response = await client.get(url, params=params)
        response.raise_for_status()
        data = response.json()
    if not isinstance(data, dict):
        raise ValueError("Invalid geocoder response")
    return data


async def search_places(query: str, limit: int = 5) -> list[GeocodedPlace]:
    """Typeahead and onboarding use the same provider results and coordinates."""
    global _photon_retry_at
    query = query.strip()
    if len(query) < 2:
        return []
    if time.monotonic() >= _photon_retry_at:
        try:
            data = await _get_json(settings.photon_base_url.rstrip("/") + "/api", {
                "q": query, "limit": limit, "layer": _CITY_LAYERS})
            features = data.get("features")
            if not isinstance(features, list):
                raise ValueError("Invalid Photon response")
            return _remember_places([place for feature in features if (place := _feature_to_place(feature))])
        except (httpx.HTTPError, ValueError):
            # Stop repeatedly hitting an unavailable or refusing demo instance.
            _photon_retry_at = time.monotonic() + 300
            logger.warning("Photon city search unavailable; using Open-Meteo for five minutes")
    try:
        data = await _get_json("https://geocoding-api.open-meteo.com/v1/search", {
            "name": query, "count": limit, "language": "en", "format": "json"})
        results = data.get("results", [])
        if data.get("error") or not isinstance(results, list):
            raise ValueError("Invalid Open-Meteo response")
        return _remember_places([place for item in results if isinstance(item, dict)
                and str(item.get("feature_code", "")).startswith("P")
                and (place := _validated_place(item.get("name"), item.get("country"),
                                              item.get("latitude"), item.get("longitude"), item.get("admin1")))])
    except (httpx.HTTPError, ValueError):
        raise HTTPException(status_code=503, detail="City search is temporarily unavailable. Please try again shortly.") from None


async def reverse_geocode(latitude: float, longitude: float) -> GeocodedPlace | None:
    if time.monotonic() < _photon_retry_at:
        raise HTTPException(status_code=503, detail="GPS city lookup is unavailable. Please search for your city by name.")
    try:
        data = await _get_json(settings.photon_base_url.rstrip("/") + "/reverse", {
            "lat": latitude, "lon": longitude, "layer": _CITY_LAYERS})
        features = data.get("features")
        if not isinstance(features, list):
            raise ValueError("Invalid Photon response")
        return next((place for f in features if (place := _feature_to_place(f))), None)
    except (httpx.HTTPError, ValueError):
        raise HTTPException(status_code=503, detail="GPS city lookup is unavailable. Please search for your city by name.") from None


def _validated_place(name, country, latitude, longitude, region=None) -> GeocodedPlace | None:
    if not isinstance(name, str) or not name.strip() or not isinstance(country, str) or not country.strip():
        return None
    if isinstance(latitude, bool) or isinstance(longitude, bool):
        return None
    try:
        latitude, longitude = float(latitude), float(longitude)
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(latitude) and math.isfinite(longitude) and -90 <= latitude <= 90 and -180 <= longitude <= 180):
        return None
    return GeocodedPlace(name, country, latitude, longitude, region if isinstance(region, str) else None)


def _feature_to_place(feature: dict) -> GeocodedPlace | None:
    if not isinstance(feature, dict):
        return None
    props = feature.get("properties") or {}
    geometry = feature.get("geometry") or {}
    if not isinstance(props, dict) or not isinstance(geometry, dict):
        return None
    coords = geometry.get("coordinates")
    if not isinstance(coords, list) or len(coords) != 2:
        return None
    return _validated_place(props.get("name") or props.get("city") or props.get("town"),
                            props.get("country"), coords[1], coords[0], props.get("state") or props.get("county"))
