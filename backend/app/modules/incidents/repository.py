import uuid

from sqlalchemy import func, or_, select

from app.db.repository import TenantRepository
from app.modules.incidents.models import (
    Incident,
    IncidentEvidenceRef,
    IncidentTimelineEvent,
)


class IncidentTenantRepository(TenantRepository[Incident]):
    """Tenant-isolated repository for incidents, timeline events, and evidence refs."""

    model = Incident

    async def next_incident_number(self, project_id: uuid.UUID) -> int:
        res = await self.session.execute(
            select(func.max(Incident.incident_number)).where(
                Incident.workspace_id == self.workspace_id,
                Incident.project_id == project_id,
            )
        )
        current_max = res.scalar_one()
        return int(current_max or 0) + 1

    async def get_by_id(self, project_id: uuid.UUID, incident_id: uuid.UUID) -> Incident | None:
        res = await self.session.execute(
            self.scoped_select().where(
                Incident.project_id == project_id,
                Incident.id == incident_id,
            )
        )
        return res.scalar_one_or_none()

    async def get_active_by_alert_fingerprint(
        self, project_id: uuid.UUID, fingerprint: str
    ) -> Incident | None:
        res = await self.session.execute(
            self.scoped_select().where(
                Incident.project_id == project_id,
                Incident.alert_fingerprint == fingerprint,
                Incident.status.in_(["open", "acknowledged", "investigating"]),
            )
        )
        return res.scalar_one_or_none()

    async def list_incidents(
        self,
        project_id: uuid.UUID,
        *,
        status: str | None = None,
        severity: str | None = None,
        assigned_to: uuid.UUID | None = None,
        source: str | None = None,
        q: str | None = None,
        limit: int = 25,
        offset: int = 0,
    ) -> tuple[list[Incident], int]:
        base = self.scoped_select().where(Incident.project_id == project_id)
        if status:
            base = base.where(Incident.status == status)
        if severity:
            base = base.where(Incident.severity == severity)
        if assigned_to is not None:
            base = base.where(Incident.assigned_to == assigned_to)
        if source:
            base = base.where(Incident.source == source)
        if q:
            base = base.where(
                or_(Incident.title.ilike(f"%{q}%"), Incident.description.ilike(f"%{q}%"))
            )

        total_res = await self.session.execute(select(func.count()).select_from(base.subquery()))
        total = int(total_res.scalar_one())
        rows = (
            await self.session.execute(
                base.order_by(Incident.created_at.desc()).limit(limit).offset(offset)
            )
        ).scalars().all()
        return list(rows), total

    async def get_overview_counts(self, project_id: uuid.UUID) -> dict[str, int]:
        rows = (
            await self.session.execute(
                self.scoped_select().where(Incident.project_id == project_id)
            )
        ).scalars().all()
        return {
            "total": len(rows),
            "open_count": sum(1 for r in rows if r.status == "open"),
            "acknowledged_count": sum(1 for r in rows if r.status == "acknowledged"),
            "investigating_count": sum(1 for r in rows if r.status == "investigating"),
            "resolved_count": sum(1 for r in rows if r.status == "resolved"),
            "closed_count": sum(1 for r in rows if r.status == "closed"),
            "critical_open": sum(
                1
                for r in rows
                if r.severity == "critical"
                and r.status in {"open", "acknowledged", "investigating"}
            ),
        }

    async def list_timeline(self, incident_id: uuid.UUID) -> list[IncidentTimelineEvent]:
        res = await self.session.execute(
            select(IncidentTimelineEvent)
            .where(
                IncidentTimelineEvent.workspace_id == self.workspace_id,
                IncidentTimelineEvent.incident_id == incident_id,
            )
            .order_by(IncidentTimelineEvent.created_at.asc())
        )
        return list(res.scalars().all())

    async def list_evidence_refs(self, incident_id: uuid.UUID) -> list[IncidentEvidenceRef]:
        res = await self.session.execute(
            select(IncidentEvidenceRef)
            .where(
                IncidentEvidenceRef.workspace_id == self.workspace_id,
                IncidentEvidenceRef.incident_id == incident_id,
            )
            .order_by(IncidentEvidenceRef.created_at.asc())
        )
        return list(res.scalars().all())

    async def get_evidence_ref(
        self, incident_id: uuid.UUID, evidence_type: str, reference_id: uuid.UUID
    ) -> IncidentEvidenceRef | None:
        res = await self.session.execute(
            select(IncidentEvidenceRef).where(
                IncidentEvidenceRef.workspace_id == self.workspace_id,
                IncidentEvidenceRef.incident_id == incident_id,
                IncidentEvidenceRef.evidence_type == evidence_type,
                IncidentEvidenceRef.reference_id == reference_id,
            )
        )
        return res.scalar_one_or_none()
