import re
import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

RFC1123_LABEL_RE = re.compile(r"^[a-z0-9]([-a-z0-9]*[a-z0-9])?$")


def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.strip().lower()).strip("-")
    return slug[:80] or "project"


class ProjectSettingsSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")

    log_retention_days: int = Field(default=14, ge=1, le=365)
    auto_triage_enabled: bool = Field(default=False)
    max_replicas_limit: int = Field(default=20, ge=1, le=100)
    alert_cooldown_seconds: int = Field(default=300, ge=30, le=86400)


class ProjectCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=2, max_length=120)
    slug: str | None = Field(default=None, min_length=2, max_length=80, pattern=r"^[a-z0-9][a-z0-9-]*$")
    environment: Literal["dev", "staging", "prod"] = "dev"
    runtime_type: Literal["kubernetes", "docker", "hybrid"] = "kubernetes"
    primary_namespace: str | None = Field(default=None, max_length=63)
    description: str | None = Field(default=None, max_length=500)
    settings: ProjectSettingsSchema = Field(default_factory=ProjectSettingsSchema)

    @field_validator("slug")
    @classmethod
    def normalize_slug(cls, value: str | None) -> str | None:
        return value.strip().lower() if value else None

    @field_validator("primary_namespace")
    @classmethod
    def validate_namespace(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        cleaned = value.strip().lower()
        if not RFC1123_LABEL_RE.match(cleaned):
            raise ValueError(
                "primary_namespace must be a valid RFC 1123 DNS label (lowercase alphanumeric and '-')."
            )
        return cleaned

    def resolved_slug(self) -> str:
        return self.slug or _slugify(self.name)


class ProjectUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=2, max_length=120)
    environment: Literal["dev", "staging", "prod"] | None = None
    runtime_type: Literal["kubernetes", "docker", "hybrid"] | None = None
    primary_namespace: str | None = Field(default=None, max_length=63)
    description: str | None = Field(default=None, max_length=500)
    is_active: bool | None = None
    settings: ProjectSettingsSchema | None = None

    @field_validator("primary_namespace")
    @classmethod
    def validate_namespace(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        cleaned = value.strip().lower()
        if not RFC1123_LABEL_RE.match(cleaned):
            raise ValueError(
                "primary_namespace must be a valid RFC 1123 DNS label (lowercase alphanumeric and '-')."
            )
        return cleaned


class ProjectOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workspace_id: uuid.UUID
    name: str
    slug: str
    environment: str
    runtime_type: str
    primary_namespace: str | None
    description: str | None
    settings: ProjectSettingsSchema
    created_by: uuid.UUID
    is_active: bool
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_orm_project(cls, project) -> "ProjectOut":
        return cls(
            id=project.id,
            workspace_id=project.workspace_id,
            name=project.name,
            slug=project.slug,
            environment=project.environment,
            runtime_type=project.runtime_type,
            primary_namespace=project.primary_namespace,
            description=project.description,
            settings=ProjectSettingsSchema(**(project.settings_json or {})),
            created_by=project.created_by,
            is_active=project.is_active,
            created_at=project.created_at,
            updated_at=project.updated_at,
        )
