# 05 - Project Connector Communication Architecture

## 1. Purpose & Design Rationale

Target workloads—such as a local Docker Compose stack or a separate Kubernetes project like **Velora Nexus** (`velora-nexus` namespace)—frequently run in isolated networks, separate Kubernetes namespaces, or behind NAT/firewalls. Exposing the Docker socket or Kubernetes API server directly to NEXUS AI would violate least privilege and expand the attack surface.

Therefore, NEXUS AI uses an **outbound-initiated Connector Agent** (`connector/`) deployed alongside the target project:
- The Connector opens an outbound TLS connection (`wss://` + `https://`) to the NEXUS AI control plane.
- NEXUS AI never initiates inbound TCP connections to the target cluster or Docker host.
- All telemetry reads and approved DevOps operations traverse this authenticated, typed, policy-guarded channel.

---

## 2. Deployment & Isolation Model (Velora Nexus Example)

```mermaid
flowchart LR
    subgraph NexusNS["Namespace: nexus-ai (Control Plane)"]
        API["NEXUS AI Backend API"]
        WK["Celery Workers"]
        RD[("Redis Command / PubSub Bus")]
        API --- RD
        WK --- RD
    end

    subgraph VeloraNS["Namespace: velora-nexus (Connected Project)"]
        CONN["nexus-connector Pod (SA: nexus-connector-sa)"]
        ROLE["Namespace Role (velora-nexus only)"]
        APP["Velora Nexus Workloads"]
        PROM["Prometheus (in-cluster)"]
        LOKI["Loki / Fluent Bit"]
        CONN -.->|"Bound by RoleBinding"| ROLE
        CONN -->|"K8s API (velora-nexus only)"| APP
        CONN -->|"HTTP PromQL (read-only)"| PROM
        CONN -->|"HTTP LogQL (read-only)"| LOKI
    end

    CONN -->|"Outbound WSS + Bearer Token"| API
```

**Isolation Guarantees**:
- `nexus-ai` namespace holds zero kubeconfigs or Docker credentials for `velora-nexus`.
- `nexus-connector-sa` has **no** ClusterRole permissions across unrelated namespaces.
- Even if a project operator registers a connector in NEXUS AI with misconfigured parameters, `CONNECTOR_ALLOWED_NAMESPACES=velora-nexus` inside the connector pod blocks any cross-namespace request locally.

---

## 3. Connector Enrollment, Authentication & Revocation

### 3.1 Enrollment Flow
1. Workspace Admin registers a new Connector in NEXUS AI for project `velora-nexus` (`allowed_namespaces=["velora-nexus"]`).
2. NEXUS AI generates a **one-time bootstrap token** (`nx_boot_<random>`, 15-minute TTL, stored hashed in `connector_tokens`) and returns the connector deployment snippet.
3. Operator starts the Connector with `CONNECTOR_BOOTSTRAP_TOKEN`.
4. Connector calls `POST /api/v1/connectors/enroll` with `{bootstrap_token, agent_version, capabilities}`.
5. Backend verifies the bootstrap token, marks it consumed, issues a long-lived **Connector Access Token** (`nx_conn_<random>`), stores its SHA-256 hash, sets connector status to `online`, and logs an audit event.

### 3.2 Credential Rotation & Instant Revocation
- **Rotation**: Admin triggers `/connectors/{id}/rotate` -> issues a replacement token or new bootstrap token while optionally allowing a short grace window, or immediate cutover.
- **Revocation**: Admin triggers `/connectors/{id}/revoke` -> sets `revoked_at` on `connector_tokens`, sets `connectors.status = 'revoked'`, writes `connector_id` to Redis revocation set, and closes any active WebSocket session immediately.

---

## 4. Transport & Wire Protocol

### 4.1 Primary Channel: Outbound WebSocket (`WSS`)
- Endpoint: `wss://<nexus-host>/api/v1/connectors/ws`
- Headers: `Authorization: Bearer <CONNECTOR_TOKEN>`, `X-Connector-Id: <uuid>`, `X-Agent-Version: <semver>`
- **Frame Types** (JSON envelopes validated with Pydantic schemas):
  1. `heartbeat` (Connector -> Control Plane, every 15s): `{type, connector_id, timestamp, health, active_adapters}`
  2. `inventory.snapshot` / `inventory.diff` (Connector -> Control Plane): K8s deployments, pods, services, or Docker containers/stacks.
  3. `telemetry.query_request` (Control Plane -> Connector): Scoped read-only request for logs (`LogQL`/pod logs), PromQL metrics, or pod events with strict `request_id` and timeout.
  4. `telemetry.query_response` (Connector -> Control Plane): Bounded, size-capped response payload (`max 512 KB`).
  5. `command.dispatch` (Control Plane -> Connector): Signed `ConnectorCommand` for an approved infrastructure operation.
  6. `command.ack` & `command.result` (Connector -> Control Plane): Execution lifecycle updates and post-check state.

