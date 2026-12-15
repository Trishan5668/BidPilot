from functools import lru_cache

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "BidPilot AI API"
    app_env: str = "development"
    secret_key: str = ""
    database_url: str = "sqlite:///./bidpilot.db"
    frontend_origins: list[str] = ["http://localhost:3000"]
    access_token_minutes: int = 15
    refresh_token_days: int = 14

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    @field_validator("secret_key")
    @classmethod
    def validate_secret_key(cls, value: str) -> str:
        if len(value) < 32:
            raise ValueError("SECRET_KEY must contain at least 32 characters")
        return value

    @field_validator("access_token_minutes")
    @classmethod
    def validate_access_token_minutes(cls, value: int) -> int:
        if value < 1:
            raise ValueError("ACCESS_TOKEN_MINUTES must be positive")
        return value

    @field_validator("refresh_token_days")
    @classmethod
    def validate_refresh_token_days(cls, value: int) -> int:
        if value < 1:
            raise ValueError("REFRESH_TOKEN_DAYS must be positive")
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
