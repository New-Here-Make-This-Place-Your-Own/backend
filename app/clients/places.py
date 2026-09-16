"""
Abstraction around an external "find POIs near this point" provider.

The rest of the app only ever sees PlaceCandidate — if you swap providers
later (e.g. move to Google Places for better coverage in a region OSM is
sparse in), you change this file only, not POIService or anything upstream
of it.

Default implementation uses Overpass API (OpenStreetMap) — free, no API
key, global coverage (though density varies by region). Public instances
are shared/rate-limited infrastructure, so this is fine for MVP volume but
worth knowing if it ever needs to be swapped for a paid provider.
"""

from dataclasses import dataclass, field
from typing import Protocol
from app.config import settings

import httpx

_OVERPASS_URL = "https://overpass-api.de/api/interpreter"

# Per the spec: museum, landmark, historic site, park, viewpoint, gallery,
# cultural attraction, architecture, tourist attraction. Mapped to the OSM
# tags that actually carry this information.
_QUERY_TEMPLATE = """
[out:json][timeout:60];
(
  node["tourism"~"^(museum|gallery|viewpoint|attraction|artwork)$"](around:{radius},{lat},{lon});
  way["tourism"~"^(museum|gallery|viewpoint|attraction|artwork)$"](around:{radius},{lat},{lon});
  node["historic"](around:{radius},{lat},{lon});
  way["historic"](around:{radius},{lat},{lon});
  node["leisure"="park"](around:{radius},{lat},{lon});
  way["leisure"="park"](around:{radius},{lat},{lon});
);
out center 300;
"""


@dataclass
class PlaceCandidate:
    external_id: str
    name: str
    latitude: float | None
    longitude: float | None
    category: str | None
    description: str | None
    address: str | None
    source: str
    facts: dict[str, object] = field(default_factory=dict)
    website_uri: str | None = None


class PlacesClient(Protocol):
    async def search_area(self, latitude: float, longitude: float, radius_m: int) -> list[PlaceCandidate]: ...


class OverpassPlacesClient:
    async def search_area(
        self,
        latitude: float,
        longitude: float,
        radius_m: int,
    ) -> list[PlaceCandidate]:
        query = _QUERY_TEMPLATE.format(radius=radius_m, lat=latitude, lon=longitude)

        async with httpx.AsyncClient(timeout=70) as client:
            response = await client.post(
                _OVERPASS_URL, content=query,
                headers={"User-Agent": "NewHere/1.0 (city exploration app)",
                         "Accept": "application/json", "Content-Type": "text/plain; charset=utf-8"},
            )
            response.raise_for_status()
            data = response.json()
            if not isinstance(data, dict) or not isinstance(data.get("elements"), list) or data.get("remark"):
                raise ValueError("Overpass returned an incomplete POI result")

        candidates: list[PlaceCandidate] = []
        seen_ids: set[str] = set()

        for element in data.get("elements", []):
            tags = element.get("tags", {})
            name = tags.get("name")
            if not name:
                continue  # unnamed POIs aren't useful as quest destinations

            external_id = f"{element['type']}/{element['id']}"
            if external_id in seen_ids:
                continue
            seen_ids.add(external_id)

            if element["type"] == "node":
                lat, lon = element.get("lat"), element.get("lon")
            else:
                center = element.get("center", {})
                lat, lon = center.get("lat"), center.get("lon")

            if lat is None or lon is None:
                continue

            category = (
                tags.get("tourism") or tags.get("historic") or tags.get("leisure")
            )

            candidates.append(
                PlaceCandidate(
                    external_id=external_id,
                    name=name,
                    latitude=lat,
                    longitude=lon,
                    category=category,
                    description=tags.get("description"),
                    address=tags.get("addr:full") or ", ".join(tags[k] for k in ("addr:housenumber", "addr:street", "addr:city") if tags.get(k)) or None,
                    facts={k: tags[k] for k in ("historic", "operator", "architect", "start_date", "building:architecture", "heritage", "artwork_type", "artist_name") if tags.get(k)},
                    source="osm",
                )
            )

        return candidates


