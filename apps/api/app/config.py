from functools import lru_cache
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)

    environment: Literal["development", "test", "production"] = "development"
    site_name: str = "Campus AI Library"
    database_url: SecretStr
    redis_url: SecretStr
    secret_key: SecretStr
    public_origin: str = "http://localhost:3000"
    cookie_secure: bool = False
    session_hours: int = Field(default=24, ge=1, le=720)
    registration_enabled: bool = True
    auth_ip_limit: int = Field(default=50, ge=1)
    auth_account_limit: int = Field(default=10, ge=1)
    auth_window_seconds: int = Field(default=900, ge=1)
    s3_endpoint: str = "http://localhost:9000"
    s3_region: str = "us-east-1"
    s3_bucket: str = "campus-library"
    s3_access_key: SecretStr = SecretStr("")
    s3_secret_key: SecretStr = SecretStr("")
    upload_max_bytes: int = Field(default=100 * 1024 * 1024, ge=1, le=1024 * 1024 * 1024)
    upload_timeout_seconds: int = Field(default=900, ge=30, le=3600)
    processing_timeout_seconds: int = Field(default=300, ge=10, le=3600)
    processing_max_attempts: int = Field(default=5, ge=1, le=20)
    parsing_max_pages: int = Field(default=500, ge=1, le=2000)
    parsing_max_chars: int = Field(default=2_000_000, ge=1000, le=10_000_000)
    ocr_languages: str = "chi_sim+eng"
    ocr_timeout_seconds: int = Field(default=60, ge=1, le=300)
    worker_poll_seconds: int = Field(default=5, ge=1, le=60)
    ai_encryption_key: SecretStr = SecretStr("")
    ai_timeout_seconds: int = Field(default=90, ge=5, le=180)
    embedding_model_dir: str = "/models/bge-small-zh-v1.5"
    embedding_threads: int = Field(default=2, ge=1, le=8)
    semantic_min_score: float = Field(default=0.5, ge=0, le=1)
    payment_provider: Literal["disabled", "sandbox"] = "disabled"
    payment_webhook_secret: SecretStr = SecretStr("")
    db_pool_size: int = Field(default=5, ge=1, le=30)
    db_max_overflow: int = Field(default=5, ge=0, le=30)

    @model_validator(mode="after")
    def validate_security(self) -> "Settings":
        if self.payment_provider == "sandbox" and (
            self.environment == "production"
            or len(self.payment_webhook_secret.get_secret_value()) < 32
        ):
            raise ValueError(
                "Sandbox requires a separate webhook secret and a non-production environment"
            )
        value = self.ai_encryption_key.get_secret_value()
        if value and (len(value) != 64 or any(c not in "0123456789abcdef" for c in value)):
            raise ValueError("AI_ENCRYPTION_KEY must be 64 lowercase hexadecimal characters")
        if len(self.secret_key.get_secret_value()) < 32:
            raise ValueError("SECRET_KEY must contain at least 32 characters")
        if not self.database_url.get_secret_value().startswith("postgresql+psycopg://"):
            raise ValueError("DATABASE_URL must use postgresql+psycopg")
        origin = urlsplit(self.public_origin)
        if origin.scheme not in {"http", "https"} or not origin.netloc:
            raise ValueError("PUBLIC_ORIGIN must be an HTTP(S) origin")
        if origin.path or origin.query or origin.fragment or origin.username:
            raise ValueError("PUBLIC_ORIGIN must not contain a path or credentials")
        if self.environment == "production" and (
            not self.cookie_secure or origin.scheme != "https"
        ):
            raise ValueError("Production requires HTTPS and COOKIE_SECURE=true")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
