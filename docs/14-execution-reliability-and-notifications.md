# 14 - Execution Reliability & Notification UX

**Status:** Implemented & Verified Locally (`MockExecutionAdapter`)  

---

## 1. Problems Addressed

1. **Execution Transaction Boundary**: Previously, `ExecutionService.trigger_execution()` flushed `ExecutionJob` (`status="running"`) without committing before awaiting `adapter.execute()`, holding an uncommitted DB write transaction open across external adapter I/O.
2. **Global Notification Indicator**: Unread notifications were only visible inside `/audit-admin`; there was no global header indicator or quick navigation shortcut.

---

## 2. Files Modified & Created

- **Backend**:
  - `backend/app/modules/executions/service.py`: Added `await self.session.commit()` (with `IntegrityError` rollback → `409 Conflict` and `await self.session.refresh(job)`) immediately after recording `execution_authorized` and `execution_started` audit events and **before** `adapter.execute()`.
  - `backend/tests/integration/test_phase14_execution_tx.py`: Added `test_execution_commits_running_state_before_adapter_io` and `test_execution_persists_exception_and_timeout_in_new_transaction`.
- **Frontend**:
  - `frontend/src/components/AppShell.tsx`: Added global Notification Bell button + unread badge (`99+` cap) in the header, polling `notificationsApi.getUnreadCount(activeWorkspaceId)` every 30s and on route/workspace changes, navigating to `/audit-admin?tab=notifications`, and failing gracefully on API errors.
  - `frontend/src/features/admin/AuditAdminPage.tsx`: Added `useSearchParams()` support for `?tab=notifications|admin|audit`.
  - `frontend/src/tests/AppShell.test.tsx`: Added 3 Vitest tests covering unread badge rendering, zero-unread state, API failure resilience, and click navigation.

---

## 3. Security & Reliability Considerations

- All Phase 9/10 approval, separation-of-duties, snapshot SHA-256, `ACTION_REGISTRY` allowlist, `uq_execution_job_single_approval`, and `uq_execution_job_project_idempotency` protections remain intact.
- `notificationsApi.getUnreadCount` is scoped by `activeWorkspaceId` and authenticated JWT; API failures never break navigation.

---

## 4. Exact Verification Results

- **Backend pytest** (`cd backend; .\.venv\Scripts\pytest.exe -q`): **30 passed**, `0` failed, `0` skipped (`111.07s`).
- **Connector pytest** (`cd connector; ..\backend\.venv\Scripts\pytest.exe -q`): **11 passed**, `0` failed, `0` skipped (`1.49s`).
- **Frontend Vitest** (`cd frontend; npm.cmd test -- --run`): **10 test files, 14 tests passed**, `0` failed (`59.62s`).
- **Frontend Production Build** (`cd frontend; npm.cmd run build`): `tsc -b && vite build` passed (`0` errors).
- **Ruff Lint** (`backend/app/modules/executions/service.py`, `backend/tests/integration/test_phase14_execution_tx.py`): **All checks passed!**

---

## 5. Remaining Limitations

- Execution continues to use `MockExecutionAdapter` (`adapter_mode = "mock"`); real Kubernetes/Docker/Velora execution remains disabled.
- Live PostgreSQL and Redis were not connected in this local SQLite test run.
