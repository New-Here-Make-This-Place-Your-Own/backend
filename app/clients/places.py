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
    latitude: float
    longitude: float
    category: str | None
    description: str | None
    address: str | None
    source: str
    facts: dict[str, str] = field(default_factory=dict)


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
            response = await client.post(_OVERPASS_URL, data={"data": query})
            response.raise_for_status()
            data = response.json()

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


class GooglePlacesClient:
    async def search_area(self, latitude: float, longitude: float, radius_m: int) -> list[PlaceCandidate]:
        if not settings.google_places_api_key:
            raise ValueError("GOOGLE_PLACES_API_KEY is required for the google provider")
        candidates = {}
        # Nearby Search caps each request at 20 results and a 50 km radius.
        async with httpx.AsyncClient(timeout=30) as client:
            for category in ("museum", "art_gallery", "park", "tourist_attraction", "historical_landmark"):
                response = await client.post(
                    "https://places.googleapis.com/v1/places:searchNearby",
                    headers={"X-Goog-Api-Key": settings.google_places_api_key,
                             "X-Goog-FieldMask": "places.id,places.displayName,places.location,places.primaryType,places.formattedAddress,places.editorialSummary"},
                    json={"includedTypes": [category], "maxResultCount": 20,
                          "locationRestriction": {"circle": {"center": {"latitude": latitude, "longitude": longitude},
                                                             "radius": min(radius_m, 50000)}}})
                response.raise_for_status()
                for place in response.json().get("places", []):
                    location = place.get("location", {})
                    if not place.get("id") or not place.get("displayName", {}).get("text") or not location:
                        continue
                    if place["id"] in candidates:
                        continue
                    candidates[place["id"]] = PlaceCandidate(
                        external_id=place["id"], source="google", name=place["displayName"]["text"],
                        latitude=location["latitude"], longitude=location["longitude"],
                        category={"art_gallery": "gallery", "historical_landmark": "historic", "tourist_attraction": "attraction"}.get(category, category),
                        description=place.get("editorialSummary", {}).get("text"),
                        address=place.get("formattedAddress"))
        return list(candidates.values())


def get_places_client() -> PlacesClient:
    if settings.places_provider == "google":
        return GooglePlacesClient()
    return OverpassPlacesClient()
