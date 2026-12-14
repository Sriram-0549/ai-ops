from pathlib import Path
from urllib.parse import urlparse

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from security.validation import validate_allowed_namespaces


class ConnectorSettings(BaseSettings):
    """Validated configuration for the standalone NEXUS AI Connector."""

    model_config = SettingsConfigDict(
        env_prefix="NEXUS_CONNECTOR_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    api_url: str = "https://localhost:8000"
    allow_insecure_local_dev: bool = False
    tls_ca_bundle: str | None = None

    bootstrap_token: SecretStr | None = None
    credential_store_path: Path = Path(".nexus_connector_credentials.json")
    connector_id: str | None = None

    allowed_namespaces: list[str] = Field(default_factory=list)
    kubeconfig_path: str | None = None
    kube_context: str | None = None
    in_cluster: bool = False
    k8s_timeout_seconds: int = Field(default=10, ge=1, le=60)

    heartbeat_interval_seconds: int = Field(default=15, ge=5, le=300)
    heartbeat_timeout_seconds: int = Field(default=10, ge=2, le=60)
    discovery_interval_seconds: int = Field(default=60, ge=10, le=3600)
    reconnect_base_seconds: float = Field(default=1.0, ge=0.1, le=30.0)
    reconnect_max_seconds: float = Field(default=60.0, ge=1.0, le=600.0)
    agent_version: str = "0.1.0"
    log_level: str = "INFO"

    @field_validator("allowed_namespaces", mode="before")
    @classmethod
    def parse_namespaces(cls, value: object) -> list[str]:
        if isinstance(value, str):
            items = [v.strip() for v in value.split(",") if v.strip()]
            return validate_allowed_namespaces(items)
        if isinstance(value, list):
            return validate_allowed_namespaces([str(v) for v in value])
        raise ValueError("allowed_namespaces must be a list or comma-separated string")

    @model_validator(mode="after")
    def validate_transport_security(self) -> "ConnectorSettings":
        parsed = urlparse(self.api_url.rstrip("/"))
        if parsed.scheme not in {"https", "http"} or not parsed.netloc:
            raise ValueError("NEXUS_CONNECTOR_API_URL must be a valid https:// URL.")
        host = (parsed.hostname or "").lower()
        if parsed.scheme != "https":
            if not (self.allow_insecure_local_dev and host in {"localhost", "127.0.0.1"}):
                raise ValueError(
                    "HTTPS is required for NEXUS_CONNECTOR_API_URL "
                    "(http:// is only allowed for localhost with allow_insecure_local_dev=True)."
                )
        return self

    @property
    def base_http_url(self) -> str:
        return self.api_url.rstrip("/")

    @property
    def ws_url(self) -> str:
        parsed = urlparse(self.base_http_url)
        ws_scheme = "wss" if parsed.scheme == "https" else "ws"
        return f"{ws_scheme}://{parsed.netloc}/api/v1/connectors/ws"
