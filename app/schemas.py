from datetime import date, datetime

from pydantic import BaseModel


class OnboardingRequest(BaseModel):
    first_name: str
    last_name: str
    date_of_birth: date

    # Either provide place_name + place_country + latitude + longitude
    # together (the client already has these from a tapped typeahead
    # result — no server-side geocoding needed), OR provide just
    # latitude + longitude alone (the GPS auto-detect path — the server
    # reverse-geocodes to get a display name).
    place_name: str | None = None
    place_country: str | None = None
    latitude: float
    longitude: float

    interests: list[str] = []


class OnboardingResponse(BaseModel):
    city_id: str
    city_name: str
    city_status: str  # 'initializing' | 'ready' | 'failed'


class CityStatusResponse(BaseModel):
    id: str
    name: str
    status: str


class CuratorQuestOut(BaseModel):
    id: str
    riddle: str
    status: str
    issued_at: datetime
    expires_at: datetime


class CuratorQuestResponse(BaseModel):
    quest: CuratorQuestOut | None
    reason: str | None = None
    next_available_at: datetime | None = None


class CompleteCuratorRequest(BaseModel):
    photo_path: str
    caption: str | None = None
    latitude: float
    longitude: float


class CompleteCuratorResponse(BaseModel):
    memory_id: str
    status: str
    distance_meters: float


class DailyQuestOut(BaseModel):
    id: str
    prompt: str
    category: str
    status: str
    expires_at: datetime


class DailyQuestsResponse(BaseModel):
    quests: list[DailyQuestOut]
    quest_date: date


class CompleteQuestRequest(BaseModel):
    photo_path: str
    caption: str | None = None


class CompleteQuestResponse(BaseModel):
    memory_id: str
    status: str
