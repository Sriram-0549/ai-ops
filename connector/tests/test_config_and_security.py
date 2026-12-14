import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.config import ConnectorSettings
from app.state import ConnectorRuntimeState
from security.credentials import CredentialStore, StoredCredential
from security.redaction import SecretScrubbingFilter, redact_secrets, sanitize_error


def test_config_requires_https_unless_local_dev() -> None:
    with pytest.raises(ValueError, match="HTTPS is required"):
        ConnectorSettings(api_url="http://nexus.example.com")

    with pytest.raises(ValueError, match="HTTPS is required"):
        ConnectorSettings(api_url="http://10.0.0.5:8000", allow_insecure_local_dev=True)

    dev_cfg = ConnectorSettings(
        api_url="http://localhost:8000",
        allow_insecure_local_dev=True,
        allowed_namespaces="app-prod, Monitoring ",
    )
    assert dev_cfg.ws_url == "ws://localhost:8000/api/v1/connectors/ws"
    assert dev_cfg.allowed_namespaces == ["app-prod", "monitoring"]

    prod_cfg = ConnectorSettings(api_url="https://nexus.internal")
    assert prod_cfg.ws_url == "wss://nexus.internal/api/v1/connectors/ws"

    with pytest.raises(ValueError, match="Invalid RFC 1123"):
        ConnectorSettings(
            api_url="https://nexus.internal",
            allowed_namespaces=["INVALID_NS!"],
        )


def test_credential_store_roundtrip_and_expiry(tmp_path: Path) -> None:
    store = CredentialStore(tmp_path / "creds.json")
    assert store.load() is None

    cred = StoredCredential(
        connector_id="conn-1",
        workspace_id="ws-1",
        project_id="proj-1",
        access_token="nx_conn_super_secret_token_value",
        token_prefix="nx_conn_super",
        expires_at=datetime.now(timezone.utc) + timedelta(days=30),
    )
    store.save(cred)
    loaded = store.load()
    assert loaded is not None
    assert loaded.connector_id == "conn-1"
    assert loaded.is_expired() is False

    expired = cred.model_copy(
        update={"expires_at": datetime.now(timezone.utc) - timedelta(minutes=1)}
    )
    assert expired.is_expired() is True

    store.clear()
    assert store.load() is None


def test_secret_redaction_and_log_filter() -> None:
    raw = (
        "Failed with Bearer abc.def.ghi token=mysecret "
        "nx_boot_1234567890abcdef nx_conn_abcdef1234567890"
    )
    scrubbed = redact_secrets(raw)
    assert "abc.def.ghi" not in scrubbed
    assert "mysecret" not in scrubbed
    assert "nx_boot_1234567890abcdef" not in scrubbed
    assert "nx_conn_abcdef1234567890" not in scrubbed
    assert "nx_boot_[REDACTED]" in scrubbed
    assert "nx_conn_[REDACTED]" in scrubbed

    err_msg = sanitize_error(RuntimeError("Auth error: nx_conn_secret_xyz"))
    assert "secret_xyz" not in err_msg

    filt = SecretScrubbingFilter()
    record = logging.LogRecord(
        name="test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="Using token %s",
        args=("nx_boot_secret_value",),
        exc_info=None,
    )
    filt.filter(record)
    assert "secret_value" not in str(record.args)


def test_exponential_backoff_with_jitter() -> None:
    state = ConnectorRuntimeState()
    state.mark_disconnected("temp error")
    d1 = state.compute_backoff(1.0, 30.0)
    assert 0.5 <= d1 <= 1.0

    state.consecutive_failures = 4
    d4 = state.compute_backoff(1.0, 30.0)
    assert 4.0 <= d4 <= 8.0

    state.consecutive_failures = 10
    d10 = state.compute_backoff(1.0, 30.0)
    assert 15.0 <= d10 <= 30.0
