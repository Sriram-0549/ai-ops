from datetime import datetime, timezone
from typing import Any

import httpx

from adapters.kubernetes.resources import (
    KubernetesDiscoveryReport,
    KubernetesEventBatch,
    LogBatchPayload,
)
from app.config import ConnectorSettings
from security.credentials import StoredCredential
from security.redaction import sanitize_error
from security.transport import build_auth_headers, build_ssl_context
from security.validation import generate_nonce


class ConnectorClientError(Exception):
    """Base connector transport error."""


class ConnectorAuthRevokedError(ConnectorClientError):
    """Raised when the control plane rejects credentials as revoked or invalid."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


class ConnectorTransientError(ConnectorClientError):
    """Raised on temporary network, timeout, or 5xx backend errors."""


def _parse_backend_error(response: httpx.Response) -> tuple[str, str]:
    try:
        data = response.json()
        err = data.get("error", {})
        return str(err.get("code", f"HTTP_{response.status_code}")), str(
            err.get("message", response.reason_phrase or "Request failed")
        )
    except Exception:
        return f"HTTP_{response.status_code}", response.reason_phrase or "Request failed"


class ConnectorApiClient:
    """Outbound HTTPS/WSS client communicating with the NEXUS AI control plane."""

    def __init__(
        self,
        settings: ConnectorSettings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.settings = settings
        self._transport = transport

    def _build_http_client(self) -> httpx.AsyncClient:
        verify: Any = True
        if self.settings.base_http_url.startswith("https://"):
            verify = build_ssl_context(self.settings.tls_ca_bundle)
        return httpx.AsyncClient(
            base_url=self.settings.base_http_url,
            timeout=self.settings.heartbeat_timeout_seconds,
            verify=verify,
            transport=self._transport,
        )

    async def enroll(self, bootstrap_token: str) -> StoredCredential:
        try:
            async with self._build_http_client() as client:
                res = await client.post(
                    "/api/v1/connectors/enroll",
                    json={
                        "bootstrap_token": bootstrap_token,
                        "agent_version": self.settings.agent_version,
                        "capabilities": ["k8s.discovery.read"],
                    },
                )
        except httpx.HTTPError as exc:
            raise ConnectorTransientError(
                f"Enrollment request failed: {sanitize_error(exc)}"
            ) from exc

        if res.status_code in (401, 403):
            code, msg = _parse_backend_error(res)
            raise ConnectorAuthRevokedError(code, msg)
        if res.status_code >= 500:
            code, msg = _parse_backend_error(res)
            raise ConnectorTransientError(f"Backend error ({code}): {msg}")
        if res.status_code != 200:
            code, msg = _parse_backend_error(res)
            raise ConnectorClientError(f"Enrollment rejected ({code}): {msg}")

        data = res.json()
        return StoredCredential(
            connector_id=str(data["connector_id"]),
            workspace_id=str(data["workspace_id"]),
            project_id=str(data["project_id"]),
            access_token=str(data["access_token"]),
            token_prefix=str(data["token_prefix"]),
            expires_at=datetime.fromisoformat(str(data["expires_at"])),
        )

    async def send_heartbeat(
        self,
        cred: StoredCredential,
        *,
        status: str = "connected",
        error_message: str | None = None,
    ) -> dict[str, Any]:
        nonce = generate_nonce()
        headers = build_auth_headers(cred.connector_id, cred.access_token, nonce=nonce)
        payload: dict[str, Any] = {
            "project_id": cred.project_id,
            "agent_version": self.settings.agent_version,
            "status": "error" if status == "error" else "connected",
            "nonce": nonce,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        if error_message:
            payload["error_message"] = error_message[:500]

        try:
            async with self._build_http_client() as client:
                res = await client.post(
                    "/api/v1/connectors/heartbeat",
                    headers=headers,
                    json=payload,
                )
        except httpx.HTTPError as exc:
            raise ConnectorTransientError(f"Heartbeat failed: {sanitize_error(exc)}") from exc

        if res.status_code in (401, 403):
            code, msg = _parse_backend_error(res)
            raise ConnectorAuthRevokedError(code, msg)
        if res.status_code >= 500:
            code, msg = _parse_backend_error(res)
            raise ConnectorTransientError(f"Heartbeat backend error ({code}): {msg}")
        if res.status_code != 200:
            code, msg = _parse_backend_error(res)
            raise ConnectorClientError(f"Heartbeat rejected ({code}): {msg}")

        return dict(res.json())

    async def send_inventory(
        self,
        cred: StoredCredential,
        report: KubernetesDiscoveryReport,
    ) -> dict[str, Any]:
        nonce = generate_nonce()
        headers = build_auth_headers(cred.connector_id, cred.access_token, nonce=nonce)
        payload = report.model_dump(mode="json")
        payload["nonce"] = nonce

        try:
            async with self._build_http_client() as client:
                res = await client.post(
                    "/api/v1/connectors/inventory",
                    headers=headers,
                    json=payload,
                )
        except httpx.HTTPError as exc:
            raise ConnectorTransientError(
                f"Inventory upload failed: {sanitize_error(exc)}"
            ) from exc

        if res.status_code in (401, 403):
            code, msg = _parse_backend_error(res)
            raise ConnectorAuthRevokedError(code, msg)
        if res.status_code >= 500:
            code, msg = _parse_backend_error(res)
            raise ConnectorTransientError(f"Inventory backend error ({code}): {msg}")
        if res.status_code != 200:
            code, msg = _parse_backend_error(res)
            raise ConnectorClientError(f"Inventory rejected ({code}): {msg}")

        return dict(res.json())

    async def send_events(
        self,
        cred: StoredCredential,
        batch: KubernetesEventBatch,
    ) -> dict[str, Any]:
        nonce = generate_nonce()
        headers = build_auth_headers(cred.connector_id, cred.access_token, nonce=nonce)
        payload = batch.model_dump(mode="json")
        payload["nonce"] = nonce

        try:
            async with self._build_http_client() as client:
                res = await client.post(
                    "/api/v1/connectors/events",
                    headers=headers,
                    json=payload,
                )
        except httpx.HTTPError as exc:
            raise ConnectorTransientError(
                f"Event upload failed: {sanitize_error(exc)}"
            ) from exc

        if res.status_code in (401, 403):
            code, msg = _parse_backend_error(res)
            raise ConnectorAuthRevokedError(code, msg)
        if res.status_code >= 500:
            code, msg = _parse_backend_error(res)
            raise ConnectorTransientError(f"Event backend error ({code}): {msg}")
        if res.status_code != 200:
            code, msg = _parse_backend_error(res)
            raise ConnectorClientError(f"Event upload rejected ({code}): {msg}")

        return dict(res.json())

    async def send_logs(
        self,
        cred: StoredCredential,
        batch: LogBatchPayload,
    ) -> dict[str, Any]:
        nonce = generate_nonce()
        headers = build_auth_headers(cred.connector_id, cred.access_token, nonce=nonce)
        payload = batch.model_dump(mode="json")
        payload["nonce"] = nonce

        try:
            async with self._build_http_client() as client:
                res = await client.post(
                    "/api/v1/connectors/logs",
                    headers=headers,
                    json=payload,
                )
        except httpx.HTTPError as exc:
            raise ConnectorTransientError(
                f"Log upload failed: {sanitize_error(exc)}"
            ) from exc

        if res.status_code in (401, 403):
            code, msg = _parse_backend_error(res)
            raise ConnectorAuthRevokedError(code, msg)
        if res.status_code >= 500:
            code, msg = _parse_backend_error(res)
            raise ConnectorTransientError(f"Log backend error ({code}): {msg}")
        if res.status_code != 200:
            code, msg = _parse_backend_error(res)
            raise ConnectorClientError(f"Log upload rejected ({code}): {msg}")

        return dict(res.json())

    async def fetch_pending_executions(self, cred: StoredCredential) -> list[dict[str, Any]]:
        headers = build_auth_headers(cred.connector_id, cred.access_token)
        try:
            async with self._build_http_client() as client:
                res = await client.get("/api/v1/connectors/executions/pending", headers=headers)
        except httpx.HTTPError as exc:
            raise ConnectorTransientError(
                f"Execution poll failed: {sanitize_error(exc)}"
            ) from exc

        if res.status_code in (401, 403):
            code, msg = _parse_backend_error(res)
            raise ConnectorAuthRevokedError(code, msg)
        if res.status_code >= 500:
            code, msg = _parse_backend_error(res)
            raise ConnectorTransientError(f"Execution poll error ({code}): {msg}")
        if res.status_code == 404:
            return []
        if res.status_code != 200:
            code, msg = _parse_backend_error(res)
            raise ConnectorClientError(f"Execution poll rejected ({code}): {msg}")
        return list(res.json().get("jobs", []))

    async def report_execution_result(
        self,
        cred: StoredCredential,
        job_id: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        headers = build_auth_headers(cred.connector_id, cred.access_token)
        try:
            async with self._build_http_client() as client:
                res = await client.post(
                    f"/api/v1/connectors/executions/{job_id}/result",
                    headers=headers,
                    json=payload,
                )
        except httpx.HTTPError as exc:
            raise ConnectorTransientError(
                f"Execution result report failed: {sanitize_error(exc)}"
            ) from exc

        if res.status_code in (401, 403):
            code, msg = _parse_backend_error(res)
            raise ConnectorAuthRevokedError(code, msg)
        if res.status_code >= 500:
            code, msg = _parse_backend_error(res)
            raise ConnectorTransientError(f"Execution result error ({code}): {msg}")
        if res.status_code != 200:
            code, msg = _parse_backend_error(res)
            raise ConnectorClientError(f"Execution result rejected ({code}): {msg}")
        return dict(res.json())
