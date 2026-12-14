# 06 - Implementation Roadmap

Per Development Rule 1 (**build one module at a time**), NEXUS AI will be implemented incrementally with automated tests, Alembic migrations, and documentation verified at each stage before moving to the next.

---

## Phase 0: Foundation & Local Infrastructure Skeleton
- **Scope**:
  - Initialize `backend/` (`pyproject.toml`, FastAPI app factory, Pydantic settings, structured logging, async SQLAlchemy + Alembic setup, Redis client, standard exception handlers, health endpoints).
  - Initialize `frontend/` (Vite + React + TypeScript + Tailwind CSS base shell, design tokens, API client skeleton).
  - Initialize `infra/compose/docker-compose.dev.yml` (PostgreSQL 16 + Redis 7 for local dev).
- **Verification Gate**: `docker compose up` starts Postgres & Redis; `alembic upgrade head` runs cleanly; `GET /health/live` & `GET /health/ready` pass; backend & frontend test runners execute successfully.

## Phase 1: Authentication, Users & Sessions (Module 1)
- **Scope**:
  - `users` and `user_sessions` tables + Alembic migration.
  - Argon2id password hashing, JWT access tokens, rotating opaque refresh tokens with family reuse detection, Redis rate limiting on `/auth/*`.
  - Frontend Login / Register / Session refresh flow.
- **Verification Gate**: Unit + integration tests for password hashing, login, token refresh rotation, reuse attack revocation, and rate-limit enforcement.

## Phase 2: RBAC & Workspace / Project Isolation (Modules 2, 3 & 4a)
- **Scope**:
  - `roles`, `permissions`, `role_permissions`, `workspaces`, `workspace_members`, `projects`, `project_members` tables + migration + system role seeding.
  - `require_permission()` dependency and `TenantRepository` base isolation layer.
  - Workspace switcher, project registration (e.g. creating `Velora Nexus`), and Dashboard summary skeleton in Frontend.
- **Verification Gate**: Cross-tenant isolation tests (verifying User A in Workspace 1 cannot read/mutate Workspace 2 or unauthorized projects) and RBAC matrix tests across all 5 default roles.

## Phase 3: Audit Logging & Security Settings (Modules 13 & 14)
- **Scope**:
  - Immutable `audit_logs`, `secret_entries` (Fernet/AES-256-GCM encrypted), and `workspace_security_policies` tables + migration.
  - Audit service integrated into Auth, RBAC, Workspace, and Project actions.
  - Frontend Security Settings & Audit Activity History views.
- **Verification Gate**: Tests verifying secrets are encrypted in DB, masked in API responses, never logged in plaintext, and every security/admin mutation emits an audit entry.

## Phase 4: Project Connector & Infrastructure Discovery (Modules 4b & 5)
- **Scope**:
  - `connectors`, `connector_tokens`, `infrastructure_resources` tables + migration.
  - Enrollment (`/connectors/enroll`), outbound WebSocket (`WS /connectors/ws`) + HTTPS fallback, token rotation & revocation.
  - Standalone `connector/` agent with `kubernetes_adapter.py`, `docker_adapter.py`, and `policy_guard.py`.
  - `worker/` Celery setup for periodic inventory reconciliation and stale connector heartbeat detection.
  - Frontend Connector onboarding UI (bootstrap token display, status, revocation) and Infrastructure Inventory explorer.
- **Verification Gate**: End-to-end test connecting a local Docker Connector (and/or local kind/k3d K8s namespace) to NEXUS AI, syncing resources, testing namespace isolation refusal, and testing instant token revocation.

## Phase 5: Infrastructure Monitoring & Centralized Logs (Modules 6 & 7)
- **Scope**:
  - `alert_rules`, `alert_events`, `log_sources`, `saved_log_queries` tables + migration.
  - Connector `prometheus_adapter.py` and `loki_adapter.py` + backend query validation & bounding.
  - Celery beat periodic alert rule evaluator (`monitoring_tasks.py`).
  - Frontend Monitoring charts/alerts and Centralized Log Viewer.
- **Verification Gate**: Integration tests with local Prometheus/Loki stack (`docker-compose.obs.yml`), query validation/bounds tests, and alert firing verification.

## Phase 6: Incident Management (Module 9)
- **Scope**:
  - `incidents` and `incident_events` tables + migration.
  - Automatic incident creation from firing alerts + manual incident creation/assignment/status workflow.
  - Frontend Incident Queue and Incident Timeline detail view.
- **Verification Gate**: Alert-to-incident correlation tests, RBAC tests, and timeline audit verification.

## Phase 7: AI Agent & Troubleshooting Workflows (Module 8)
- **Scope**:
  - `ai_investigations`, `ai_tool_calls`, `ai_action_proposals` tables + migration.
  - Provider-independent LLM adapter (OpenAI / Anthropic / Gemini / OpenAI-compatible) + LangGraph troubleshooting graph running in Celery `ai_tasks.py`.
  - Allowlisted read-only tool registry + telemetry sanitizer/secret redactor + XML-fenced prompt-injection defense + structured Pydantic diagnosis & proposal output.
  - Frontend AI Investigation panel showing reasoning trace, tool calls, root-cause diagnosis, and proposed actions.
- **Verification Gate**: Security tests for prompt injection attempts inside fake pod logs, verification that forbidden tools cannot be called, and mocked + live LLM integration tests for structured diagnosis output.

## Phase 8: Approval Engine, Execution, Deployments & Scaling (Modules 10, 11 & 12)
- **Scope**:
  - `approval_requests`, `approval_decisions`, `execution_jobs`, `deployments` tables + migration.
  - Immutable `snapshot_sha256`, separation-of-duties enforcement, TTL expiration, HMAC-signed `ConnectorCommand` dispatch via Celery `execution_tasks.py`.
  - Connector handlers for `k8s.rollout_restart`, `k8s.scale_deployment`, `k8s.rollback_deployment`, `docker.restart_container` with pre/post health checks.
  - Frontend Approvals Queue, Execution Trace viewer, and Deployment/Scaling controls.
- **Verification Gate**: End-to-end tests proving unapproved/expired/tampered/self-approved commands are rejected, and approved commands execute safely on a test Docker/K8s workload with full audit trail.

## Phase 9: Kubernetes Production Readiness & Velora Nexus Integration
- **Scope**:
  - Production Dockerfiles, `infra/k8s/nexus-ai/` manifests (Ingress TLS, NetworkPolicies, non-root security contexts, resource limits), and `infra/k8s/sample-connector/` for `velora-nexus`.
  - Full security regression suite, load/rate-limit verification, and operator deployment documentation.
- **Verification Gate**: Verified deployment in local Kubernetes cluster (`nexus-ai` namespace) managing a separate `velora-nexus` namespace via least-privilege connector.

---

## Current Local Implementation Status (Phases 1–10)
- **Phases 1–8**: Auth, RBAC/Workspaces/Projects, Connectors & Standalone Agent, Monitoring & Alerts, Logs & Events, LangGraph AI Agent, and Incidents implemented and verified locally.
- **Phase 9 (Human Approval & Security Hardening)**: Implemented (`0008_approvals`, `0009_phase9_security_hardening`); legacy Phase 7 direct approval endpoints retired (`410 Gone`), concurrent decision race fixed, and snapshot verification hardened ([09-phase-9-security-verification.md](09-phase-9-security-verification.md)).
- **Phase 10 (Secure Execution Engine)**: Implemented with `MockExecutionAdapter`, allowlisted action registry, strict formal-approval revalidation, idempotency, and post-execution verification ([10-secure-execution-engine.md](10-secure-execution-engine.md)).
