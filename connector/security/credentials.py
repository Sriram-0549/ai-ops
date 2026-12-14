import json
import os
from datetime import datetime, timezone
from pathlib import Path

from pydantic import BaseModel


class StoredCredential(BaseModel):
    """Persisted connector access credential issued upon enrollment."""

    connector_id: str
    workspace_id: str
    project_id: str
    access_token: str
    token_prefix: str
    expires_at: datetime

    def is_expired(self) -> bool:
        exp = self.expires_at
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        return exp <= datetime.now(timezone.utc)


class CredentialStore:
    """Atomic, file-permission-restricted storage for connector credentials."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> StoredCredential | None:
        if not self.path.exists():
            return None
        raw = self.path.read_text(encoding="utf-8")
        data = json.loads(raw)
        return StoredCredential.model_validate(data)

    def save(self, cred: StoredCredential) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self.path.with_suffix(".tmp")
        payload = cred.model_dump_json(indent=2)
        tmp_path.write_text(payload, encoding="utf-8")
        try:
            os.chmod(tmp_path, 0o600)
        except OSError:
            pass
        os.replace(tmp_path, self.path)
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass

    def clear(self) -> None:
        if self.path.exists():
            self.path.unlink()
