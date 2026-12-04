from datetime import date, datetime

from pydantic import BaseModel, Field, field_validator
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


class OnboardingRequest(BaseModel):
    first_name: str
    last_name: str
    date_of_birth: date

    # Optional city identity; the server resolves canonical provider coordinates.
    place_name: str | None = None
    place_country: str | None = None
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)

    interests: list[str] = Field(default_factory=list)
    timezone: str = "UTC"

    @field_validator("timezone")
    @classmethod
    def valid_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("Use a valid IANA timezone") from exc
        return value


class OnboardingResponse(BaseModel):
    city_id: str
    city_name: str
    city_status: str  # 'initializing' | 'ready' | 'failed'


class CityStatusResponse(BaseModel):
    id: str
    name: str
    status: str
    latitude: float | None = None
    longitude: float | None = None


class CuratorHint(BaseModel):
    kind: str
    unlocks_at: datetime
    unlocked: bool
    text: str | None = None


class CuratorQuestOut(BaseModel):
    id: str
    riddle: str
    status: str
    issued_at: datetime
    expires_at: datetime
    hints: list[CuratorHint] = []


class CuratorQuestResponse(BaseModel):
    quest: CuratorQuestOut | None
    reason: str | None = None
    next_available_at: datetime | None = None


class CompleteCuratorRequest(BaseModel):
    photo_path: str
    caption: str | None = None
    is_ghost: bool = False
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)


class CompleteCuratorResponse(BaseModel):
    memory_id: str
    status: str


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
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    photo_path: str
    caption: str | None = None
    is_ghost: bool = False


class CompleteQuestResponse(BaseModel):
    memory_id: str
    status: str