# The category labels below belong to the app; they record which discovery
# searches found an ID, not a permanent copy of Google's place content.
_GOOGLE_SEARCH_GROUPS = {
    "history": ["museum", "historical_landmark", "castle", "monument", "historical_place", "history_museum"],
    "art": ["art_gallery", "performing_arts_theater", "sculpture"],
    "nature": ["adventure_sports_center", "marina", "hiking_area", "national_park", "vineyard", "water_park", "planetarium", "zoo", "park", "botanical_garden", "beach", "scenic_spot", "lake", "river", "nature_preserve"],
    "culture": ["cultural_center", "tourist_attraction", "cultural_landmark", "monument", "fountain"],
    "architecture": ["cultural_landmark", "historical_place", "castle"],
    "food": ["market", "cafe", "restaurant", "deli", "bar", "winery"],
}


class GooglePlacesClient:
    async def search_area(self, latitude: float, longitude: float, radius_m: int) -> list[PlaceCandidate]:
        if not settings.google_places_api_key:
            raise ValueError("GOOGLE_PLACES_API_KEY is required for the google provider")
        candidates = {}
        async with httpx.AsyncClient(timeout=30) as client:
            for category, types in _GOOGLE_SEARCH_GROUPS.items():
                response = await client.post(
                    "https://places.googleapis.com/v1/places:searchNearby",
                    headers={"X-Goog-Api-Key": settings.google_places_api_key,
                             "X-Goog-FieldMask": "places.id"},
                    json={"includedTypes": types, "maxResultCount": 20, "languageCode": "en",
                          "rankPreference": "POPULARITY",
                          "locationRestriction": {"circle": {"center": {"latitude": latitude, "longitude": longitude},
                                                             "radius": min(radius_m, 50000)}}})
                response.raise_for_status()
                data = response.json()
                if not isinstance(data, dict) or not isinstance(data.get("places", []), list):
                    raise ValueError("Invalid Google discovery response")
                for place in data.get("places", []):
                    external_id = place.get("id") if isinstance(place, dict) else None
                    if not isinstance(external_id, str) or not external_id:
                        continue
                    if external_id in candidates:
                        existing = candidates[external_id]
                        existing.category = "|".join(sorted(set(existing.category.split("|")) | {category}))
                    else:
                        # Only IDs and our own search labels are persisted. Fresh details
                        # are fetched at selection time, not cached as an owned dataset.
                        candidates[external_id] = PlaceCandidate(
                            external_id, "Google place", None, None, category, None, None, "google")
        return list(candidates.values())

    async def get_details(self, external_id: str) -> PlaceCandidate | None:
        from urllib.parse import quote
        async with httpx.AsyncClient(timeout=8) as client:
            response = await client.get(
                "https://places.googleapis.com/v1/places/" + quote(external_id, safe=""),
                headers={"X-Goog-Api-Key": settings.google_places_api_key,
                         "X-Goog-FieldMask": "id,displayName,location,primaryType,types,formattedAddress,businessStatus,websiteUri"},
                params={"languageCode": "en"})
            if response.status_code == 404:
                return None
            response.raise_for_status()
            place = response.json()
        if not isinstance(place, dict) or place.get("businessStatus") in ("CLOSED_PERMANENTLY", "CLOSED_TEMPORARILY"):
            return None
        location = place.get("location") or {}
        name = (place.get("displayName") or {}).get("text")
        lat, lon = location.get("latitude"), location.get("longitude")
        if not name or not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)) or not (-90 <= lat <= 90 and -180 <= lon <= 180):
            return None
        types = [t for t in place.get("types", []) if t not in ("point_of_interest", "establishment")]
        facts = {"types": types} if types else {}
        return PlaceCandidate(
            external_id, name, lat, lon, place.get("primaryType") or next(iter(types), None),
            None, place.get("formattedAddress"), "google", facts, website_uri=place.get("websiteUri"))


def get_places_client() -> PlacesClient:
    if settings.places_provider == "google":
        return GooglePlacesClient()
    return OverpassPlacesClient()
