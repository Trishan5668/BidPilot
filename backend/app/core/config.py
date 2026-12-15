from pathlib import Path
from functools import lru_cache
from typing import Literal

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "BidPilot AI API"
    app_env: str = "development"
    secret_key: str = ""
    database_url: str = "sqlite:///./bidpilot.db"
    frontend_origins: list[str] = ["http://localhost:3000"]
    access_token_minutes: int = 15
    refresh_token_days: int = 14
    storage_backend: Literal["local", "s3"] = "local"
    storage_local_root: Path = Path("./private_storage")
    storage_bucket: str | None = None
    storage_endpoint_url: str | None = None
    storage_region: str = "us-east-1"
    storage_access_key: str | None = None
    storage_secret_key: str | None = None
    max_upload_bytes: int = 15 * 1024 * 1024

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    @field_validator("app_env")
    @classmethod
    def validate_app_env(cls, value: str) -> str:
        normalized = value.strip().lower()
        if normalized not in {"development", "test", "production"}:
            raise ValueError("APP_ENV must be development, test, or production")
        return normalized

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

    @field_validator("max_upload_bytes")
    @classmethod
    def validate_max_upload_bytes(cls, value: int) -> int:
        if value < 1024:
            raise ValueError("MAX_UPLOAD_BYTES must be at least 1024")
        return value

    @model_validator(mode="after")
    def validate_storage_configuration(self) -> "Settings":
        if self.app_env == "production" and self.storage_backend != "s3":
            raise ValueError("Production deployments must use private S3-compatible storage")
        if self.storage_backend == "s3":
            required = {
                "STORAGE_BUCKET": self.storage_bucket,
                "STORAGE_ACCESS_KEY": self.storage_access_key,
                "STORAGE_SECRET_KEY": self.storage_secret_key,
            }
            missing = [name for name, value in required.items() if not value]
            if missing:
                raise ValueError(
                    "S3 storage configuration is incomplete: " + ", ".join(missing)
                )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
