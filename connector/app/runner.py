import asyncio
import logging

from adapters.kubernetes.client import KubernetesClientWrapper
from adapters.kubernetes.discovery import KubernetesDiscoveryCollector
from adapters.kubernetes.executor import KubernetesExecutor
from adapters.kubernetes.resources import KubernetesEventBatch
from app.buffer import BoundedBatchBuffer
from app.client import (
    ConnectorApiClient,
    ConnectorAuthRevokedError,
    ConnectorTransientError,
)
from app.config import ConnectorSettings
from app.heartbeat import HeartbeatManager
from app.state import ConnectorRuntimeState, RuntimeStatus
from security.credentials import CredentialStore, StoredCredential
from security.redaction import sanitize_error

logger = logging.getLogger(__name__)


class ConnectorRunner:
    """Coordinates enrollment, credential rotation, heartbeat, discovery, and shutdown."""

    def __init__(
        self,
        settings: ConnectorSettings,
        *,
        api_client: ConnectorApiClient | None = None,
        credential_store: CredentialStore | None = None,
        k8s_client_factory=None,
    ) -> None:
        self.settings = settings
        self.api_client = api_client or ConnectorApiClient(settings)
        self.credential_store = credential_store or CredentialStore(settings.credential_store_path)
        self.state = ConnectorRuntimeState()
        self.heartbeat_manager = HeartbeatManager(self.api_client, self.state)
        self._k8s_client_factory = k8s_client_factory or self._default_k8s_factory
        self._stop_event = asyncio.Event()
        self._consumed_bootstrap_tokens: set[str] = set()
        self.event_buffer: BoundedBatchBuffer[KubernetesEventBatch] = BoundedBatchBuffer(
            max_batches=20
        )

    def _default_k8s_factory(self) -> KubernetesClientWrapper:
        return KubernetesClientWrapper(
            kubeconfig_path=self.settings.kubeconfig_path,
            kube_context=self.settings.kube_context,
            in_cluster=self.settings.in_cluster,
            timeout_seconds=self.settings.k8s_timeout_seconds,
        )

    def request_shutdown(self) -> None:
        self.state.status = RuntimeStatus.STOPPED
        self._stop_event.set()

    async def ensure_enrolled(self) -> StoredCredential | None:
        """Load valid stored credential or enroll using a bootstrap token."""
        cred = self.credential_store.load()
        if cred is not None and not cred.is_expired():
            return cred

        boot_secret = self.settings.bootstrap_token
        raw_boot = boot_secret.get_secret_value() if boot_secret else None
        if not raw_boot or raw_boot in self._consumed_bootstrap_tokens:
            self.state.mark_revoked(
                "No valid stored credential or unused bootstrap token available."
            )
            return None

        self.state.status = RuntimeStatus.ENROLLING
        try:
            cred = await self.api_client.enroll(raw_boot)
            self._consumed_bootstrap_tokens.add(raw_boot)
            self.credential_store.save(cred)
            self.state.mark_connected()
            logger.info(
                "Connector %s enrolled for project %s (prefix=%s)",
                cred.connector_id,
                cred.project_id,
                cred.token_prefix,
            )
            return cred
        except ConnectorAuthRevokedError as exc:
            self._consumed_bootstrap_tokens.add(raw_boot)
            self.state.mark_revoked(sanitize_error(exc))
            logger.error("Enrollment rejected (%s): %s", exc.code, sanitize_error(exc))
            return None
        except ConnectorTransientError as exc:
            self.state.mark_disconnected(sanitize_error(exc))
            logger.warning("Transient enrollment error: %s", sanitize_error(exc))
            return None

    async def run_once(self, cred: StoredCredential) -> StoredCredential | None:
        """Execute one heartbeat + discovery cycle. Returns cred or None if revoked."""
        ok = await self.heartbeat_manager.beat(cred)
        if not ok:
            # Revoked/rotated on server -> clear stale credential and re-enroll if rotated
            self.credential_store.clear()
            if self.settings.bootstrap_token:
                raw_boot = self.settings.bootstrap_token.get_secret_value()
                if raw_boot not in self._consumed_bootstrap_tokens:
                    return await self.ensure_enrolled()
            return None

        collector = KubernetesDiscoveryCollector(
            connector_id=cred.connector_id,
            project_id=cred.project_id,
            allowed_namespaces=self.settings.allowed_namespaces,
            client_factory=self._k8s_client_factory,
        )
        report = collector.collect()
        if report.discovery_status in {"collected", "partial"}:
            self.state.last_successful_collection_at = report.collected_at

        try:
            await self.api_client.send_inventory(cred, report)
        except ConnectorAuthRevokedError as exc:
            self.state.mark_revoked(sanitize_error(exc))
            self.credential_store.clear()
            return None
        except ConnectorTransientError as exc:
            self.state.mark_disconnected(sanitize_error(exc))

        event_batch = collector.collect_events()
        self.event_buffer.push(event_batch)
        while len(self.event_buffer) > 0:
            pending_batch = self.event_buffer.peek_all()[0]
            try:
                await self.api_client.send_events(cred, pending_batch)
                self.event_buffer.pop_left()
            except ConnectorAuthRevokedError as exc:
                self.state.mark_revoked(sanitize_error(exc))
                self.credential_store.clear()
                return None
            except ConnectorTransientError as exc:
                self.state.mark_disconnected(sanitize_error(exc))
                break

        await self.process_pending_executions(cred)
        return cred

    async def process_pending_executions(self, cred: StoredCredential) -> None:
        """Poll and execute allowlisted Kubernetes jobs queued for this connector."""
        try:
            jobs = await self.api_client.fetch_pending_executions(cred)
        except ConnectorAuthRevokedError as exc:
            self.state.mark_revoked(sanitize_error(exc))
            self.credential_store.clear()
            return
        except ConnectorTransientError as exc:
            self.state.mark_disconnected(sanitize_error(exc))
            return

        if not jobs:
            return

        executor = KubernetesExecutor(
            allowed_namespaces=self.settings.allowed_namespaces,
            client_factory=self._k8s_client_factory,
        )
        for job in jobs:
            outcome = executor.execute_and_verify(
                action_name=str(job["action_name"]),
                parameters=dict(job.get("parameters") or {}),
                job_allowed_namespaces=list(job.get("allowed_namespaces") or []),
            )
            try:
                await self.api_client.report_execution_result(
                    cred,
                    str(job["job_id"]),
                    {
                        "completed": outcome.completed,
                        "verified": outcome.verified,
                        "output_summary": outcome.output_summary,
                        "error": outcome.error,
                        "verification_summary": outcome.verification_summary,
                        "verification_details": outcome.verification_details or {},
                    },
                )
            except ConnectorAuthRevokedError as exc:
                self.state.mark_revoked(sanitize_error(exc))
                self.credential_store.clear()
                return
            except ConnectorTransientError as exc:
                self.state.mark_disconnected(sanitize_error(exc))
                return

    async def run_forever(self) -> None:
        """Main connector loop with exponential backoff, jitter, and graceful shutdown."""
        cred: StoredCredential | None = None
        while not self._stop_event.is_set():
            if cred is None:
                cred = await self.ensure_enrolled()
                if cred is None:
                    if self.state.status == RuntimeStatus.REVOKED:
                        logger.error("Stopping connector due to revoked/missing credentials.")
                        break
                    delay = self.state.compute_backoff(
                        self.settings.reconnect_base_seconds,
                        self.settings.reconnect_max_seconds,
                    )
                    try:
                        await asyncio.wait_for(self._stop_event.wait(), timeout=delay)
                    except TimeoutError:
                        continue
                    break

            cred = await self.run_once(cred)
            if cred is None and self.state.status == RuntimeStatus.REVOKED:
                logger.error("Connector credentials revoked; shutting down cleanly.")
                break

            wait_seconds = (
                self.state.compute_backoff(
                    self.settings.reconnect_base_seconds,
                    self.settings.reconnect_max_seconds,
                )
                if self.state.consecutive_failures > 0
                else float(self.settings.heartbeat_interval_seconds)
            )
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=wait_seconds)
            except TimeoutError:
                continue

        self.state.status = RuntimeStatus.STOPPED
        logger.info("NEXUS AI Connector stopped.")
