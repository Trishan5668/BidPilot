from pathlib import Path
from functools import lru_cache
import re
from typing import Literal
from urllib.parse import urlsplit

from pydantic import SecretStr, field_validator, model_validator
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
    malware_scan_enabled: bool = False
    malware_scan_host: str = "127.0.0.1"
    malware_scan_port: int = 3310
    malware_scan_timeout_seconds: int = 30
    ocr_enabled: bool = False
    ocr_tesseract_command: str = "tesseract"
    ocr_languages: str = "eng"
    ocr_max_pages: int = 20
    ocr_dpi: int = 180
    ocr_timeout_seconds: int = 20
    frontend_base_url: str = "http://localhost:3000"
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: str | None = None
    smtp_from_email: str | None = None
    smtp_use_ssl: bool = False
    smtp_timeout_seconds: int = 15
    invitation_expiry_hours: int = 168
    ai_enabled: bool = False
    gemini_api_key: SecretStr | None = None
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta"
    gemini_model: str = "gemini-2.5-flash"
    ai_monthly_token_limit: int = 0
    ai_max_input_characters: int = 100_000
    ai_max_output_tokens: int = 4_000
    ai_timeout_seconds: int = 45
    ai_max_execution_seconds: int = 90
    ai_input_price_microusd_per_million: int | None = None
    ai_output_price_microusd_per_million: int | None = None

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

    @field_validator("malware_scan_port")
    @classmethod
    def validate_malware_scan_port(cls, value: int) -> int:
        if not 1 <= value <= 65535:
            raise ValueError("MALWARE_SCAN_PORT must be between 1 and 65535")
        return value

    @field_validator("malware_scan_timeout_seconds", "ocr_timeout_seconds")
    @classmethod
    def validate_processing_timeout(cls, value: int) -> int:
        if not 1 <= value <= 300:
            raise ValueError("Processing timeouts must be between 1 and 300 seconds")
        return value

    @field_validator("ocr_max_pages")
    @classmethod
    def validate_ocr_max_pages(cls, value: int) -> int:
        if not 1 <= value <= 100:
            raise ValueError("OCR_MAX_PAGES must be between 1 and 100")
        return value

    @field_validator("ocr_dpi")
    @classmethod
    def validate_ocr_dpi(cls, value: int) -> int:
        if not 72 <= value <= 300:
            raise ValueError("OCR_DPI must be between 72 and 300")
        return value

    @field_validator("smtp_port")
    @classmethod
    def validate_smtp_port(cls, value: int) -> int:
        if not 1 <= value <= 65535:
            raise ValueError("SMTP_PORT must be between 1 and 65535")
        return value

    @field_validator("smtp_timeout_seconds")
    @classmethod
    def validate_smtp_timeout(cls, value: int) -> int:
        if not 1 <= value <= 120:
            raise ValueError("SMTP_TIMEOUT_SECONDS must be between 1 and 120")
        return value

    @field_validator("invitation_expiry_hours")
    @classmethod
    def validate_invitation_expiry(cls, value: int) -> int:
        if not 1 <= value <= 720:
            raise ValueError("INVITATION_EXPIRY_HOURS must be between 1 and 720")
        return value

    @field_validator("ai_monthly_token_limit")
    @classmethod
    def validate_ai_monthly_token_limit(cls, value: int) -> int:
        if value < 0:
            raise ValueError("AI_MONTHLY_TOKEN_LIMIT cannot be negative")
        return value

    @field_validator("ai_max_input_characters")
    @classmethod
    def validate_ai_max_input_characters(cls, value: int) -> int:
        if not 1_000 <= value <= 500_000:
            raise ValueError("AI_MAX_INPUT_CHARACTERS must be between 1000 and 500000")
        return value

    @field_validator("ai_max_output_tokens")
    @classmethod
    def validate_ai_max_output_tokens(cls, value: int) -> int:
        if not 256 <= value <= 16_000:
            raise ValueError("AI_MAX_OUTPUT_TOKENS must be between 256 and 16000")
        return value

    @field_validator("ai_timeout_seconds")
    @classmethod
    def validate_ai_timeout(cls, value: int) -> int:
        if not 1 <= value <= 180:
            raise ValueError("AI_TIMEOUT_SECONDS must be between 1 and 180")
        return value

    @field_validator("ai_max_execution_seconds")
    @classmethod
    def validate_ai_max_execution_seconds(cls, value: int) -> int:
        if not 1 <= value <= 600:
            raise ValueError("AI_MAX_EXECUTION_SECONDS must be between 1 and 600")
        return value

    @field_validator("ocr_languages")
    @classmethod
    def validate_ocr_languages(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized or not re.fullmatch(r"[A-Za-z0-9_.+-]+", normalized):
            raise ValueError("OCR_LANGUAGES must contain a safe Tesseract language list")
        return normalized

    @model_validator(mode="after")
    def validate_storage_configuration(self) -> "Settings":
        if self.app_env == "production" and self.storage_backend != "s3":
            raise ValueError("Production deployments must use private S3-compatible storage")
        if self.app_env == "production" and not self.malware_scan_enabled:
            raise ValueError("Production deployments must enable ClamAV malware scanning")
        if self.app_env == "production" and not self.ocr_enabled:
            raise ValueError("Production deployments must enable OCR for scanned documents")
        if self.app_env == "production":
            if not self.smtp_host or not self.smtp_from_email:
                raise ValueError("Production deployments must configure SMTP invitations")
            if not self.smtp_username or not self.smtp_password:
                raise ValueError("Production SMTP authentication credentials are required")
            if not self.frontend_base_url.startswith("https://"):
                raise ValueError("Production FRONTEND_BASE_URL must use HTTPS")
        if self.ai_enabled:
            api_key = self.gemini_api_key.get_secret_value() if self.gemini_api_key else ""
            if not api_key.strip():
                raise ValueError("Enabled AI requires a Gemini API key")
            if self.ai_monthly_token_limit <= 0:
                raise ValueError("Enabled AI requires a positive monthly token limit")
        parsed_gemini_url = urlsplit(self.gemini_base_url)
        if (
            parsed_gemini_url.scheme != "https"
            or not parsed_gemini_url.hostname
            or parsed_gemini_url.username is not None
            or parsed_gemini_url.password is not None
            or parsed_gemini_url.query
            or parsed_gemini_url.fragment
        ):
            raise ValueError("GEMINI_BASE_URL must be an absolute HTTPS URL without credentials")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,159}", self.gemini_model):
            raise ValueError("GEMINI_MODEL must be a valid Gemini model identifier")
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
