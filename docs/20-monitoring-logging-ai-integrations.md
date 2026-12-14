# Phase 20 — Real Prometheus, Grafana Loki, and AI Provider Integrations

## 1. Overview

Phase 20 hardened NEXUS AI's external monitoring, logging, and AI provider integrations while preserving strict tenant isolation, input/query injection defenses, sensitive-data redaction, and honest unavailable states.

**Honest live-service verification status:**
- **Prometheus:** Verified via `httpx.MockTransport` unit/integration tests; **not** verified against a live Prometheus server on this Windows host.
- **Grafana Loki:** Verified via `httpx.MockTransport` unit/integration tests; **not** verified against a live Loki server on this Windows host.
- **AI Providers (`openai`, `openai_compatible`, `anthropic`, `gemini`):** Verified via `httpx.MockTransport` test doubles; **not** verified against live external LLM APIs (no API keys committed or configured locally).

---

## 2. Prometheus Integration

- **Files:** `backend/app/modules/monitoring/prometheus_client.py`, `backend/app/core/config.py`
- **Environment variables:**
  - `PROMETHEUS_URL`
  - `PROMETHEUS_BEARER_TOKEN` (backend-only; never exposed to frontend)
  - `PROMETHEUS_CONNECT_TIMEOUT_SECONDS` (default `5.0`)
  - `PROMETHEUS_QUERY_TIMEOUT_SECONDS` (default `10.0`)
- **Security & Reliability:**
  - Only allowlisted PromQL templates (`cpu_utilization`, `memory_utilization`, `pod_cpu`, `pod_memory`) are permitted—arbitrary raw user PromQL is never accepted.
  - `namespace` parameters are strictly validated against `_RFC1123_RE` to block PromQL regex injection.
  - Added `PrometheusClient.check_health()` (`/-/ready`) and bounded series/point limits.
  - Returns `available=False` with a clear `status_reason` when unconfigured, timed out, or unreachable.

---

## 3. Grafana Loki Integration

- **Files:** `backend/app/modules/logs/loki_client.py`, `backend/app/modules/logs/service.py`, `backend/app/core/config.py`
- **Environment variables:**
  - `LOKI_URL`
  - `LOKI_BEARER_TOKEN` (backend-only; never exposed to frontend)
  - `LOKI_TIMEOUT_SECONDS` (default `10.0`)
- **Security & Reliability:**
  - `namespace`, `pod`, and `workload` filters are strictly validated against `_RFC1123_RE` to block LogQL injection.
  - `LogsService.query_loki()` checks requested `namespace` against the project's active `Connector.allowed_namespaces` (`403 Forbidden` if out of scope).
  - Every returned log message passes through `sanitize_untrusted_text()`, redacting bearer tokens, passwords, secrets, and prompt-injection delimiters.
  - Added `LokiClient.check_health()` (`/ready`).

---

## 4. AI Provider Integration

- **Files:** `backend/app/modules/ai_agent/provider.py`, `backend/app/core/config.py`
- **Environment variables:**
  - `AI_PROVIDER` (`openai` | `openai_compatible` | `anthropic` | `gemini`)
  - `AI_MODEL`
  - `AI_API_KEY` (backend-only; `CHANGE_ME*` placeholders are treated as unconfigured)
  - `AI_BASE_URL`
  - `AI_CONNECT_TIMEOUT_SECONDS`, `AI_REQUEST_TIMEOUT_SECONDS`, `AI_MAX_CONTEXT_CHARS`, `AI_MAX_OUTPUT_TOKENS`
- **Added `GeminiProvider`:** Calls Google Gemini `generateContent` REST API with `x-goog-api-key` header, `responseMimeType: "application/json"`, strict timeouts, and `StructuredDiagnosisOutput` schema validation.
- **Governance preserved:** AI recommendations never execute infrastructure changes; all proposals continue through `ApprovalRequest` and `ExecutionService`.

---

## 5. Verification Results (Run After Final Edit)

| Check | Command | Exact Result |
|---|---|---|
| **Backend pytest (full suite)** | `cd backend; .\.venv\Scripts\pytest.exe -q` | **44 passed, 4 skipped**, 0 failed (166.66s) |
| **Connector pytest (full suite)** | `cd connector; ..\backend\.venv\Scripts\pytest.exe -q` | **12 passed**, 0 skipped, 0 failed (1.64s) |
| **Frontend Vitest (full suite)** | `cd frontend; npm.cmd test -- --run` | **14 test files passed, 20 tests passed**, 0 failed |
| **Backend Ruff lint** | `.\backend\.venv\Scripts\ruff.exe check backend/app/core/config.py backend/app/modules/monitoring/prometheus_client.py backend/app/modules/logs/loki_client.py backend/app/modules/logs/service.py backend/app/modules/ai_agent/provider.py backend/tests/integration/test_phase20_integrations.py --select E,F,I,W --line-length 100` | **All checks passed** (exit code 0) |
| **Frontend TypeScript & Vite build** | `cd frontend; npm.cmd run build` | **0 errors** (`tsc -b && vite build`, 1622 modules transformed) |

*Skipped tests (4):* The 4 live PostgreSQL 16 and Redis 7 tests in `test_phase16_postgres_redis.py` and `test_phase19_postgres_redis_config_and_live.py` (`TEST_POSTGRES_URL` / `TEST_REDIS_URL` unset).

---

## 6. Manual Live Verification Steps

1. Start local or staging Prometheus, Loki, and set `PROMETHEUS_URL`, `LOKI_URL`, `AI_PROVIDER`, `AI_MODEL`, and `AI_API_KEY` in `.env` (never commit `.env`).
2. Verify `GET /api/v1/workspaces/{ws}/projects/{proj}/monitoring/metrics` returns real PromQL series and `available: true`.
3. Verify `GET /api/v1/workspaces/{ws}/projects/{proj}/logs/loki` returns sanitized Loki log entries scoped to the project's allowed namespaces.
4. Verify `GET /api/v1/workspaces/{ws}/projects/{proj}/ai/status` reports `configured: true, available: true` and an AI investigation produces structured root causes and approval-gated proposals.
