import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Protocol

import httpx

from app.modules.logs.sanitizer import sanitize_untrusted_text

_RFC1123_RE = re.compile(r"^[a-z0-9]([-a-z0-9]{0,61}[a-z0-9])?$")


@dataclass
class LokiLogEntry:
    timestamp: datetime
    message: str
    labels: dict[str, str] = field(default_factory=dict)


@dataclass
class LokiQueryResult:
    available: bool
    provider: str = "loki"
    status_reason: str | None = None
    entries: list[LokiLogEntry] = field(default_factory=list)


class LogProvider(Protocol):
    """Provider-independent interface for external log backends (Loki, Fluent Bit)."""

    @property
    def is_configured(self) -> bool: ...

    async def query_logs(
        self,
        *,
        namespace: str | None = None,
        lookback_minutes: int = 60,
        limit: int = 100,
    ) -> LokiQueryResult: ...


class LokiClient:
    """Read-only Loki HTTP API client prepared for future external Loki integration."""

    def __init__(
        self,
        *,
        base_url: str,
        bearer_token: str = "",
        timeout_seconds: float = 10.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.strip().rstrip("/")
        self._bearer_token = bearer_token.strip()
        self.timeout_seconds = timeout_seconds
        self._transport = transport

    def _headers(self) -> dict[str, str]:
        if self._bearer_token:
            return {"Authorization": f"Bearer {self._bearer_token}"}
        return {}

    @property
    def is_configured(self) -> bool:
        return bool(self.base_url)

    async def check_health(self) -> tuple[bool, str | None]:
        if not self.is_configured:
            return False, "Loki endpoint is not configured."
        try:
            async with httpx.AsyncClient(
                base_url=self.base_url,
                timeout=self.timeout_seconds,
                transport=self._transport,
            ) as client:
                res = await client.get("/ready", headers=self._headers())
            if res.status_code == 200:
                return True, None
            return False, f"Loki returned HTTP {res.status_code}."
        except httpx.HTTPError as exc:
            return False, f"Loki unreachable: {exc.__class__.__name__}"

    async def query_logs(
        self,
        *,
        namespace: str | None = None,
        pod: str | None = None,
        workload: str | None = None,
        lookback_minutes: int = 60,
        limit: int = 100,
    ) -> LokiQueryResult:
        if not self.is_configured:
            return LokiQueryResult(
                available=False,
                status_reason="Loki endpoint is not configured.",
            )

        selectors: list[str] = []
        if namespace is not None and namespace.strip():
            ns = namespace.strip()
            if not _RFC1123_RE.match(ns):
                return LokiQueryResult(available=False, status_reason="Invalid namespace filter.")
            selectors.append(f'namespace="{ns}"')
        else:
            selectors.append('namespace=~".+"')

        if pod is not None and pod.strip():
            p = pod.strip()
            if not _RFC1123_RE.match(p):
                return LokiQueryResult(available=False, status_reason="Invalid pod filter.")
            selectors.append(f'pod="{p}"')

        if workload is not None and workload.strip():
            w = workload.strip()
            if not _RFC1123_RE.match(w):
                return LokiQueryResult(available=False, status_reason="Invalid workload filter.")
            selectors.append(f'app="{w}"')

        end = datetime.now(timezone.utc)
        start = end - timedelta(minutes=max(5, min(lookback_minutes, 1440)))
        bounded_limit = max(1, min(limit, 200))
        logql = "{" + ",".join(selectors) + "}"

        try:
            async with httpx.AsyncClient(
                base_url=self.base_url,
                timeout=self.timeout_seconds,
                transport=self._transport,
            ) as client:
                res = await client.get(
                    "/loki/api/v1/query_range",
                    headers=self._headers(),
                    params={
                        "query": logql,
                        "start": str(int(start.timestamp() * 1e9)),
                        "end": str(int(end.timestamp() * 1e9)),
                        "limit": str(bounded_limit),
                    },
                )
        except httpx.HTTPError as exc:
            return LokiQueryResult(
                available=False,
                status_reason=f"Loki unreachable: {exc.__class__.__name__}",
            )

        if res.status_code != 200:
            return LokiQueryResult(
                available=False,
                status_reason=f"Loki returned HTTP {res.status_code}.",
            )

        try:
            body = res.json()
        except Exception:
            return LokiQueryResult(available=False, status_reason="Loki returned invalid JSON.")

        if body.get("status") != "success":
            return LokiQueryResult(
                available=False,
                status_reason=str(body.get("error") or "Loki query failed."),
            )

        entries: list[LokiLogEntry] = []
        for stream in body.get("data", {}).get("result", []):
            labels = {str(k): str(v) for k, v in (stream.get("stream") or {}).items()}
            for ts_ns, line in stream.get("values", []):
                try:
                    ts = datetime.fromtimestamp(int(ts_ns) / 1e9, tz=timezone.utc)
                except (TypeError, ValueError):
                    continue
                entries.append(
                    LokiLogEntry(
                        timestamp=ts,
                        message=sanitize_untrusted_text(str(line)),
                        labels=labels,
                    )
                )

        return LokiQueryResult(available=True, entries=entries)
