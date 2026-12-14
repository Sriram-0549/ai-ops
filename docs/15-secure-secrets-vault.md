# 15 - Secure Encrypted Secrets Vault

**Status:** Implemented & Verified Locally  
**Migration:** `0012_secrets_vault` (`secret_entries`)

---

## 1. Architecture & Encryption Design

- **Algorithm**: `AES-256-GCM` via `cryptography.hazmat.primitives.ciphers.aead.AESGCM` (`backend/app/modules/security/crypto.py`).
- **Key Source**: Loaded exclusively from `NEXUS_MASTER_ENCRYPTION_KEY` (`Settings.nexus_master_encryption_key`) as a 32-byte (256-bit) base64/urlsafe-base64 key. Missing, malformed, or `"CHANGE_ME"` placeholder keys fail safely (`503 Service Unavailable`) and **never** fall back to plaintext.
- **Unique Nonces & AAD**: Every encryption generates a fresh 12-byte (`96-bit`) `os.urandom(12)` nonce and authenticates Associated Authenticated Data (`{workspace_id}:{project_id|workspace}:{secret_name}:v{key_version}`).
- **Key Versioning & Backup**: Each `SecretEntry` records `key_version` to support future key rotation. Production operators should back up `NEXUS_MASTER_ENCRYPTION_KEY` in an external KMS/secret manager separately from database backups.

---

## 2. Database Model (`secret_entries`)

- `backend/app/modules/security/models.py` (`SecretEntry`) and `backend/alembic/versions/0012_secrets_vault.py`:
  - Stores binary `encrypted_value` (`LargeBinary`), 12-byte `nonce`, `key_version`, non-recoverable `masked_hint` (`****1234` or `****`), `scope` (`workspace` | `project`), `status` (`active` | `revoked`), `last_accessed_at`, and `UniqueConstraint("workspace_id", "project_id", "name")`.
  - Revoking a secret sets `status = "revoked"`, overwrites `encrypted_value = b""`, `nonce = b""`, `masked_hint = "[REVOKED]"`, and blocks future reveal/update (`409 Conflict`).

---

## 3. API Endpoints & RBAC

Prefix: `/api/v1/workspaces/{workspace_id}/security/secrets`
- `GET /status` (`security.read`): Reports configuration status and algorithm without exposing key material.
- `GET ""` (`security.read`): Lists secret metadata only (optional `project_id`, `include_revoked`). Never returns plaintext or ciphertext.
- `POST ""` (`security.manage`, rate-limited): Encrypts and stores a workspace- or project-scoped secret.
- `POST /{secret_id}/reveal` (`security.manage`, rate-limited): Authenticates AAD + ciphertext, updates `last_accessed_at`, records `secret_revealed` audit event, and returns plaintext.
- `PATCH /{secret_id}` (`security.manage`, rate-limited): Rotates secret value (new nonce) or updates description.
- `POST /{secret_id}/revoke` & `DELETE /{secret_id}` (`security.manage`, rate-limited): Revokes and clears encrypted payload.

---

## 4. Audit Integration & Frontend

- **Audit**: `SecretVaultService` records `secret_created`, `secret_revealed`, `secret_updated`, `secret_revoked`, and `secret_decryption_failed` (`AuditRecord`) with zero plaintext, key, or ciphertext in audit metadata.
- **Frontend**: `SecretsVaultPage` (`/secrets`) displays vault status, masked hints, create/update/revoke (with inline confirmation), and explicit **Reveal / Hide** in React component state only (never written to `localStorage`, `sessionStorage`, or logs).

---

## 5. Verification Results & Limitations

- **Backend pytest**: **34 passed**, `0` failed, `0` skipped (`109.26s`).
- **Connector pytest**: **11 passed**, `0` failed, `0` skipped (`1.39s`).
- **Frontend Vitest**: **11 test files, 15 tests passed**, `0` failed (`48.94s`).
- **Frontend Production Build**: `tsc -b && vite build` passed (`0` errors).
- **Ruff Lint**: **All checks passed!**
- **Limitations**: Automatic re-encryption migration of existing rows across multiple active `NEXUS_MASTER_ENCRYPTION_KEY` versions is left for future KMS integration; currently only the active key version is configured via `NEXUS_MASTER_ENCRYPTION_KEY`.
