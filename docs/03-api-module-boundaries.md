# 03 - API Module Boundaries

## 1. Modular Monolith Design Rules

Each module under `backend/app/modules/<module_name>/` follows a uniform internal layout:

```text
backend/app/modules/<module_name>/
├── router.py        # FastAPI APIRouter, HTTP/WS validation, RBAC dependency injection
├── schemas.py       # Pydantic v2 request/response DTOs (never expose ORM models directly)
├── models.py        # SQLAlchemy 2.0 ORM models owned exclusively by this module
├── repository.py    # Tenant-scoped database queries (requires workspace_id/project_id)
├── service.py       # Business logic, state transitions, audit emission
└── dependencies.py  # Module-specific FastAPI dependencies (optional)
```

### Cross-Module Dependency Rules
1. **No Direct Cross-Module Repository Imports**: Module A must never query Module B's SQLAlchemy tables directly. Cross-module calls go through the owning module's `service.py` or a narrow read interface.
2. **Acyclic Dependency Direction**:
   - `core` & `db` -> zero dependencies on `modules/*`.
   - `audit` -> depended upon by all modules (append-only event recording).
   - `auth`, `users`, `rbac` -> foundational identity/permission layer.
   - `workspaces`, `projects` -> tenant hierarchy layer.
   - `connectors`, `infrastructure`, `monitoring`, `logs` -> observability & target-state layer.
   - `incidents`, `ai_agent` -> triage & proposal layer.
   - `approvals`, `executions`, `deployments`, `operations` -> governed change layer.
   - `security` -> workspace security policies & encrypted secret vault.
3. **Worker Boundary**: `worker/tasks/*` invokes domain services (or dedicated internal orchestration functions) using a fresh async/sync DB session per task; workers never import FastAPI `router.py` or HTTP request objects.

---

## 2. API Prefix & Versioning

- Base prefix: `/api/v1`
- Health endpoints (unauthenticated, minimal info): `GET /health/live`, `GET /health/ready`
- Standard error envelope across all endpoints:
  ```json
  {
    "error": {
      "code": "PERMISSION_DENIED",
      "message": "Human-readable message without internal stack traces",
      "correlation_id": "req_01J..."
    }
  }
  ```

---

## 3. Module-by-Module API Boundaries

### Module 1: Authentication & User Management (`auth`, `users`)
- `POST /api/v1/auth/register` — Register user (gated by config/invite in production; rate-limited)
- `POST /api/v1/auth/login` — Authenticate with email/password, return short-lived access JWT + rotating refresh token
- `POST /api/v1/auth/refresh` — Rotate refresh token (detects token reuse and revokes token family)
- `POST /api/v1/auth/logout` — Revoke current session
- `GET /api/v1/users/me` — Current user profile & workspace memberships
- `PATCH /api/v1/users/me` — Update profile / change password (requires current password)

### Module 2: Role-Based Access Control (`rbac`)
- `GET /api/v1/workspaces/{workspace_id}/roles` — List system & workspace roles + permissions
- `POST /api/v1/workspaces/{workspace_id}/roles` — Create custom role (`rbac.manage`)
- `PATCH /api/v1/workspaces/{workspace_id}/members/{member_id}/role` — Assign workspace role (`members.manage`)
- `PUT /api/v1/workspaces/{workspace_id}/projects/{project_id}/members/{user_id}/role` — Set project-level role override (`members.manage`)

### Module 3: Dashboard & Workspace Management (`workspaces`, `dashboard`)
- `GET /api/v1/workspaces` — List workspaces user belongs to
- `POST /api/v1/workspaces` — Create workspace (creator becomes `owner`)
- `GET /api/v1/workspaces/{workspace_id}` — Workspace details
- `POST /api/v1/workspaces/{workspace_id}/members` — Invite/add member (`members.manage`)
- `GET /api/v1/workspaces/{workspace_id}/dashboard/summary` — Aggregated health, active incidents, pending approvals, connector statuses (`dashboard.read`)

### Module 4: Project Registration & Connector Management (`projects`, `connectors`)
- `GET /api/v1/workspaces/{workspace_id}/projects` — List projects (`projects.read`)
- `POST /api/v1/workspaces/{workspace_id}/projects` — Register project e.g. `Velora Nexus` (`projects.write`)
- `GET /api/v1/workspaces/{workspace_id}/projects/{project_id}` — Project details (`projects.read`)
- `PATCH /api/v1/workspaces/{workspace_id}/projects/{project_id}` — Update project config (`projects.write`)
- `POST /api/v1/workspaces/{workspace_id}/projects/{project_id}/connectors` — Register connector & issue one-time bootstrap token (`connectors.manage`)
- `GET /api/v1/workspaces/{workspace_id}/projects/{project_id}/connectors` — List connectors & health (`connectors.read`)
- `POST /api/v1/workspaces/{workspace_id}/connectors/{connector_id}/rotate` — Issue rotation token (`connectors.manage`)
- `POST /api/v1/workspaces/{workspace_id}/connectors/{connector_id}/revoke` — Immediately revoke connector credentials (`connectors.manage`)
- **Connector Wire Endpoints** (connector token auth, not user JWT):
  - `POST /api/v1/connectors/enroll` — Exchange bootstrap token for access credential
  - `WS /api/v1/connectors/ws` — Outbound persistent control & telemetry channel
  - `POST /api/v1/connectors/heartbeat` — Fallback heartbeat
  - `POST /api/v1/connectors/inventory` — Push K8s/Docker inventory snapshot
  - `POST /api/v1/connectors/commands/{command_id}/result` — Report command execution output

