# Phase 18 — Deployments & Rollbacks and Scaling & Operations

## 1. Overview

Implemented the two previously planned NEXUS AI modules as real, connection-dependent, governance-enforced application modules:
- **Deployments & Rollbacks (`deployments`)**
- **Scaling & Operations (`operations`)**

Both modules are provider-neutral (supporting Kubernetes first and Docker/hybrid connectors) and reuse existing authentication, RBAC (`deployments.read`, `deployments.operate`, `operations.operate`), workspace/project isolation, connector lifecycle tracking, `ApprovalService`, `ExecutionService` (`MockExecutionAdapter`), and `AuditService`.

**Scope boundaries preserved:**
- Velora is **not** connected and no Velora-specific connector was added.
- No deployment or live Kubernetes/Docker cluster execution occurs; all execution remains gated behind `ApprovalRequest` + `MockExecutionAdapter` (explicitly labeled `[mock-adapter]` / `Mock Adapter`).

---

## 2. Connection-Dependent Lifecycle

Implemented in `backend/app/modules/deployments/connection_context.py` (`resolve_project_connection`, `require_ready_connection`):
- **`no_connection`**: No connector registered for the project -> Frontend displays a Connection Required empty state with a **Connect Application** action (`/connections`); backend rejects operational proposals (`409 Conflict`).
- **`unavailable`**: Active connector exists in `pending`, `enrolling`, `disconnected`, or `error` state -> Frontend displays an honest unavailable banner with connector status/`last_error` and disables controls; backend rejects operations (`409 Conflict`).
- **`revoked`**: Connector is `revoked` or `is_active=False` -> Operations are disabled immediately (`409 Conflict`).
- **`ready`**: Active connector has `status == "connected"` -> Discovered workloads from `InfrastructureResource` are shown and governed operational proposals are enabled.
- **Tenant isolation**: All queries filter strictly by `workspace_id` and `project_id`; non-members receive `403`, and wrong-project connectors do not unlock operations on other projects.

---

## 3. Governance & Execution Architecture

1. **Allowlisted Action Registry (`backend/app/modules/executions/registry.py`)**:
   - Added `k8s.deploy_version` (`DeployVersionParams`: `namespace`, `deployment`, `image`, `tag` with strict OCI image/tag validation and forbidden shell character checks).
   - Reused `k8s.rollback_deployment`, `k8s.rollout_restart`, `k8s.scale_deployment`, and `docker.restart_container`.
2. **No Direct Uncontrolled Execution**:
   - `POST /deployments/deploy`, `POST /deployments/rollback`, `POST /operations/scale`, and `POST /operations/restart` **never** execute directly.
   - Each endpoint validates the `ready` connection + allowlisted action + RBAC permission, creates a `RemediationProposal` and formal `ApprovalRequest` (immutable SHA-256 snapshot), and records an `AuditRecord` (`deployments.deploy_requested`, `deployments.rollback_requested`, `operations.scale_requested`, `operations.restart_requested`).
3. **Approval & Execution Chain**:
   - Reviewers approve via `POST /approvals/{id}/approve` (enforcing separation of duties).
   - Operators execute via `POST /executions` (`ExecutionService` + `MockExecutionAdapter`).
   - Overview endpoints enrich history rows with `requested_by`, `approved_by`, `executed_by`, `adapter_mode`, `status`, `verification_status`, and `error_message`.

---

## 4. Files Created & Modified

### Backend
- `backend/app/modules/executions/registry.py` — Added `DeployVersionParams` and `k8s.deploy_version`.
- `backend/app/modules/deployments/__init__.py`
- `backend/app/modules/deployments/connection_context.py` — Shared connection resolver, workload/history queries, and governed proposal creation.
- `backend/app/modules/deployments/schemas.py`
- `backend/app/modules/deployments/service.py`
- `backend/app/modules/deployments/router.py` — `GET /deployments/overview`, `POST /deployments/deploy`, `POST /deployments/rollback`.
- `backend/app/modules/operations/__init__.py`
- `backend/app/modules/operations/schemas.py`
- `backend/app/modules/operations/service.py`
- `backend/app/modules/operations/router.py` — `GET /operations/overview`, `POST /operations/scale`, `POST /operations/restart`.
- `backend/app/main.py` — Registered `deployments_router` and `operations_router`; updated `MODULE_CATALOG` status for `deployments` and `operations` from `planned` to `active`.
- `backend/tests/integration/test_phase18_deployments_operations.py`

### Frontend
- `frontend/src/lib/api.ts` — Added `deploymentsApi`, `operationsApi`, and typed overview/request interfaces.
- `frontend/src/features/deployments/DeploymentsPage.tsx`
- `frontend/src/features/operations/OperationsPage.tsx`
- `frontend/src/App.tsx` — Added `/deployments` and `/operations` protected routes.
- `frontend/src/components/AppShell.tsx` — Added `Deployments & Rollbacks` and `Scaling & Operations` navigation items.
- `frontend/src/tests/DeploymentsPage.test.tsx`
- `frontend/src/tests/OperationsPage.test.tsx`

---

## 5. Verification Results (Run After Final Edit)

| Check | Command | Exact Result |
|---|---|---|
| **Backend pytest (full suite)** | `cd backend; .\.venv\Scripts\pytest.exe -q` | **39 passed, 2 skipped**, 0 failed (106.24s) |
| **Connector pytest (full suite)** | `cd connector; ..\backend\.venv\Scripts\pytest.exe -q` | **12 passed**, 0 skipped, 0 failed (1.08s) |
| **Frontend Vitest (full suite)** | `cd frontend; npm.cmd test -- --run` | **14 test files passed, 20 tests passed**, 0 failed |
| **Backend + Connector Ruff lint** | `.\backend\.venv\Scripts\ruff.exe check backend/app/modules/executions backend/app/modules/connectors/schemas.py backend/app/modules/connectors/router.py backend/tests/integration/test_phase18_real_k8s_connector_execution.py connector/adapters/kubernetes/executor.py connector/app/client.py connector/app/runner.py connector/tests/test_kubernetes_executor.py --select E,F,I,W --line-length 100` | **All checks passed** (exit code 0) |
| **Frontend TypeScript & Vite build** | `cd frontend; npm.cmd run build` | **0 errors** (`tsc -b && vite build`, 1622 modules transformed) |

---

## 6. Real Kubernetes Connector Execution Architecture

To bridge the outbound-only connector architecture without exposing Kubernetes APIs publicly or giving the central backend cluster-admin credentials:
- **Backend Queueing (`ConnectorQueuedExecutionAdapter`, `EXECUTION_ADAPTER_MODE=kubernetes`):** `ExecutionService.trigger_execution()` validates the project's active `connected` connector, persists the job as `status="queued"` and `verification_status="pending"`, and never marks it `succeeded` until the connector confirms real rollout state.
- **Outbound Connector Poll & Result (`GET /api/v1/connectors/executions/pending`, `POST /api/v1/connectors/executions/{job_id}/result`):** Authenticated connectors atomically claim queued jobs scoped to their `project_id` and `allowed_namespaces` (`queued` -> `running`), execute only the 4 allowlisted `AppsV1Api` operations via `connector/adapters/kubernetes/executor.py` (`KubernetesExecutor`), verify `ready_replicas == desired_replicas` and `observed_generation >= generation`, and report the verified outcome back to `ExecutionService.complete_connector_execution()`.

*Note on skipped tests:* The 2 skipped backend tests are `test_phase16_postgres_redis.py` live PostgreSQL 16 and Redis 7 tests (`TEST_POSTGRES_URL` and `TEST_REDIS_URL` are unset on this Windows host).
