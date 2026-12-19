from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    owner_id: str = "samad"
    timezone: str = "Asia/Kolkata"  # calendar invites and session times
    app_base_url: str = "http://localhost:8000"
    session_secret: str = "change-me"

    google_cloud_project: str = ""
    google_cloud_location: str = "global"
    # Gemini 2.5 is closed to new projects; 3.x Flash-Lite costs the same as 2.5 Flash.
    gemini_model: str = "gemini-3.5-flash-lite"  # coordinator
    gemini_helper_model: str = "gemini-3.1-flash-lite"  # research helper (Google Search only)
    # grounded: live Google Search (needs a paid billing account, not the free trial).
    # suggested: the model proposes links from its knowledge; every link is still checked.
    research_mode: str = "grounded"
    youtube_api_key: str = ""  # restricted to youtube.googleapis.com; never commit

    google_oauth_client_id: str = ""
    google_oauth_client_secret: str = ""
    google_oauth_redirect_uri: str = "http://localhost:8000/auth/google/callback"

    repo_backend: str = "memory"  # memory | firestore
    # Required with repo_backend=firestore until tokens are KMS-encrypted (CLAUDE.md rule 6).
    firestore_emulator_host: str = ""  # e.g. localhost:8085 (scripts/firestore_emulator.sh)
    firestore_database: str = "(default)"
    mail_backend: str = "fake"  # fake | gmail
    templates_dir: Path = BACKEND_DIR / "templates"


@lru_cache
def get_settings() -> Settings:
    return Settings()
