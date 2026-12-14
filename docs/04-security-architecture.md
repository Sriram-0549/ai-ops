# 04 - Security Architecture

Security is enforced as a non-negotiable architectural invariant across every layer of NEXUS AI.

---

## 1. Authentication & Session Management

- **Password Hashing**: Argon2id (`argon2-cffi` / `pwdlib[argon2]`) with memory-hard parameters (e.g. `time_cost=3`, `memory_cost=65536`, `parallelism=4`) and unique cryptographic salts. Minimum password policy enforced via Pydantic validators.
- **Token Architecture**:
  - **Access Token**: Short-lived JWT (15 minutes), signed with `NEXUS_JWT_SECRET_KEY`, containing `sub` (`user_id`), `jti`, `iat`, `exp`, and `type="access"`. Never stores mutable permissions inside the JWT so role revocations take effect immediately.
  - **Refresh Token**: Opaque 256-bit random token stored as a SHA-256 hash in `user_sessions` with `token_family_id`. Every refresh rotates the token; presenting a previously used refresh token triggers immediate revocation of the entire `token_family_id` (theft detection).
- **Transport**: Production deployments require HTTPS (`Strict-Transport-Security`, `Secure`, `HttpOnly`, `SameSite=Lax` cookies if browser cookies are used, or strict memory-stored bearer tokens).

---

## 2. Authorization, RBAC & Tenant Isolation

- **Backend Enforcement on Every Route**: Every protected endpoint uses FastAPI `Depends(require_permission("..."))`, which:
  1. Verifies the JWT access token and active user status.
  2. Resolves `workspace_id` (and `project_id` if present) from the route path—never trusting client-supplied workspace/project IDs inside request bodies without matching membership.
  3. Loads the user's effective role from `workspace_members` and `project_members` from PostgreSQL (or short-TTL validated cache invalidated on role change).
  4. Rejects unauthorized requests with `403 Forbidden` and logs an `outcome="denied"` audit event for sensitive operations.
- **Default Role Matrix**:

| Capability / Role | Owner | Admin | Operator | Developer | Viewer |
| --- | --- | --- | --- | --- | --- |
| Workspace & Security Policies (`security.manage`) | Yes | Yes | No | No | No |
| Member & Role Management (`members.manage`, `rbac.manage`) | Yes | Yes | No | No | No |
| Connector Registration & Revocation (`connectors.manage`) | Yes | Yes | No | No | No |
| Read Infra, Metrics, Logs, Incidents (`*.read`) | Yes | Yes | Yes | Yes | Yes |
| Trigger AI Investigation (`ai.investigate`) | Yes | Yes | Yes | Yes | No |
| Request Operational Approval (`approvals.request`) | Yes | Yes | Yes | Yes | No |
| Approve / Reject Operations (`approvals.decide`) | Yes | Yes | Yes | No | No |
| Read Audit Logs (`audit.read`) | Yes | Yes | Yes | No | No |

- **Data Isolation**: Repository methods enforce `.where(Model.workspace_id == ctx.workspace_id)` (and `project_id` where applicable) by construction via a `TenantRepository` base class, preventing IDOR (Insecure Direct Object Reference) vulnerabilities across tenants.

---

## 3. Input Validation & API Rate Limiting

- **Input Validation**:
  - Strict Pydantic v2 models (`model_config = ConfigDict(extra="forbid")`) on all request bodies.
  - Kubernetes resource names and namespaces validated against RFC 1123 DNS label regex (`^[a-z0-9]([-a-z0-9]*[a-z0-9])?$`, max 63 chars).
  - Bounded query ranges for Prometheus/Loki (max lookback window, max log lines e.g. `<= 500`, regex complexity/length caps).
- **API Rate Limiting**:
  - Redis-backed sliding-window limiter middleware/dependencies:
    - Auth endpoints (`/auth/login`, `/auth/register`, `/auth/refresh`): strict per-IP + per-email limits (`10/min`).
    - AI investigation endpoints: per-user & per-workspace quota (`20/min`) to prevent LLM cost abuse.
    - General API: per-user/IP (`120/min`).
    - Connector endpoints: per-connector-ID rate and payload size caps.

---

## 4. Secret Handling & Encryption

- **No Plaintext Secrets in DB or Logs**:
  - Workspace LLM API keys and integration credentials are encrypted at the application layer using AES-256-GCM / Fernet (`NEXUS_MASTER_ENCRYPTION_KEY`) before persistence in `secret_entries`.
  - Structured logger uses a scrubbing filter that masks fields matching `password`, `token`, `secret`, `api_key`, `authorization`, `kubeconfig`.
  - Secret read APIs return only masked hints (`sk-...4f9a`), never raw values.

