import math
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import httpx

_RFC1123_RE = re.compile(r"^[a-z0-9]([-a-z0-9]{0,61}[a-z0-9])?$")


@dataclass
class PrometheusSample:
    metric_name: str
    value: float
    timestamp: datetime
    namespace: str = ""
    resource_name: str | None = None
    resource_kind: str | None = None
    labels: dict | None = None


@dataclass
class PrometheusQueryResult:
    available: bool
    source: str = "prometheus"
    status_reason: str | None = None
    samples: list[PrometheusSample] | None = None


# Allowlisted PromQL templates (never accepts arbitrary raw user PromQL strings)
PROMQL_TEMPLATES: dict[str, str] = {
    "cpu_utilization": (
        '100 - (avg(rate(node_cpu_seconds_total{mode="idle"}[5m])) * 100)'
    ),
    "memory_utilization": (
        "(1 - (node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes)) * 100"
    ),
    "pod_cpu": (
        'sum by (namespace, pod) (rate(container_cpu_usage_seconds_total'
        '{namespace=~"{ns_regex}",container!=""}[5m]))'
    ),
    "pod_memory": (
        'sum by (namespace, pod) (container_memory_working_set_bytes'
        '{namespace=~"{ns_regex}",container!=""})'
    ),
}


class PrometheusClient:
    """Read-only Prometheus HTTP API client with strict timeouts and response validation."""

    def __init__(
        self,
        *,
        base_url: str,
        bearer_token: str = "",
        connect_timeout: float = 5.0,
        query_timeout: float = 10.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.strip().rstrip("/")
        self._bearer_token = bearer_token.strip()
        self.connect_timeout = connect_timeout
        self.query_timeout = query_timeout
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
            return False, "Prometheus endpoint is not configured."
        timeout = httpx.Timeout(self.query_timeout, connect=self.connect_timeout)
        try:
            async with httpx.AsyncClient(
                base_url=self.base_url,
                timeout=timeout,
                transport=self._transport,
            ) as client:
                res = await client.get("/-/ready", headers=self._headers())
            if res.status_code == 200:
                return True, None
            return False, f"Prometheus returned HTTP {res.status_code}."
        except httpx.HTTPError as exc:
            return False, f"Prometheus unreachable: {exc.__class__.__name__}"

    async def query_range(
        self,
        *,
        template_name: str,
        lookback_minutes: int = 60,
        step_seconds: int = 60,
        namespace: str | None = None,
    ) -> PrometheusQueryResult:
        if not self.is_configured:
            return PrometheusQueryResult(
                available=False,
                status_reason="Prometheus endpoint is not configured.",
                samples=[],
            )

        template = PROMQL_TEMPLATES.get(template_name)
        if template is None:
            return PrometheusQueryResult(
                available=False,
                status_reason=f"Unsupported metric template '{template_name}'.",
                samples=[],
            )

        if namespace is not None and namespace.strip():
            if not _RFC1123_RE.match(namespace.strip()):
                return PrometheusQueryResult(
                    available=False,
                    status_reason="Invalid namespace filter.",
                    samples=[],
                )
            ns_regex = namespace.strip()
        else:
            ns_regex = ".+"
        query = template.replace("{ns_regex}", ns_regex)
        end = datetime.now(timezone.utc)
        start = end - timedelta(minutes=max(5, min(lookback_minutes, 1440)))
        step = max(15, min(step_seconds, 3600))

        timeout = httpx.Timeout(self.query_timeout, connect=self.connect_timeout)
        try:
            async with httpx.AsyncClient(
                base_url=self.base_url,
                timeout=timeout,
                transport=self._transport,
            ) as client:
                res = await client.get(
                    "/api/v1/query_range",
                    headers=self._headers(),
                    params={
                        "query": query,
                        "start": start.isoformat(),
                        "end": end.isoformat(),
                        "step": f"{step}s",
                    },
                )
        except httpx.HTTPError as exc:
            return PrometheusQueryResult(
                available=False,
                status_reason=f"Prometheus unreachable: {exc.__class__.__name__}",
                samples=[],
            )

        if res.status_code != 200:
            return PrometheusQueryResult(
                available=False,
                status_reason=f"Prometheus returned HTTP {res.status_code}.",
                samples=[],
            )

        try:
            body = res.json()
        except Exception:
            return PrometheusQueryResult(
                available=False,
                status_reason="Prometheus returned invalid JSON.",
                samples=[],
            )

        if body.get("status") != "success":
            return PrometheusQueryResult(
                available=False,
                status_reason=str(body.get("error") or "Prometheus query failed."),
                samples=[],
            )

        data = body.get("data", {})
        if data.get("resultType") != "matrix":
            return PrometheusQueryResult(
                available=False,
                status_reason="Unexpected Prometheus resultType.",
                samples=[],
            )

        samples: list[PrometheusSample] = []
        for series in data.get("result", []):
            metric_labels = dict(series.get("metric") or {})
            ns = str(metric_labels.get("namespace", ""))
            pod_name = metric_labels.get("pod") or metric_labels.get("node")
            kind = (
                "pod"
                if "pod" in metric_labels
                else ("node" if "node" in metric_labels else None)
            )

            for pair in series.get("values", []):
                if not isinstance(pair, (list, tuple)) or len(pair) != 2:
                    continue
                raw_ts, raw_val = pair
                try:
                    ts = datetime.fromtimestamp(float(raw_ts), tz=timezone.utc)
                    val = float(raw_val)
                except (TypeError, ValueError):
                    continue
                if not math.isfinite(val):
                    continue
                samples.append(
                    PrometheusSample(
                        metric_name=template_name,
                        value=round(val, 4),
                        timestamp=ts,
                        namespace=ns,
                        resource_name=str(pod_name) if pod_name else None,
                        resource_kind=kind,
                        labels=metric_labels,
                    )
                )

        return PrometheusQueryResult(
            available=True,
            source="prometheus",
            samples=samples,
        )
