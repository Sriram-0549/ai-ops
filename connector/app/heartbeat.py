import logging

from app.client import (
    ConnectorApiClient,
    ConnectorAuthRevokedError,
    ConnectorTransientError,
)
from app.state import ConnectorRuntimeState
from security.credentials import StoredCredential
from security.redaction import sanitize_error

logger = logging.getLogger(__name__)


class HeartbeatManager:
    """Sends authenticated heartbeats and updates runtime connection state."""

    def __init__(
        self,
        client: ConnectorApiClient,
        state: ConnectorRuntimeState,
    ) -> None:
        self.client = client
        self.state = state

    async def beat(
        self,
        cred: StoredCredential,
        *,
        report_error: str | None = None,
    ) -> bool:
        """Send a single heartbeat. Returns False if credentials are revoked."""
        try:
            await self.client.send_heartbeat(
                cred,
                status="error" if report_error else "connected",
                error_message=report_error,
            )
            if report_error:
                self.state.mark_error(report_error)
            else:
                self.state.mark_connected()
            return True
        except ConnectorAuthRevokedError as exc:
            logger.error("Connector credential rejected (%s): %s", exc.code, sanitize_error(exc))
            self.state.mark_revoked(sanitize_error(exc))
            return False
        except ConnectorTransientError as exc:
            msg = sanitize_error(exc)
            logger.warning("Transient heartbeat failure: %s", msg)
            self.state.mark_disconnected(msg)
            return True
