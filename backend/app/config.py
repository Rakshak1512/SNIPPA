from functools import lru_cache
from typing import List

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    supabase_url: str = ""
    supabase_service_role_key: str = ""
    supabase_storage_bucket: str = "snippa-files"
    pad_token_secret: str = "dev-insecure-pad-token-secret-change-in-prod"
    cleanup_secret: str = "dev-insecure-cleanup-secret-change-in-prod"
    frontend_origins: str = "http://localhost:5173"
    admin_emails: str = ""
    environment: str = "development"

    max_file_size_bytes: int = 10 * 1024 * 1024  # 10 MB (anonymous pads)
    max_drive_file_size_bytes: int = 50 * 1024 * 1024  # 50 MB (authenticated drive)
    max_pad_size_bytes: int = 50 * 1024 * 1024   # 50 MB
    max_text_length: int = 500_000
    signed_url_ttl_seconds: int = 60
    pad_ttl_hours: int = 24

    @property
    def cors_origins(self) -> List[str]:
        return [
            origin.strip().rstrip("/")
            for origin in self.frontend_origins.split(",")
            if origin.strip()
        ]

    @property
    def admin_email_set(self) -> set[str]:
        return {
            email.strip().lower()
            for email in self.admin_emails.split(",")
            if email.strip()
        }

    @property
    def is_production(self) -> bool:
        return self.environment.lower() == "production"

    @field_validator("signed_url_ttl_seconds")
    @classmethod
    def validate_signed_url_ttl(cls, value: int) -> int:
        if value < 10 or value > 300:
            raise ValueError("SIGNED_URL_TTL_SECONDS must be between 10 and 300.")
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