### 4.2 HTTPS Fallback & Large Payloads
- If WebSocket disconnects or proxies drop long-lived sockets, the connector falls back to short-interval HTTPS polling:
  - `POST /api/v1/connectors/heartbeat`
  - `GET /api/v1/connectors/commands/pending`
  - `POST /api/v1/connectors/commands/{command_id}/result`
  - `POST /api/v1/connectors/inventory`

---

## 5. Typed Command Envelope & Local Policy Guard

NEXUS AI **never** transmits shell strings, Python code, or raw CLI arguments. Every mutating command uses a strict envelope:

```json
{
  "command_id": "0194b7d2-8e1a-7c33-9b10-123456789abc",
  "approval_request_id": "0194b7d2-1111-7c33-9b10-abcdef123456",
  "project_id": "0194b7d0-0000-7000-8000-000000000001",
  "action_type": "k8s.rollout_restart",
  "target": {
    "runtime": "kubernetes",
    "namespace": "velora-nexus",
    "kind": "Deployment",
    "name": "velora-api"
  },
  "parameters": {
    "reason": "Mitigate connection pool exhaustion after approval #104"
  },
  "issued_at": "2026-12-11T07:15:00Z",
  "expires_at": "2026-12-11T07:17:00Z",
  "signature": "hmac-sha256:..."
}
```

### Allowlisted Connector Action Types (Initial Set)
| `action_type` | Runtime | Adapter Behavior | Local Guardrail Checks |
| --- | --- | --- | --- |
| `k8s.rollout_restart` | Kubernetes | Patches `spec.template.metadata.annotations["kubectl.kubernetes.io/restartedAt"]` via K8s Python Client | `namespace` in `CONNECTOR_ALLOWED_NAMESPACES`; valid RFC1123 name |
| `k8s.scale_deployment` | Kubernetes | Patches deployment `spec.replicas` | `0 <= replicas <= CONNECTOR_MAX_REPLICAS` (configurable, e.g. 20); allowed namespace |
| `k8s.rollback_deployment` | Kubernetes | Restores deployment pod template from target ReplicaSet revision | Valid integer revision > 0; allowed namespace |
| `docker.restart_container` | Docker | Calls `container.restart(timeout=15)` via Docker SDK | Container belongs to configured project label filter (`nexus.project` or compose project) |

### Local Connector Verification Steps Before Execution
1. Verify HMAC-SHA256 `signature` matches `NEXUS_COMMAND_SIGNING_SECRET` (or asymmetric signature if Ed25519 is enabled).
2. Verify `expires_at > utcnow()` and `command_id` has not already been executed (in-memory LRU + local state cache for idempotency/replay prevention).
3. Verify `action_type` exists in local hardcoded handler registry.
4. Verify `target.namespace` (K8s) or `project` label (Docker) matches the connector's local environment restriction.
5. Run pre-check -> execute -> run post-check -> return structured `command.result`.

---

## 6. Adapter Contracts

1. **Kubernetes Adapter (`kubernetes_adapter.py`)**: Uses `kubernetes.client` (in-cluster config or explicit dev kubeconfig) with strict timeouts (`_request_timeout=10`) and namespace-scoped APIs (`AppsV1Api.list_namespaced_deployment`, `CoreV1Api.list_namespaced_pod`, `read_namespaced_pod_log` capped at 500 lines / 256 KB).
2. **Docker Adapter (`docker_adapter.py`)**: Uses `docker.from_env()` filtered strictly by configured Docker labels/compose project names so unrelated host containers cannot be inspected or restarted unless explicitly permitted.
3. **Prometheus Adapter (`prometheus_adapter.py`)**: Executes HTTP `GET /api/v1/query` and `/api/v1/query_range` using parameterized, backend-validated PromQL queries with enforced step/range limits.
4. **Loki / Fluent Bit Adapter (`loki_adapter.py`)**: Executes bounded LogQL queries against Loki (`/loki/api/v1/query_range`) or tails structured Fluent Bit streams, applying secret redaction and line limits before returning telemetry to NEXUS AI.
