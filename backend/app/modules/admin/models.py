import uuid

from sqlalchemy import Boolean, ForeignKey, Integer, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class WorkspaceConfiguration(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Per-workspace governance, notification, and retention configuration."""

    __tablename__ = "workspace_configurations"

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        unique=True,
        index=True,
        nullable=False,
    )
    approval_ttl_minutes: Mapped[int] = mapped_column(Integer, default=60, nullable=False)
    prevent_self_approval: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    incident_auto_create: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    incident_auto_resolve: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    notify_on_incident: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    notify_on_approval: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    audit_retention_days: Mapped[int] = mapped_column(Integer, default=90, nullable=False)
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
