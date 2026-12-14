import asyncio
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.core.config import Settings
from app.db.session import get_session_factory
from app.modules.logs.repository import LogsTenantRepository
from app.modules.monitoring.alert_engine import AlertEvaluator
from app.modules.monitoring.repository import MonitoringTenantRepository
from app.modules.projects.models import Project

logger = logging.getLogger(__name__)


class MonitoringBackgroundRunner:
    """Non-overlapping background loop for alert evaluation and metric retention pruning."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._stop_event = asyncio.Event()
        self._task: asyncio.Task | None = None
        self._project_locks: dict[str, asyncio.Lock] = {}
        self._failures = 0

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._run_loop())

    async def stop(self) -> None:
        self._stop_event.set()
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def run_cycle(self) -> None:
        factory = get_session_factory()
        async with factory() as session:
            projects = (
                await session.execute(select(Project).where(Project.is_active.is_(True)))
            ).scalars().all()

            cutoff = datetime.now(timezone.utc) - timedelta(
                days=self.settings.monitoring_metric_retention_days
            )
            log_cutoff = datetime.now(timezone.utc) - timedelta(
                days=self.settings.logs_retention_days
            )
            for proj in projects:
                lock = self._project_locks.setdefault(str(proj.id), asyncio.Lock())
                if lock.locked():
                    continue
                async with lock:
                    await AlertEvaluator(session, proj.workspace_id).evaluate_project(proj.id)
                    await MonitoringTenantRepository(
                        session, proj.workspace_id
                    ).prune_metrics_before(proj.id, cutoff)
                    await LogsTenantRepository(session, proj.workspace_id).prune_before(
                        proj.id, log_cutoff
                    )
            await session.commit()

    async def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                await asyncio.wait_for(self.run_cycle(), timeout=30.0)
                self._failures = 0
                delay = float(self.settings.monitoring_collection_interval_seconds)
            except asyncio.CancelledError:
                break
            except Exception as exc:
                self._failures += 1
                delay = min(300.0, 5.0 * (2 ** min(self._failures, 5)))
                logger.warning("Background monitoring cycle failed: %s", exc)

            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=delay)
            except TimeoutError:
                continue
