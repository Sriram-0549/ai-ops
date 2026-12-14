import re
from dataclasses import dataclass
from typing import Protocol

_SECRET_PATTERNS = [
    re.compile(r"(?i)(password|passwd|secret|token|api_key|apikey)\s*[=:]\s*\S+"),
    re.compile(r"(?i)bearer\s+[A-Za-z0-9._-]+"),
]


def redact_secrets(text: str | None) -> str | None:
    if text is None:
        return None
    cleaned = text
    for pat in _SECRET_PATTERNS:
        cleaned = pat.sub("[REDACTED]", cleaned)
    return cleaned[:2000]


@dataclass(frozen=True)
class AdapterExecutionResult:
    accepted: bool
    started: bool
    completed: bool
    output_summary: str
    error: str | None = None


@dataclass(frozen=True)
class AdapterVerificationResult:
    verified: bool
    summary: str
    details: dict


class ExecutionAdapter(Protocol):
    mode: str

    async def execute(self, action_name: str, parameters: dict) -> AdapterExecutionResult: ...

    async def verify(self, action_name: str, parameters: dict) -> AdapterVerificationResult: ...


class MockExecutionAdapter:
    """Safe local development adapter that never touches real Kubernetes or Docker."""

    mode = "mock"

    async def execute(self, action_name: str, parameters: dict) -> AdapterExecutionResult:
        return AdapterExecutionResult(
            accepted=True,
            started=True,
            completed=True,
            output_summary=(
                f"[mock-adapter] Executed allowlisted action '{action_name}' "
                f"with validated target {parameters}."
            ),
            error=None,
        )

    async def verify(self, action_name: str, parameters: dict) -> AdapterVerificationResult:
        return AdapterVerificationResult(
            verified=True,
            summary=(
                f"[mock-adapter] Read-only verification confirmed '{action_name}' outcome."
            ),
            details={"adapter": "mock", "action": action_name, "target": parameters},
        )


class ConnectorQueuedExecutionAdapter:
    """Queues validated Kubernetes actions for outbound-only authenticated connector execution."""

    mode = "kubernetes"

    async def execute(self, action_name: str, parameters: dict) -> AdapterExecutionResult:
        return AdapterExecutionResult(
            accepted=True,
            started=False,
            completed=False,
            output_summary=(
                f"[k8s-connector] Queued allowlisted action '{action_name}' for "
                f"authenticated connector execution and Kubernetes rollout verification."
            ),
            error=None,
        )

    async def verify(self, action_name: str, parameters: dict) -> AdapterVerificationResult:
        return AdapterVerificationResult(
            verified=False,
            summary="Pending real Kubernetes connector rollout verification.",
            details={"adapter": "kubernetes", "action": action_name, "target": parameters},
        )
