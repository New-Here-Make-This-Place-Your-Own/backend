from pathlib import Path
from typing import Literal
from pydantic import Field

from pydantic_settings import BaseSettings, SettingsConfigDict


_BACKEND_DIR = Path(__file__).resolve().parent.parent
# Prefer the documented backend/.env; support the existing app/.env location.
_ENV_FILE = _BACKEND_DIR / ".env"
if not _ENV_FILE.is_file():
    _ENV_FILE = _BACKEND_DIR / "app" / ".env"


class Settings(BaseSettings):
    database_url: str
    # Retained for compatibility with existing .env files; not used for verification.
    supabase_jwt_secret: str = ""
    supabase_url: str = ""
    supabase_publishable_key: str = ""
    openrouter_api_key: str = ""
    photon_base_url: str = "https://photon.komoot.io"
    places_provider: Literal["overpass", "google"] = "overpass"
    google_places_api_key: str = ""
    poi_search_radius_m: int = Field(default=25000, ge=1000, le=50000)
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:8081", "http://127.0.0.1:8081"])

    model_config = SettingsConfigDict(env_file=_ENV_FILE, env_file_encoding="utf-8")


settings = Settings()
