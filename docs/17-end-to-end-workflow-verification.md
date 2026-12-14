# Phase 17 — End-to-End Workflow Verification

## 1. Objective & Scope

Phase 17 verified the existing NEXUS AI application across all 10 critical end-to-end user journeys—from authentication and tenant isolation through infrastructure connections, monitoring/logs unavailable states, AI agent unavailable/proposal flows, incidents, approvals, `MockExecutionAdapter` execution, encrypted Secrets Vault operations, and notifications/audit—using local SQLite/test databases and deterministic mock adapters.

**Strict boundaries maintained:**
- No Kubernetes deployment, Velora connection, or real infrastructure integrations.
- No live external LLM, Prometheus, Loki, Redis, or PostgreSQL instances required by the automated E2E suites.
- `MockExecutionAdapter` remains the active execution adapter.

---

## 2. Workflows Tested

### Backend Full-Stack API E2E (`backend/tests/integration/test_phase17_e2e_journeys.py`)
`test_e2e_all_ten_user_journeys_and_negative_controls` exercises all 10 workflows against the real FastAPI app, SQLAlchemy async session, SQLite test database, RBAC, and `MockExecutionAdapter`:
1. **Authentication:** Unauthenticated `GET /api/v1/workspaces` rejected (`401`), registration of owner/operator/viewer/stranger, invalid login rejected (`401`), valid login (`200`), logout + refresh-token revocation (`401` on reuse).
2. **Workspace & Projects:** Workspace creation, project creation, member invitations (`operator`, `viewer`), and cross-tenant isolation (`403` for non-member).
3. **Connections:** Connector creation (`201`), one-time bootstrap token enrollment (`200`), authenticated heartbeat (`200`), connector revocation (`200`), and post-revocation heartbeat rejection (`401`).
4. **Monitoring & Logs:** Verified honest unavailable states (`prometheus_available: false` on `/monitoring/overview` and `loki_available: false` on `/logs/status`).
5. **AI Agent:** Verified honest unavailable provider state (`available: false` on `/ai/status`) and manual remediation proposal creation.
6. **Incidents:** Incident creation and acknowledgement (`200`).
7. **Approvals:** Approval request submission, separation-of-duties self-approval block (`403`), viewer permission block (`403`), and owner approval (`200`).
8. **Execution:** Execution triggered via `POST /api/v1/workspaces/{ws_id}/projects/{proj_id}/executions` through `MockExecutionAdapter`, verifying `status: "succeeded"` and `verification_status: "verified"`.
9. **Secrets Vault:** Secret creation with masked hint (`****9999`), explicit reveal (`200` returning plaintext), and revocation (`200`).
10. **Notifications & Audit:** Unread notification count, audit event listing, and cross-tenant audit access rejection (`403`).

### Frontend Full-App UI E2E (`frontend/src/tests/FullAppE2E.test.tsx`)
`Full App End-to-End UI Journeys > completes login, workspace load, unread notifications navigation, and honest unavailable states` mounts `<MemoryRouter initialEntries={["/login"]}><App /></MemoryRouter>` with mocked `fetch` responses:
1. Submits invalid credentials on `/login` and verifies error rendering.
2. Submits valid credentials and lands on `/` (`Control Plane` / `Overview`) with active workspace loaded.
3. Verifies the global header notification bell displays the unread count badge (`2`) and navigates to `/audit-admin?tab=notifications` on click.
4. Navigates to `/secrets` (`Secrets Vault`) and verifies the `Encrypted Secrets Vault` UI and `AES-256-GCM` security notice render without runtime errors.

---

## 3. Test Framework & Setup

