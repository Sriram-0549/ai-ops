# 10 - Secure Execution Engine

**Status:** Implemented & Verified Locally (Mock Adapter)  
**Migration:** `0010_executions` (`execution_jobs`, `execution_audit_events`)

---

## 1. Architecture & Separation of Duties

Phase 10 enforces a strict separation between AI investigation, formal human approval, and deterministic execution:

1. **AI Agent (Phase 7)**: Read-only investigation; creates `RemediationProposal` recommendations (never executes).
2. **Formal Human Approval (Phase 9)**: Captures immutable canonical JSON `proposal_snapshot_json` + `snapshot_sha256`, enforces separation of duties (`requested_by != decided_by`), and records a single atomic `ApprovalDecision`.
3. **Secure Execution Engine (Phase 10)**: Independently revalidates the `ApprovalRequest`, `ApprovalDecision`, `RemediationProposal`, `snapshot_sha256`, expiration, RBAC (`executions.run`), and allowlisted action policy before invoking the execution adapter and running a separate read-only verification stage.

---

## 2. Approval Verification & Policy Rules

`ExecutionService._validate_execution_authority()` verifies all of the following before authorizing any job:
- `ApprovalRequest` exists in `(workspace_id, project_id)` and `status == "approved"`.
- `expires_at > utcnow()`.
- Exactly one `ApprovalDecision` exists with `decision == "approve"` and `decided_by != requested_by`.
- `verify_proposal_snapshot(approval, proposal)` passes (canonical SHA-256 + live proposal match; fails closed if proposal missing).
- `validate_allowlisted_action()` confirms `action_name` is in `ACTION_REGISTRY`, parameters match the strict `extra="forbid"` Pydantic schema, target matches `affected_resource`, and no shell metacharacters exist.
- `RemediationProposal.approval_status` alone NEVER authorizes execution.

---

## 3. Allowlisted Action Registry

| Action ID | Resource | Parameters | Risk | Timeout |
| --- | --- | --- | --- | --- |
| `k8s.rollout_restart` | `Deployment` | `namespace`, `deployment` (RFC 1123) | `medium` | `120s` |
| `k8s.scale_deployment` | `Deployment` | `namespace`, `deployment`, `replicas` (`0..50`) | `high` | `120s` |
| `k8s.rollback_deployment` | `Deployment` | `namespace`, `deployment`, `revision?` (`1..10000`) | `high` | `180s` |
| `docker.restart_container` | `Container` | `container_name` (safe identifier) | `medium` | `60s` |

Unknown actions, `manual.config_review`, unknown parameters, arbitrary shell strings, and target mismatches are rejected with `422`.

---

## 4. Execution Lifecycle & Database Models

- **`execution_jobs`** (`ExecutionJob`):
  - `UniqueConstraint("approval_request_id", name="uq_execution_job_single_approval")` guarantees one approved request cannot execute twice.
  - `UniqueConstraint("project_id", "idempotency_key", name="uq_execution_job_project_idempotency")` provides safe idempotent retries.
  - States: `pending`, `validating`, `authorized`, `queued`, `running`, `succeeded`, `failed`, `cancelled`, `timed_out`, `verification_failed`.
- **`execution_audit_events`** (`ExecutionAuditEvent`):
  - Append-only audit events (`execution_authorized`, `execution_started`, `execution_completed`, `execution_verified`, `execution_verification_failed`, `execution_failed`, `execution_timed_out`, `execution_cancelled`).
- **Verification Gate**: An action is marked `succeeded` only when `adapter.verify()` returns `verified=True`. Otherwise it transitions to `verification_failed`.

---

## 5. API Endpoints

Prefix: `/api/v1/workspaces/{workspace_id}/projects/{project_id}/executions`
- `GET /overview` (`executions.read`)
- `GET /actions` (`executions.read`)
- `POST ""` (`executions.run`, rate-limited)
- `GET ""` (`executions.read`, filters: `status`, `approval_request_id`, `incident_id`, `limit`, `offset`)
- `GET /{execution_id}` (`executions.read`)
- `GET /{execution_id}/audit` (`executions.read`)
- `POST /{execution_id}/cancel` (`executions.run`, rate-limited)

---

## 6. Frontend & Local Verification

- **Frontend**: `ExecutionsPage` (`/executions`) displays overview cards, approved requests ready for execution, allowlisted registry, execution history, verification status, and audit trail.
- **Local Adapter**: Uses `MockExecutionAdapter` (`adapter_mode = "mock"`). Real Kubernetes/Docker execution remains disabled in local development.
- **Limitations & Production Requirements**: Live connector command dispatch requires signed outbound WebSocket/HTTPS connector channel enablement, PostgreSQL with `SELECT ... FOR UPDATE`, and cluster-scoped RBAC outside the control plane.
