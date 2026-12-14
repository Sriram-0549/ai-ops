# 01 - Architecture Overview

## 1. Product Specification Analysis

NEXUS AI is a multi-tenant, security-first DevOps control plane designed to bridge infrastructure observability (Kubernetes, Docker, Prometheus, Fluent Bit/Loki) with structured, tool-constrained AI troubleshooting (LangGraph) and human-gated operational execution.

### Key Architectural Drivers

1. **Zero Uncontrolled AI Execution**: The AI agent is strictly an investigator and recommender. It inspects telemetry through allowlisted read-only tools and outputs structured diagnosis + action proposals. Every state-changing operation (rollout restart, scaling, rollback, container restart) requires explicit human approval and deterministic execution outside the LLM.
2. **Modular Monolith over Microservices**: All 14 functional domains live inside one cohesive FastAPI backend codebase with strict module boundaries (`backend/app/modules/<domain>`), sharing one transactional PostgreSQL database and Redis instance. This avoids distributed-transaction complexity while keeping domain coupling clean.
3. **Clear Operational Separation**:
   - **Frontend (`frontend/`)**: Pure UI presentation and state management (React + Vite + Tailwind).
   - **Backend (`backend/`)**: Synchronous HTTP/WebSocket control plane, authentication/RBAC, policy enforcement, approval state machine, and audit trail.
   - **Worker (`worker/`)**: Separately deployable Celery workers for asynchronous metric/inventory synchronization, alert evaluation, LangGraph troubleshooting runs, and operation dispatch/verification.
   - **Connector (`connector/`)**: Separately deployable lightweight agent running inside or adjacent to target environments (local Docker host, external cluster, or isolated Kubernetes namespace such as `velora-nexus`).
4. **Namespace & Network Isolation**: NEXUS AI deploys into its own Kubernetes namespace (`nexus-ai`), never sharing service accounts, secrets, or runtime privileges with monitored workloads like `velora-nexus`. Connectors initiate outbound connections to NEXUS AI so target projects never need to expose Docker sockets or Kubernetes API endpoints publicly.

---

## 2. High-Level System Topology

```mermaid
flowchart LR
    User["Platform User / Operator"] -->|"HTTPS / WSS"| FE["Frontend SPA (React + Vite)"]
    FE -->|"REST / WSS + JWT"| API["Backend API (FastAPI Modular Monolith)"]

    subgraph ControlPlane["NEXUS AI Control Plane (Namespace: nexus-ai)"]
        API --> PG[("PostgreSQL (Primary State + Audit)")]
        API --> RD[("Redis (Cache + Rate Limit + Broker)")]
        RD --> WK["Celery Workers + Beat"]
        WK --> PG
        WK --> LG["LangGraph AI Engine"]
        LG -->|"Provider Adapter"| LLM["External or Local LLM"]
    end

    subgraph TargetProject["Connected Project (e.g., Namespace: velora-nexus or Docker Host)"]
        CONN["Project Connector Agent"] -->|"K8s Client (Least-Privilege SA)"| K8S["Kubernetes API (Scoped Namespace)"]
        CONN -->|"Docker SDK"| DKR["Docker Engine"]
        CONN -->|"PromQL"| PROM["Prometheus"]
        CONN -->|"LogQL"| LOKI["Fluent Bit / Loki"]
    end

    CONN -->|"Outbound WSS / HTTPS + Auth Token"| API
```

---

## 3. Repository Structure