- **Browser E2E assessment:** Inspected `frontend/package.json`—no Playwright or Cypress framework is installed, and `npx.cmd playwright --version` cannot install Playwright in the sandboxed environment (`ENOTFOUND registry.npmjs.org`).
- **Approach used:** Reused the existing **Vitest (`^3.2.7`) + `@testing-library/react` (`^16.2.0`) + `jsdom`** suite to mount the full `<App />` inside `<MemoryRouter>` for multi-route UI E2E verification, paired with **backend `pytest` (`httpx.AsyncClient`)** against the real FastAPI router/service/database stack.
- **Test isolation:** Dedicated per-test SQLite databases, ephemeral random test-only AES-256-GCM encryption key (`nexus_master_encryption_key`) generated in-test, and no real credentials or external network calls.

---

## 4. Bugs Discovered & Fixes Made

1. **Defensive array handling in `SecretsVaultPage` (`frontend/src/features/security/SecretsVaultPage.tsx`):**
   - **Defect:** During full-app routing to `/secrets` when the projects response did not match an array (e.g., unexpected payload shape), `projects.map(...)` threw `TypeError: projects.map is not a function`.
   - **Fix:** Guarded `setProjects(Array.isArray(projList) ? projList : [])` and `setSecrets(Array.isArray(listRes?.items) ? listRes.items : [])` in `SecretsVaultPage.tsx`.
   - **Regression coverage:** Verified by `frontend/src/tests/FullAppE2E.test.tsx` and `frontend/src/tests/SecretsVaultPage.test.tsx`.

---

## 5. Verification Commands & Exact Results

All checks below were executed **after** the final edit:

| Check | Command | Exact Result |
|---|---|---|
| **Backend pytest (full suite)** | `cd backend; .\.venv\Scripts\pytest.exe -q` | **37 passed, 2 skipped**, 0 failed (104.52s) |
| **Connector pytest (full suite)** | `cd connector; ..\backend\.venv\Scripts\pytest.exe -q` | **11 passed**, 0 skipped, 0 failed (1.07s) |
| **Frontend Vitest (full suite)** | `cd frontend; npm.cmd test -- --run` | **12 test files passed, 16 tests passed**, 0 failed |
| **Backend Ruff lint (new E2E test)** | `.\backend\.venv\Scripts\ruff.exe check backend/tests/integration/test_phase17_e2e_journeys.py --select E,F,I,W --line-length 100` | **All checks passed** (exit code 0) |
| **Frontend TypeScript & Vite build** | `cd frontend; npm.cmd run build` | **0 errors** (`tsc -b && vite build`, 1620 modules transformed) |
| **Browser E2E (Playwright/Chromium)** | N/A | **Not run** (Playwright not installed; offline sandbox) |

### Skipped Tests Explained
- The **2 skipped** backend tests are in `backend/tests/integration/test_phase16_postgres_redis.py` (`TEST_POSTGRES_URL` and `TEST_REDIS_URL` are unset because PostgreSQL 16 and Redis 7 are not running on this Windows host).

---

## 6. Remaining Limitations & Manual Verification

- **Mocked/simulated boundaries:**
  - Frontend tests mock `fetch` HTTP responses rather than hitting a live FastAPI server in a real Chromium browser.
  - Execution uses `MockExecutionAdapter`; real Kubernetes/Docker/Velora execution is intentionally disabled.
  - External telemetry/AI providers (Prometheus, Loki, LLM, PostgreSQL 16, Redis 7) are unconfigured/unavailable in this local Windows test environment.
- **Manual verification still recommended before staging/production:**
  1. Start PostgreSQL 16 and Redis 7 (`infra/compose/docker-compose.dev.yml`), run `alembic upgrade head`, and verify live `TEST_POSTGRES_URL` / `TEST_REDIS_URL` integration tests.
  2. Start the FastAPI backend and Vite dev server locally and walk through all 10 routes in a real desktop browser (Chrome/Edge) to visually confirm layout, responsive behavior, and live cookie/token/API round-trips.
  3. Optionally install Playwright (`npm i -D @playwright/test && npx playwright install chromium`) in an online environment if real browser CI E2E tests are desired.