### Module 5: Kubernetes & Docker Integrations (`infrastructure`)
- `GET /api/v1/workspaces/{ws_id}/projects/{proj_id}/infrastructure/resources` — Query cached K8s/Docker inventory (`infra.read`)
- `POST /api/v1/workspaces/{ws_id}/projects/{proj_id}/infrastructure/sync` — Request on-demand inventory refresh (`infra.read`)
- `GET /api/v1/workspaces/{ws_id}/projects/{proj_id}/infrastructure/resources/{resource_id}` — Detailed pod/deployment/container spec & events (`infra.read`)

### Module 6: Infrastructure Monitoring (`monitoring`)
- `GET /api/v1/workspaces/{ws_id}/projects/{proj_id}/monitoring/metrics` — Execute validated, allowlisted PromQL template or bounded metric query via connector (`monitoring.read`)
- `GET /api/v1/workspaces/{ws_id}/projects/{proj_id}/monitoring/alerts` — List alert rules & firing events (`monitoring.read`)
- `POST /api/v1/workspaces/{ws_id}/projects/{proj_id}/monitoring/alerts` — Create/update alert rule (`monitoring.manage`)

### Module 7: Centralized Log Management (`logs`)
- `POST /api/v1/workspaces/{ws_id}/projects/{proj_id}/logs/query` — Bounded LogQL/Docker/K8s log query routed through connector (`logs.read`)
- `GET /api/v1/workspaces/{ws_id}/projects/{proj_id}/logs/sources` — List configured Loki/Fluent Bit/Docker log sources (`logs.read`)
- `POST /api/v1/workspaces/{ws_id}/projects/{proj_id}/logs/saved-queries` — Save query preset (`logs.read`)

### Module 8: AI Agent & Troubleshooting Workflows (`ai_agent`)
- `POST /api/v1/workspaces/{ws_id}/projects/{proj_id}/ai/investigations` — Trigger LangGraph investigation for an incident or resource (`ai.investigate`)
- `GET /api/v1/workspaces/{ws_id}/projects/{proj_id}/ai/investigations/{inv_id}` — Get investigation status, tool call trace, structured diagnosis, and proposals (`ai.read`)
- `POST /api/v1/workspaces/{ws_id}/projects/{proj_id}/ai/proposals/{proposal_id}/submit-for-approval` — Convert AI proposal into a formal `ApprovalRequest` (`approvals.request`)

### Module 9: Incident Management (`incidents`)
- `GET /api/v1/workspaces/{ws_id}/projects/{proj_id}/incidents` — List/filter incidents (`incidents.read`)
- `POST /api/v1/workspaces/{ws_id}/projects/{proj_id}/incidents` — Create manual incident (`incidents.write`)
- `GET /api/v1/workspaces/{ws_id}/projects/{proj_id}/incidents/{incident_id}` — Full incident view + timeline (`incidents.read`)
- `PATCH /api/v1/workspaces/{ws_id}/projects/{proj_id}/incidents/{incident_id}` — Update status/assignee (`incidents.write`)

### Module 10: Approval & Execution Engine (`approvals`, `executions`)
- `GET /api/v1/workspaces/{ws_id}/approvals` — List pending/historical approval requests (`approvals.read`)
- `POST /api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals` — Request approval for an allowlisted operation (`approvals.request`)
- `POST /api/v1/workspaces/{ws_id}/approvals/{approval_id}/decide` — Approve or reject (`approvals.decide`; checks separation-of-duties & snapshot hash)
- `GET /api/v1/workspaces/{ws_id}/projects/{proj_id}/executions` — List execution jobs (`executions.read`)
- `GET /api/v1/workspaces/{ws_id}/projects/{proj_id}/executions/{job_id}` — Inspect pre-checks, command output, post-checks (`executions.read`)

### Module 11: Deployment & Rollback Management (`deployments`)
- `GET /api/v1/workspaces/{ws_id}/projects/{proj_id}/deployments` — Deployment revision history (`deployments.read`)
- `POST /api/v1/workspaces/{ws_id}/projects/{proj_id}/deployments/propose-restart` — Create rollout restart approval request (`deployments.operate`)
- `POST /api/v1/workspaces/{ws_id}/projects/{proj_id}/deployments/propose-rollback` — Create rollback approval request to specific revision (`deployments.operate`)

### Module 12: Scaling & Infrastructure Operations (`operations`)
- `POST /api/v1/workspaces/{ws_id}/projects/{proj_id}/operations/propose-scale` — Create bounded replica scale approval request (`operations.operate`)
- `POST /api/v1/workspaces/{ws_id}/projects/{proj_id}/operations/propose-container-restart` — Create Docker container restart approval request (`operations.operate`)

### Module 13: Audit Logging & Activity History (`audit`)
- `GET /api/v1/workspaces/{ws_id}/audit-logs` — Query immutable audit log with filters (`audit.read`)
- `GET /api/v1/workspaces/{ws_id}/audit-logs/export` — Export filtered audit events as JSONL/CSV (`audit.export`)

### Module 14: Security Settings & Connector Management (`security`)
- `GET /api/v1/workspaces/{ws_id}/security/policies` — View workspace security & approval policies (`security.read`)
- `PUT /api/v1/workspaces/{ws_id}/security/policies` — Update workspace security policies (`security.manage`)
- `GET /api/v1/workspaces/{ws_id}/security/secrets` — List secret metadata (masked, never plaintext) (`security.manage`)
- `POST /api/v1/workspaces/{ws_id}/security/secrets` — Store encrypted LLM key / integration secret (`security.manage`)
- `DELETE /api/v1/workspaces/{ws_id}/security/secrets/{secret_id}` — Revoke/delete secret (`security.manage`)
