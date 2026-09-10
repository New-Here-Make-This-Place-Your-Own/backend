from datetime import date, datetime, timedelta, time, timezone
from zoneinfo import ZoneInfo


def daily_period(now: datetime, timezone_name: str) -> tuple[date, datetime]:
    local = now.astimezone(ZoneInfo(timezone_name))
    quest_date = local.date()
    if local.hour < 8:
        quest_date -= timedelta(days=1)
    expires = datetime.combine(quest_date + timedelta(days=1), time(8), local.tzinfo)
    return quest_date, expires.astimezone(timezone.utc)