```text
nexus-ai/
├── .env.example
├── .gitignore
├── README.md
├── docs/
│   ├── 01-architecture-overview.md
│   ├── 02-database-schema.md
│   ├── 03-api-module-boundaries.md
│   ├── 04-security-architecture.md
│   ├── 05-connector-architecture.md
│   └── 06-implementation-roadmap.md
│
├── backend/
│   ├── pyproject.toml
│   ├── alembic.ini
│   ├── alembic/
│   │   ├── env.py
│   │   └── versions/
│   ├── app/
│   │   ├── main.py                  # FastAPI app factory, lifespan, middleware
│   │   ├── core/                    # Config, security, crypto, rate limit, exceptions, logging
│   │   ├── db/                      # Async engine, session, base models, tenant mixins
│   │   ├── integrations/            # Provider-independent LLM client, Prometheus/Loki/K8s/Docker helpers
│   │   └── modules/                 # 14 bounded domain modules (router, schemas, models, service, repository)
│   │       ├── auth/
│   │       ├── users/
│   │       ├── rbac/
│   │       ├── workspaces/
│   │       ├── projects/
│   │       ├── connectors/
│   │       ├── infrastructure/
│   │       ├── monitoring/
│   │       ├── logs/
│   │       ├── ai_agent/
│   │       ├── incidents/
│   │       ├── approvals/
│   │       ├── executions/
│   │       ├── deployments/
│   │       ├── operations/
│   │       ├── audit/
│   │       └── security/
│   └── tests/
│       ├── unit/
│       ├── integration/
│       └── security/
│
├── worker/
│   ├── pyproject.toml
│   ├── celery_app.py                # Celery instance, queues, beat schedule
│   ├── tasks/
│   │   ├── inventory_sync.py        # Periodic K8s/Docker resource snapshot reconciliation
│   │   ├── monitoring_tasks.py      # Alert rule evaluation & health polling
│   │   ├── ai_tasks.py              # LangGraph investigation execution
│   │   ├── execution_tasks.py       # Dispatch approved commands to connectors & verify post-state
│   │   └── maintenance_tasks.py     # Token cleanup, stale connector checks, audit archival
│   └── tests/
│
├── connector/
│   ├── pyproject.toml
│   ├── main.py                      # Agent entrypoint, lifecycle, signal handling
│   ├── config.py                    # Strict scoped config (allowed namespaces, mode, URLs)
│   ├── transport/
│   │   ├── ws_client.py             # Outbound WSS control channel with reconnect & backoff
│   │   └── http_client.py           # Enrollment, heartbeats, telemetry upload, command fallback
│   ├── adapters/
│   │   ├── kubernetes_adapter.py    # Scoped K8s Client operations
│   │   ├── docker_adapter.py        # Scoped Docker SDK operations
│   │   ├── prometheus_adapter.py    # Read-only PromQL query proxy
│   │   └── loki_adapter.py          # Read-only LogQL query / Fluent Bit tail proxy
│   ├── security/
│   │   ├── policy_guard.py          # Local allowlist + namespace/target verification
│   │   └── signer.py                # Command signature & expiry verification
│   └── tests/
│
├── frontend/
│   ├── package.json
│   ├── vite.config.ts
│   ├── tailwind.config.ts
│   ├── index.html
│   └── src/
│       ├── app/                     # Router, auth provider, workspace context, query client
│       ├── components/              # Shared design system primitives (tables, badges, modals, layouts)
│       ├── features/                # Feature slices aligned to backend modules
│       │   ├── auth/
│       │   ├── dashboard/
│       │   ├── projects/
│       │   ├── infrastructure/
│       │   ├── monitoring/
│       │   ├── logs/
│       │   ├── incidents/
│       │   ├── ai-troubleshooting/
│       │   ├── approvals/
│       │   ├── deployments/
│       │   ├── audit/
│       │   └── security/
│       ├── lib/                     # Typed API client, WebSocket hooks, error normalization
│       └── tests/
│
└── infra/
    ├── docker/
    │   ├── Dockerfile.backend
    │   ├── Dockerfile.worker
    │   ├── Dockerfile.connector
    │   └── Dockerfile.frontend
    ├── compose/
    │   ├── docker-compose.dev.yml   # Postgres, Redis, Backend, Worker, Frontend, local Connector
    │   └── docker-compose.obs.yml   # Optional local Prometheus, Loki, Fluent Bit stack for testing
    └── k8s/
        ├── nexus-ai/                # Namespace, Deployment, Service, ConfigMap, Secrets template, NetworkPolicy
        └── sample-connector/        # Example least-privilege Connector deployment for velora-nexus namespace
```

---

## 4. Core End-to-End Workflows

### 4.1 Incident -> AI Investigation -> Human Approval -> Execution

```mermaid
sequenceDiagram
    participant C as Connector (velora-nexus)
    participant API as Backend API
    participant WK as Celery Worker
    participant AI as LangGraph Agent
    participant OP as Human Operator
    participant AUD as Audit Log

    C->>API: Telemetry / Alert Signal (Pod CrashLoopBackOff)
    API->>AUD: Record Alert & Incident Created
    OP->>API: Trigger AI Investigation (or Auto-Triage Policy)
    API->>WK: Enqueue ai_investigation task
    WK->>AI: Start LangGraph Investigation (incident_id)
    AI->>API: Read-only Tool Call (get_pod_logs, query_metrics)
    API->>C: Scoped Read Request
    C-->>API: Sanitized Logs & Metrics
    API-->>AI: Untrusted Data Wrapped in Delimiters
    AI->>WK: Emit Diagnosis + Structured ActionProposal (e.g. rollout_restart)
    WK->>API: Save Proposal + Create Pending ApprovalRequest
    API->>OP: Notify Pending Approval
    OP->>API: Approve ActionProposal (RBAC + Approval Check)
    API->>AUD: Record Approval Decision
    API->>WK: Enqueue execute_approved_operation
    WK->>C: Signed ConnectorCommand (action_type, validated params, TTL)
    C->>C: Verify Signature + Local Namespace Policy
    C-->>API: Execution Result + Post-Health Status
    API->>AUD: Record Execution Outcome & Update Incident
```

---

## 5. Deployment Environments

### 5.1 Local Development Environment
- Managed via `infra/compose/docker-compose.dev.yml` (plus optional `docker-compose.obs.yml` for Prometheus/Loki/Fluent Bit).
- PostgreSQL 16 and Redis 7 run in containers.
- FastAPI backend runs on `:8000`, Vite frontend on `:5173`, Celery worker connects to Redis, and a local Connector container/process connects to the local Docker daemon (or local kind/k3d/minikube cluster) via `ws://localhost:8000/api/v1/connectors/ws`.

### 5.2 Target Kubernetes Production Topology
- **Control Plane Namespace (`nexus-ai`)**: Runs `frontend`, `backend`, `worker`, `celery-beat`, managed/HA `postgres` and `redis`, behind an Ingress controller terminating TLS.
- **Target Project Namespace (e.g., `velora-nexus`)**: Runs the target application workloads alongside a single lightweight `nexus-connector` Pod bound to a namespace-scoped `ServiceAccount` + `Role` (`velora-nexus` only).
- **Network Isolation**: Kubernetes `NetworkPolicy` ensures `nexus-ai` does not directly reach target pods; all cross-namespace communication flows over authenticated, TLS-encrypted connector connections.
