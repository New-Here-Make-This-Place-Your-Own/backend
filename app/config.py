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
    enrichment_model: str = "google/gemini-3.1-flash-lite"
    riddle_model: str = "openrouter/free"
    wikidata_match_radius_m: int = Field(default=100, ge=50, le=100)
    enrichment_timeout_seconds: float = Field(default=20, ge=1, le=60)
    enrichment_selection_timeout_seconds: float = Field(default=27, ge=1, le=90)
    enrichment_source_domains: list[str] = Field(default_factory=lambda: [
        "en.wikipedia.org", "fr.wikipedia.org", "wikidata.org"])
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:8081", "http://127.0.0.1:8081", "http://localhost:8082", "http://127.0.0.1:8082"])

    # extra="ignore": .env also holds deploy-only keys such as API_DOMAIN.
    model_config = SettingsConfigDict(env_file=_ENV_FILE, env_file_encoding="utf-8", extra="ignore")


settings = Settings()
