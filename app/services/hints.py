"""Curator riddle hints that unlock over the quest's week.

Hints never name the place or return its coordinates. The distance hint is
banded and only computed when the client sends its own position.
"""

from datetime import datetime, timedelta
from math import asin, atan2, cos, degrees, radians, sin, sqrt

CATEGORY_DAYS = 1
DIRECTION_DAYS = 3
WARMTH_DAYS = 5

_CATEGORY_PHRASES = {
    "history": "It's somewhere with a long past.",
    "historic": "It's somewhere with a long past.",
    "museum": "It's somewhere with a long past.",
    "art": "It's a place made for art.",
    "gallery": "It's a place made for art.",
    "nature": "It's somewhere green or close to the water.",
    "park": "It's somewhere green or close to the water.",
    "viewpoint": "It's somewhere with a view.",
    "culture": "It's a landmark people gather around.",
    "attraction": "It's a landmark people gather around.",
    "architecture": "It's a building worth looking up at.",
    "food": "It's somewhere to eat or drink.",
}
_COMPASS = ["north", "north-east", "east", "south-east", "south", "south-west", "west", "north-west"]


def distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = radians(lat1), radians(lat2)
    dp, dl = p2 - p1, radians(lon2 - lon1)
    a = sin(dp / 2) ** 2 + cos(p1) * cos(p2) * sin(dl / 2) ** 2
    return 2 * 6_371_000 * asin(sqrt(a))


def bearing(lat1: float, lon1: float, lat2: float, lon2: float) -> str:
    p1, p2, dl = radians(lat1), radians(lat2), radians(lon2 - lon1)
    angle = degrees(atan2(sin(dl) * cos(p2), cos(p1) * sin(p2) - sin(p1) * cos(p2) * cos(dl)))
    return _COMPASS[round(((angle + 360) % 360) / 45) % 8]


def category_text(category: str | None) -> str:
    for group in (category or "").split("|"):
        phrase = _CATEGORY_PHRASES.get(group.strip().lower())
        if phrase:
            return phrase
    return "It's a place locals walk past every day."


def direction_text(place: tuple[float, float], centre: tuple[float, float]) -> str:
    metres = distance_m(*centre, *place)
    if metres < 500:
        return "It's close to the city centre."
    km = max(0.5, round(metres / 500) * 0.5)
    shown = f"{km:g}"
    return f"It's about {shown} km {bearing(*centre, *place)} of the city centre."


def warmth_text(place: tuple[float, float], user: tuple[float, float]) -> str:
    metres = distance_m(*user, *place)
    if metres < 150:
        return "You're standing right next to it."
    if metres < 500:
        return "Very warm: less than 500 m away."
    if metres < 1000:
        return "Warm: less than 1 km away."
    if metres < 3000:
        return "Getting warmer: 1 to 3 km away."
    return "Cold: more than 3 km away."


def build_hints(
    issued_at: datetime,
    now: datetime,
    category: str | None,
    place: tuple[float, float] | None,
    centre: tuple[float, float] | None,
    user: tuple[float, float] | None = None,
) -> list[dict]:
    """Return every hint in unlock order; locked hints carry no text."""
    schedule = [("category", CATEGORY_DAYS), ("direction", DIRECTION_DAYS), ("warmth", WARMTH_DAYS)]
    hints = []
    for kind, days in schedule:
        unlocks_at = issued_at + timedelta(days=days)
        unlocked = now >= unlocks_at
        text = None
        if unlocked:
            if kind == "category":
                text = category_text(category)
            elif kind == "direction" and place and centre:
                text = direction_text(place, centre)
            elif kind == "warmth" and place:
                text = warmth_text(place, user) if user else None
        hints.append({"kind": kind, "unlocks_at": unlocks_at, "unlocked": unlocked, "text": text})
    return hints
