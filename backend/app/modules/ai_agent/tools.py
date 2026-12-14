import asyncio
import time
import uuid
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.modules.connectors.service import ConnectorService
from app.modules.logs.service import LogsService
from app.modules.monitoring.service import MonitoringService

ALLOWED_READ_ONLY_TOOLS: frozenset[str] = frozenset(
    {
        "get_monitoring_overview",
        "get_infrastructure_health",
        "list_active_alerts",
        "list_historical_alerts",
        "get_cpu_memory_metrics",
        "search_logs",
        "search_k8s_events",
        "inspect_nodes",
        "inspect_pods",
        "inspect_deployments",
        "inspect_services",
        "get_resource_history",
        "get_connector_collection_status",
    }
)


class ToolDeniedError(Exception):
    """Raised when an unapproved or non-read-only tool is requested."""


class BoundedToolArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    limit: int = Field(default=25, ge=1, le=50)
    severity: str | None = Field(default=None, max_length=16)
    namespace: str | None = Field(default=None, max_length=63)
    lookback_minutes: int = Field(default=60, ge=5, le=1440)


@dataclass
class ToolExecutionResult:
    tool_name: str
    sanitized_args: dict
    status: str
    record_count: int
    evidence_summary: str
    duration_ms: int
    data: Any


class ReadOnlyToolRegistry:
    """Strictly allowlisted, tenant-scoped, read-only DevOps investigation tools."""

    def __init__(
        self,
        *,
        session: AsyncSession,
        workspace_id: uuid.UUID,
        project_id: uuid.UUID,
        settings: Settings,
        tool_timeout_seconds: float = 5.0,
    ) -> None:
        self.session = session
        self.workspace_id = workspace_id
        self.project_id = project_id
        self.settings = settings
        self.tool_timeout_seconds = tool_timeout_seconds
        self.monitoring = MonitoringService(session, workspace_id, settings)
        self.logs = LogsService(session, workspace_id, settings)
        self.connectors = ConnectorService(session, workspace_id)

    async def execute(
        self, tool_name: str, raw_args: dict | None = None
    ) -> ToolExecutionResult:
        if tool_name not in ALLOWED_READ_ONLY_TOOLS:
            raise ToolDeniedError(f"Tool '{tool_name}' is not in the read-only allowlist.")

        args = BoundedToolArgs.model_validate(raw_args or {})
        start = time.monotonic()

        try:
            data, count, summary = await asyncio.wait_for(
                self._dispatch(tool_name, args),
                timeout=self.tool_timeout_seconds,
            )
            elapsed = int((time.monotonic() - start) * 1000)
            return ToolExecutionResult(
                tool_name=tool_name,
                sanitized_args=args.model_dump(exclude_none=True),
                status="success",
                record_count=count,
                evidence_summary=summary[:500],
                duration_ms=elapsed,
                data=data,
            )
        except TimeoutError:
            elapsed = int((time.monotonic() - start) * 1000)
            return ToolExecutionResult(
                tool_name=tool_name,
                sanitized_args=args.model_dump(exclude_none=True),
                status="timeout",
                record_count=0,
                evidence_summary=(
                    f"Tool '{tool_name}' timed out after {self.tool_timeout_seconds}s."
                ),
                duration_ms=elapsed,
                data={"error": "timeout"},
            )
        except Exception as exc:
            elapsed = int((time.monotonic() - start) * 1000)
            return ToolExecutionResult(
                tool_name=tool_name,
                sanitized_args=args.model_dump(exclude_none=True),
                status="error",
                record_count=0,
                evidence_summary=f"Tool '{tool_name}' failed: {exc.__class__.__name__}",
                duration_ms=elapsed,
                data={"error": exc.__class__.__name__},
            )

    async def _dispatch(self, tool_name: str, args: BoundedToolArgs) -> tuple[Any, int, str]:
        pid = self.project_id
        if tool_name in {"get_monitoring_overview", "get_infrastructure_health"}:
            ov = await self.monitoring.get_overview(pid)
            return (
                ov.model_dump(mode="json"),
                1,
                f"Health: {ov.health_status}, resources: {ov.total_resources}",
            )

        if tool_name == "list_active_alerts":
            alerts = await self.monitoring.list_alert_instances(pid, status_filter="firing")
            items = [a.model_dump(mode="json") for a in alerts[: args.limit]]
            return items, len(items), f"Found {len(items)} firing alert(s)."

        if tool_name == "list_historical_alerts":
            alerts = await self.monitoring.list_alert_instances(pid)
            items = [a.model_dump(mode="json") for a in alerts[: args.limit]]
            return items, len(items), f"Retrieved {len(items)} historical alert(s)."

        if tool_name == "get_cpu_memory_metrics":
            met = await self.monitoring.get_metrics(pid, lookback_minutes=args.lookback_minutes)
            msg = (
                "Prometheus metrics retrieved."
                if met.available
                else f"Metrics unavailable: {met.status_reason}"
            )
            return (
                met.model_dump(mode="json"),
                len(met.cpu_series) + len(met.memory_series),
                msg,
            )

        if tool_name == "search_logs":
            res = await self.logs.search_logs(
                pid,
                severity=args.severity,
                namespace=args.namespace,
                limit=args.limit,
            )
            items = [i.model_dump(mode="json") for i in res.items]
            return items, len(items), f"Retrieved {len(items)} log entry(ies)."

        if tool_name == "search_k8s_events":
            res = await self.logs.search_events(
                pid,
                namespace=args.namespace,
                limit=args.limit,
            )
            items = [i.model_dump(mode="json") for i in res.items]
            return items, len(items), f"Retrieved {len(items)} Kubernetes event(s)."

        if tool_name in {
            "inspect_nodes",
            "inspect_pods",
            "inspect_deployments",
            "inspect_services",
        }:
            kind_map = {
                "inspect_nodes": "node",
                "inspect_pods": "pod",
                "inspect_deployments": "deployment",
                "inspect_services": "service",
            }
            kind = kind_map[tool_name]
            rows = await self.monitoring.list_resources(
                pid, resource_kind=kind, namespace=args.namespace
            )
            items = [r.model_dump(mode="json") for r in rows[: args.limit]]
            return items, len(items), f"Inspected {len(items)} {kind}(s)."

        if tool_name == "get_resource_history":
            hist = await self.monitoring.list_history(pid, limit=args.limit)
            items = [h.model_dump(mode="json") for h in hist]
            return items, len(items), f"Retrieved {len(items)} resource state transition(s)."

        if tool_name == "get_connector_collection_status":
            conns = await self.connectors.list_connectors(pid)
            cols = await self.monitoring.list_collection_records(pid)
            payload = {
                "connectors": [c.model_dump(mode="json") for c in conns[:10]],
                "recent_collections": [c.model_dump(mode="json") for c in cols[:10]],
            }
            return payload, len(conns), f"Found {len(conns)} connector(s)."

        raise ToolDeniedError(f"Unhandled tool '{tool_name}'.")
