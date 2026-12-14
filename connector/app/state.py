import random
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum


class RuntimeStatus(str, Enum):
    INITIALIZING = "initializing"
    ENROLLING = "enrolling"
    CONNECTED = "connected"
    DISCONNECTED = "disconnected"
    REVOKED = "revoked"
    ERROR = "error"
    STOPPED = "stopped"


@dataclass
class ConnectorRuntimeState:
    """Tracks live connector lifecycle, collection timestamps, and backoff."""

    status: RuntimeStatus = RuntimeStatus.INITIALIZING
    last_heartbeat_at: datetime | None = None
    last_successful_collection_at: datetime | None = None
    consecutive_failures: int = 0
    last_error: str | None = None

    def mark_connected(self) -> None:
        self.status = RuntimeStatus.CONNECTED
        self.last_heartbeat_at = datetime.now(timezone.utc)
        self.consecutive_failures = 0
        self.last_error = None

    def mark_error(self, message: str) -> None:
        self.status = RuntimeStatus.ERROR
        self.consecutive_failures += 1
        self.last_error = message[:450]

    def mark_disconnected(self, message: str | None = None) -> None:
        self.status = RuntimeStatus.DISCONNECTED
        self.consecutive_failures += 1
        if message:
            self.last_error = message[:450]

    def mark_revoked(self, message: str = "Connector credentials revoked.") -> None:
        self.status = RuntimeStatus.REVOKED
        self.last_error = message[:450]

    def compute_backoff(self, base_seconds: float, max_seconds: float) -> float:
        exponent = max(0, self.consecutive_failures - 1)
        ceiling = min(max_seconds, base_seconds * (2**exponent))
        return round(ceiling * random.uniform(0.5, 1.0), 3)
