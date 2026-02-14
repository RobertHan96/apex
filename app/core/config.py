from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "Claude Usage Dashboard API"
    app_version: str = "0.1.0"
    database_url: str = "sqlite:///./app.db"
    anthropic_base_url: str = "https://api.anthropic.com"
    anthropic_version: str = "2023-06-01"
    anthropic_admin_api_key: str | None = None
    claude_api_key: str | None = None
    sync_interval_minutes: int = 5
    default_sync_lookback_hours: int = 24
    timezone_name: str = "Asia/Seoul"

    jwt_secret: str = Field(default="change-me-in-env", alias="DASHBOARD_JWT_SECRET")
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60 * 12

    admin_username: str = Field(default="admin", alias="DASHBOARD_ADMIN_USERNAME")
    admin_password: str = Field(default="admin123!", alias="DASHBOARD_ADMIN_PASSWORD")

    @property
    def effective_admin_api_key(self) -> str:
        key = self.anthropic_admin_api_key or self.claude_api_key
        if not key:
            raise ValueError(
                "Missing Admin API key. Set ANTHROPIC_ADMIN_API_KEY or CLAUDE_API_KEY in .env."
            )
        return key


@lru_cache
def get_settings() -> Settings:
    return Settings()
