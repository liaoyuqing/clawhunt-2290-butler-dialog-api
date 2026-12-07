"""Application settings.

Every deployment value is read from the environment (or an optional .env file).
Secrets are never stored in the repository.
"""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "member-space-butler"
    app_version: str = "1.0.0"

    # PostgreSQL 16 (psycopg 3 driver). Override with DATABASE_URL.
    database_url: str = "postgresql+psycopg://butler_user:change_me@database.internal:5432/member_butler"
    # Redis is used for the per-member rate limit and for event fan-out.
    redis_url: str = "redis://cache.internal:6379/0"

    # Knowledge retrieval threshold. A hit below this value is not answered
    # directly; the question is turned into an AI draft for human review.
    butler_kb_threshold: float = 0.82
    butler_rate_limit_per_minute: int = 10
    butler_rate_limit_window_seconds: int = 60
    butler_rate_limit_prefix: str = "butler:rl"

    # Event channel consumed by the subscription-notification work order.
    butler_event_channel: str = "butler.events"

    # Labels recorded on generated drafts (stub provider by default).
    butler_service_provider: str = "stub-butler"
    butler_service_model: str = "stub-butler-v1"

    # Identities used by the local seed script and by clients that do not send
    # an org/site header yet. The member auth work order can override headers.
    default_org_id: str = "0f1e2d3c-4b5a-4c69-8a7b-6c5d4e3f2a10"
    default_site_id: str = "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