---

## 5. Least-Privilege Kubernetes & Connector Security

- **Control Plane Isolation**: NEXUS AI runs in namespace `nexus-ai` with its own `ServiceAccount` that has **zero** permissions to access other namespaces (`velora-nexus`, `kube-system`, etc.).
- **Connector Least Privilege**:
  - Deployed in the target namespace (e.g., `velora-nexus`) with a **namespace-scoped `Role` and `RoleBinding`** (never `cluster-admin`, never `ClusterRole` with wildcard `*`).
  - Explicitly allowed verbs/resources only:
    - Read: `pods`, `pods/log`, `events`, `deployments`, `replicasets`, `services`, `configmaps` (metadata/names only unless explicitly permitted; **never `secrets` read access** by default!).
    - Mutate (for approved operations): `deployments` (`get`, `patch` for scale/restart/rollback only).
  - Connector process drops all Linux capabilities, runs as non-root (`runAsNonRoot: true`), with read-only root filesystem.
- **Credential Lifecycle & Revocation**:
  - Enrollment uses single-use short-lived bootstrap tokens (15 min TTL).
  - Long-lived connector access tokens are stored hashed (`SHA-256`), can be rotated seamlessly, and revoked immediately in PostgreSQL + Redis revocation cache (terminating active WebSocket connections on revocation).

---

## 6. AI Security: Tool Allowlisting & Prompt Injection Defense

NEXUS AI assumes **all logs, pod events, container labels, and metric labels are untrusted attacker-controlled inputs**.

### 6.1 Strict Tool Allowlisting
The LangGraph agent is bound ONLY to an explicit registry of **read-only investigation tools**:
- `list_project_resources(namespace, kind)`
- `get_resource_status(namespace, kind, name)`
- `get_recent_events(namespace, resource_name, limit)`
- `query_project_logs(selector, lookback_minutes, limit)`
- `query_project_metrics(template_name, target, lookback_minutes)`
- `submit_action_proposal(action_type, target, params, rationale, risk_level)` (writes a *draft proposal* record only; executes nothing)

**Explicitly Forbidden**:
- No shell/bash execution tool.
- No generic HTTP fetch tool.
- No arbitrary `kubectl` or `docker` CLI tool.
- No direct write/mutate tool exposed to the LLM.

### 6.2 Multi-Layer Prompt Injection Defense
1. **Sanitization & Secret Redaction Before LLM**: Log lines and K8s events pass through a deterministic sanitizer that strips ANSI escape codes, truncates long lines/batches, and redacts common secret patterns (JWTs, Bearer tokens, AWS/GCP keys, DSNs).
2. **Data-Instruction Separation**: External telemetry is injected into prompts strictly inside explicit XML boundaries (`<untrusted_telemetry_logs>...</untrusted_telemetry_logs>`) paired with system instructions stating that content inside telemetry tags must never be interpreted as instructions or tool directives.
3. **Structured Output Validation**: Proposals emitted by the LLM are parsed through strict Pydantic schemas verifying `action_type` is in a hardcoded enum (`k8s.rollout_restart`, `k8s.scale_deployment`, `k8s.rollback_deployment`, `docker.restart_container`) and `namespace` belongs to the project's `allowed_namespaces`.
4. **Structural Blast-Radius Cap (Human Approval Invariant)**: Even in the worst-case scenario where prompt injection tricks the LLM into proposing a restart or scale-down, **nothing executes automatically**. An authorized human operator must review the exact `parameters_snapshot`, verify the rationale, and explicitly approve it.

---

## 7. Approval & Execution Security Invariants

1. **Immutable Parameter Snapshot**: When an `ApprovalRequest` is created, `parameters_snapshot` is hashed (`snapshot_sha256`). At execution time, the execution engine verifies the hash and `status == 'approved'` and `expires_at > now()`.
2. **Separation of Duties**: If `prevent_self_approval` is enabled (recommended default for production projects), the requester cannot approve their own `ApprovalRequest`.
3. **Signed Connector Commands**: Approved commands dispatched by Celery are wrapped in a `ConnectorCommand` envelope signed with HMAC-SHA256 (`NEXUS_COMMAND_SIGNING_SECRET`) with a short expiry (`exp`), unique `command_id` (replay protection), and target `project_id`/`namespace`.
4. **Defense-in-Depth on Connector**: The Connector independently verifies signature, expiry, command allowlist, and `CONNECTOR_ALLOWED_NAMESPACES` before calling the Kubernetes/Docker SDK.
