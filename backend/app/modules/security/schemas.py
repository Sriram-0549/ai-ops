import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

_SECRET_NAME_PATTERN = r"^[a-zA-Z0-9][a-zA-Z0-9._-]{1,119}$"


class SecretCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=2, max_length=120, pattern=_SECRET_NAME_PATTERN)
    value: str = Field(min_length=1, max_length=16384, repr=False)
    project_id: uuid.UUID | None = None
    description: str = Field(default="", max_length=500)


class SecretUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    value: str | None = Field(default=None, min_length=1, max_length=16384, repr=False)
    description: str | None = Field(default=None, max_length=500)


class SecretMetadataOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workspace_id: uuid.UUID
    project_id: uuid.UUID | None
    name: str
    scope: str
    description: str
    key_version: int
    masked_hint: str
    status: str
    created_by: uuid.UUID
    updated_by: uuid.UUID | None
    revoked_by: uuid.UUID | None
    revoked_at: datetime | None
    last_accessed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class SecretListOut(BaseModel):
    items: list[SecretMetadataOut]
    total: int


class SecretRevealOut(BaseModel):
    id: uuid.UUID
    workspace_id: uuid.UUID
    project_id: uuid.UUID | None
    name: str
    scope: str
    key_version: int
    value: str = Field(repr=False)
    revealed_at: datetime


class VaultStatusOut(BaseModel):
    configured: bool
    algorithm: str
    key_version: int
    error: str | None = None
