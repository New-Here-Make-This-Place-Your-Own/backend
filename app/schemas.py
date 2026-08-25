from datetime import date, datetime

from pydantic import BaseModel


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
