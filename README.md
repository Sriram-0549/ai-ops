# NEXUS AI

**NEXUS AI** is a standalone, security-first AI-powered DevOps management platform built as a FastAPI modular monolith with a React/TypeScript/Vite frontend and an independent read-only Python infrastructure connector.

> **Current Status:** Phases 1–12 Implemented & Verified Locally (SQLite development mode + `MockExecutionAdapter`).

---

## Features Implemented (Phases 1–11)

1. **Authentication & Security Foundation**: Argon2id password hashing, short-lived JWT access tokens, rotating refresh tokens with reuse detection, session revocation, and rate limiting (Redis with local memory fallback).
2. **RBAC, Workspaces & Projects**: Multi-tenant workspaces (`owner`, `admin`, `operator`, `developer`, `viewer`), custom roles, project-level overrides, and strict `TenantRepository` isolation.
3. **Infrastructure Connection Management**: Project-scoped connectors, one-time SHA-256-hashed bootstrap tokens, enrollment, heartbeats, credential rotation, and instant revocation.
4. **Lightweight Infrastructure Connector**: Standalone `connector/` agent with read-only Kubernetes discovery, bounded event buffering, and exponential backoff.
5. **Infrastructure Monitoring & Alerts**: Resource inventory sync, history, rule-based alerts, and optional Prometheus metrics integration (honest unavailable state when unconfigured).
6. **Centralized Logs & Events**: Log/event ingestion, secret redaction, filtering, and optional Loki integration (honest unavailable state when unconfigured).
7. **LangGraph AI DevOps Agent**: Read-only allowlisted investigation tools, XML-fenced prompt-injection defense, and structured remediation proposals (optional external LLM provider).
8. **Incident Management**: Manual and alert-driven incident lifecycle, append-only timeline, evidence linking, and AI investigation correlation.
9. **Human Approval & Governance**: Immutable SHA-256 proposal snapshots, separation of duties, atomic single-decision concurrency control, and TTL expiration.
10. **Secure Execution Engine**: Allowlisted action registry (`k8s.rollout_restart`, `k8s.scale_deployment`, `k8s.rollback_deployment`, `docker.restart_container`), formal approval revalidation, idempotency, post-execution verification, and `MockExecutionAdapter`.
11. **Audit, Notifications & Administration**: Append-only workspace audit log + JSON export, incident/approval/execution notifications, workspace configuration, member suspension/reactivation, and system health.

---

## Technology Stack

- **Backend**: Python 3.13, FastAPI, SQLAlchemy (async), Alembic, Pydantic v2, Argon2id, JWT
- **Frontend**: React 19, TypeScript, Vite, Tailwind CSS, Vitest
- **Database**: SQLite (`aiosqlite`) for local development; PostgreSQL-compatible schema & triggers
- **Connector**: Standalone Python package (`connector/`)

---

## Local Development Setup (Windows PowerShell)

### 1. Prerequisites
- Python 3.12+ (`backend/.venv` already configured)
- Node.js 20+ (`npm.cmd`)

### 2. Environment Configuration
Copy `.env.example` to `.env` if not already present. Default local settings use SQLite and in-memory rate-limiting fallback—no AWS, Docker, Kubernetes, or paid LLM keys are required to start locally.

### 3. Database Migration
```powershell
cd backend
.\.venv\Scripts\alembic.exe upgrade head
```

### 4. Start Backend API
```powershell
cd backend
.\.venv\Scripts\uvicorn.exe app.main:app --reload --port 8000
```
- API Docs: `http://127.0.0.1:8000/api/docs`
- Health Checks: `GET /api/v1/health/live` and `GET /api/v1/health/ready`

### 5. Start Frontend Dashboard
```powershell
cd frontend
npm.cmd run dev
```
- UI: `http://127.0.0.1:5173`

### 6. Start Standalone Connector (Optional)
See `connector/README.md` for local enrollment and dry-run configuration.

---

## Running Tests & Quality Checks

```powershell
# Backend tests
cd backend; .\.venv\Scripts\pytest.exe -q

# Connector tests
cd connector; ..\backend\.venv\Scripts\pytest.exe -q

# Frontend tests & production build
cd frontend; npm.cmd test -- --run; npm.cmd run build

# Ruff lint (backend & connector)
.\backend\.venv\Scripts\ruff.exe check backend/app/modules/audit backend/app/modules/notifications backend/app/modules/admin backend/app/modules/executions backend/app/modules/approvals --select E,F,I,W --line-length 100
```

---

## Architecture Documentation

1. [01 - Architecture Overview](docs/01-architecture-overview.md)
2. [02 - Database Schema](docs/02-database-schema.md)
3. [03 - API Module Boundaries](docs/03-api-module-boundaries.md)
4. [04 - Security Architecture](docs/04-security-architecture.md)
5. [05 - Connector Architecture](docs/05-connector-architecture.md)
6. [06 - Implementation Roadmap](docs/06-implementation-roadmap.md)
7. [09 - Phase 9 Security Verification](docs/09-phase-9-security-verification.md)
8. [10 - Secure Execution Engine](docs/10-secure-execution-engine.md)
9. [12 - Final Application Verification](docs/12-final-application-verification.md)

---

## Current Limitations

- Local execution runs exclusively through `MockExecutionAdapter`; real Kubernetes/Docker mutations are intentionally disabled.
- External integrations (Prometheus, Loki, Redis, LLM providers, live Kubernetes clusters) are optional and report honest unavailable states when not configured.
- Local SQLite development does not execute PostgreSQL `SELECT ... FOR UPDATE` or PL/pgSQL immutability triggers (those activate when running on PostgreSQL).
