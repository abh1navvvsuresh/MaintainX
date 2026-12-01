"""Application settings, loaded from environment variables / backend/.env."""

from functools import lru_cache
from pathlib import Path

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# backend/ directory, so settings resolve the same way whatever the working directory.
BACKEND_DIR = Path(__file__).resolve().parents[2]
_DEV_SECRET = "dev-only-secret-change-me-in-production-0000"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "MaintainX AI"
    environment: str = "development"  # development | test | production
    api_prefix: str = "/api/v1"

    # SQLite keeps local development dependency-free. Docker Compose overrides this
    # with PostgreSQL + TimescaleDB.
    database_url: str = "sqlite:///./maintainx.db"
    redis_url: str | None = None

    secret_key: str = _DEV_SECRET
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 480
    cookie_name: str = "mx_session"
    cookie_secure: bool = False

    cors_origins: list[str] = ["http://localhost:3000", "http://127.0.0.1:3000"]

    login_rate_limit_attempts: int = 10
    login_rate_limit_window_seconds: int = 60

    # Live telemetry runtime (simulator + ingest) inside the API process.
    telemetry_runtime_enabled: bool = True
    simulator_tick_seconds: float = 1.0

    # Language model used by the agents and the copilot. "demo" uses no model: wording is
    # templated from the retrieved evidence. "anthropic" calls Claude through the Anthropic
    # SDK (credentials from ANTHROPIC_API_KEY or an `ant auth login` profile) and is billed.
    llm_provider: str = "demo"
    llm_model: str = "claude-opus-5-5"
    llm_effort: str = "medium"

    # Requests per minute per client across the API (login has its own stricter limit).
    api_rate_limit_per_minute: int = 600

    # Password given to the seeded demo accounts. Only read by the seed script.
    demo_user_password: str | None = None

    @model_validator(mode="after")
    def _anchor_sqlite_path(self) -> "Settings":
        prefix = "sqlite:///./"
        if self.database_url.startswith(prefix):
            self.database_url = f"sqlite:///{(BACKEND_DIR / self.database_url[len(prefix):]).as_posix()}"
        return self

    @model_validator(mode="after")
    def _require_real_secret_in_production(self) -> "Settings":
        if self.environment == "production" and self.secret_key == _DEV_SECRET:
            raise ValueError("SECRET_KEY must be set to a unique value in production")
        return self

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")


@lru_cache
def get_settings() -> Settings:
    return Settings()
