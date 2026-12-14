from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    """Typed application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=str(ROOT_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    nexus_env: Literal["development", "test", "staging", "production"] = "development"
    nexus_app_name: str = "NEXUS AI"
    nexus_api_prefix: str = "/api/v1"
    nexus_base_url: str = "http://localhost:8000"
    nexus_frontend_url: str = "http://localhost:5173"
    nexus_cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    nexus_log_level: str = "INFO"

    # Security & JWT
    nexus_jwt_secret_key: str = Field(
        default="dev-only-insecure-change-me-before-production-000000000000"
    )
    nexus_jwt_algorithm: str = "HS256"
    nexus_access_token_expire_minutes: int = Field(default=15, ge=1, le=120)
    nexus_refresh_token_expire_days: int = Field(default=7, ge=1, le=90)
    nexus_master_encryption_key: str = ""
    nexus_encryption_key_version: int = Field(default=1, ge=1, le=1000)

    # Database & Redis
    database_url: str = "sqlite+aiosqlite:///./nexus_dev.db"
    db_pool_size: int = Field(default=10, ge=1, le=100)
    db_max_overflow: int = Field(default=20, ge=0, le=100)
    db_pool_timeout_seconds: int = Field(default=30, ge=1, le=120)
    db_pool_recycle_seconds: int = Field(default=1800, ge=60, le=7200)
    redis_url: str = ""

    # Rate Limiting
    rate_limit_enabled: bool = True
    rate_limit_default_per_minute: int = Field(default=120, ge=1)
    rate_limit_auth_per_minute: int = Field(default=10, ge=1)
    rate_limit_ai_per_minute: int = Field(default=20, ge=1)

    # Monitoring & Prometheus
    prometheus_url: str = ""
    prometheus_bearer_token: str = ""
    prometheus_connect_timeout_seconds: float = Field(default=5.0, ge=1.0, le=30.0)
    prometheus_query_timeout_seconds: float = Field(default=10.0, ge=1.0, le=60.0)
    monitoring_collection_interval_seconds: int = Field(default=60, ge=10, le=3600)
    monitoring_metric_retention_days: int = Field(default=14, ge=1, le=365)

    # Logs & Loki
    loki_url: str = ""
    loki_bearer_token: str = ""
    loki_timeout_seconds: float = Field(default=10.0, ge=1.0, le=60.0)
    logs_retention_days: int = Field(default=14, ge=1, le=365)

    # AI Agent & Provider
    ai_provider: str = ""
    ai_model: str = ""
    ai_api_key: str = ""
    ai_base_url: str = ""
    ai_connect_timeout_seconds: float = Field(default=5.0, ge=1.0, le=30.0)
    ai_request_timeout_seconds: float = Field(default=30.0, ge=2.0, le=120.0)
    ai_max_context_chars: int = Field(default=24000, ge=2000, le=120000)
    ai_max_output_tokens: int = Field(default=2000, ge=256, le=8192)

    # Incidents
    incidents_auto_create_from_alerts: bool = True
    incidents_auto_resolve_on_alert_clear: bool = True

    # Approvals & Execution
    approval_default_ttl_minutes: int = Field(default=60, ge=5, le=10080)
    approval_prevent_self_approval: bool = True
    execution_adapter_mode: Literal["mock", "kubernetes"] = "mock"

    @field_validator("nexus_jwt_secret_key")
    @classmethod
    def validate_jwt_secret(cls, value: str, info) -> str:
        env = info.data.get("nexus_env", "development")
        if env in {"staging", "production"} and (
            len(value) < 32 or "CHANGE_ME" in value or "insecure" in value
        ):
            raise ValueError(
                "NEXUS_JWT_SECRET_KEY must be a strong random secret in staging/production"
            )
        return value

    def validate_production_readiness(self) -> None:
        """Fail fast at app startup if staging/production lacks PostgreSQL or Redis."""
        if not self.is_production:
            return
        if self.database_url.startswith("sqlite"):
            raise ValueError(
                "SQLite is not permitted in staging/production; configure PostgreSQL"
            )
        if self.rate_limit_enabled and not self.redis_url.strip():
            raise ValueError(
                "REDIS_URL must be configured in staging/production when rate limiting is enabled"
            )

    @property
    def cors_origins_list(self) -> list[str]:
        return [origin.strip() for origin in self.nexus_cors_origins.split(",") if origin.strip()]

    @property
    def is_production(self) -> bool:
        return self.nexus_env in {"staging", "production"}


@lru_cache
def get_settings() -> Settings:
    return Settings()
