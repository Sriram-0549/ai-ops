# 02 - Database Schema & Entity Relationships

## 1. Design Principles

1. **PostgreSQL as System of Record**: All identity, RBAC, workspaces, projects, connector registrations, incident records, AI investigations, approvals, execution jobs, and audit logs are stored in PostgreSQL using UUID primary keys (`uuid_generate_v4()` or Python `uuid7`/`uuid4` server defaults) and UTC `timestamptz` columns.
2. **Strict Tenant Isolation**: Every workspace-owned and project-owned table includes `workspace_id` (and `project_id` where applicable) as a non-nullable foreign key indexed for fast scoped queries.
3. **Ephemeral vs. Persistent Data Separation**:
   - Raw high-volume time-series metrics remain in **Prometheus**.
   - High-volume raw container/pod logs remain in **Loki / Fluent Bit** (PostgreSQL stores only `log_sources`, saved query metadata, and bounded redacted excerpts attached to incidents/investigations).
   - **Redis** holds ephemeral rate-limit counters, short-lived WebSocket connection registries, task queues, and short-TTL telemetry caches.
4. **Immutability for Governance Records**: `audit_logs`, `approval_decisions`, and snapshot payloads on `approval_requests` are append-only (never updated in place).
5. **Migrations**: Managed exclusively via **Alembic** inside `backend/alembic/`.

---

## 2. Entity-Relationship Diagram

```mermaid
erDiagram
    users ||--o{ user_sessions : has
    users ||--o{ workspace_members : joins
    workspaces ||--o{ workspace_members : contains
    roles ||--o{ workspace_members : assigns
    roles ||--o{ role_permissions : grants
    permissions ||--o{ role_permissions : mapped_to

    workspaces ||--o{ projects : owns
    projects ||--o{ project_members : scopes
    users ||--o{ project_members : assigned
    roles ||--o{ project_members : uses

    projects ||--o{ connectors : connects_via
    connectors ||--o{ connector_tokens : authenticates_with
    projects ||--o{ infrastructure_resources : caches
    projects ||--o{ alert_rules : monitors
    alert_rules ||--o{ alert_events : triggers
    projects ||--o{ log_sources : configures

    projects ||--o{ incidents : tracks
    incidents ||--o{ incident_events : logs_timeline
    incidents ||--o{ ai_investigations : analyzed_by
    ai_investigations ||--o{ ai_tool_calls : invokes
    ai_investigations ||--o{ ai_action_proposals : proposes

    ai_action_proposals ||--o| approval_requests : requires
    approval_requests ||--o{ approval_decisions : receives
    approval_requests ||--o| execution_jobs : authorizes
    projects ||--o{ execution_jobs : runs_against
    connectors ||--o{ execution_jobs : executed_by
    execution_jobs ||--o{ deployments : records

    workspaces ||--o{ secret_entries : stores
    workspaces ||--o{ workspace_security_policies : enforces
    workspaces ||--o{ audit_logs : records
```

---

## 3. Detailed Entity Definitions

### 3.1 Identity, Sessions & RBAC (Modules 1 & 2)

| Table | Key Columns | Purpose & Notes |
| --- | --- | --- |
| `users` | `id` (PK), `email` (unique, citext/lower), `full_name`, `password_hash` (Argon2id), `is_active`, `is_superadmin`, `mfa_enabled`, `last_login_at`, `created_at`, `updated_at` | Core user identity. Password hash never serialized in API responses. |
| `user_sessions` | `id` (PK), `user_id` (FK -> `users`), `refresh_token_hash` (unique), `token_family_id`, `user_agent`, `ip_address`, `expires_at`, `revoked_at`, `created_at` | Rotating refresh token tracking with reuse detection (`token_family_id` revocation). |
| `roles` | `id` (PK), `workspace_id` (nullable FK -> `workspaces`), `name`, `slug`, `is_system`, `description` | System roles (`owner`, `admin`, `operator`, `developer`, `viewer`) + optional workspace-defined custom roles. |
| `permissions` | `id` (PK), `code` (unique, e.g. `deployments.execute`), `module`, `description` | Canonical permission catalog seeded by migrations. |
| `role_permissions` | `role_id` (FK), `permission_id` (FK), composite PK | Maps roles to granular permissions. |

### 3.2 Workspaces & Projects (Modules 3 & 4)

| Table | Key Columns | Purpose & Notes |
| --- | --- | --- |
| `workspaces` | `id` (PK), `name`, `slug` (unique), `owner_id` (FK -> `users`), `status`, `created_at`, `updated_at` | Top-level tenant isolation boundary. |
| `workspace_members` | `id` (PK), `workspace_id` (FK), `user_id` (FK), `role_id` (FK), `status`, `joined_at` | Unique `(workspace_id, user_id)`. |
| `projects` | `id` (PK), `workspace_id` (FK), `name`, `slug`, `environment` (`dev`/`staging`/`prod`), `runtime_type` (`kubernetes`/`docker`/`hybrid`), `primary_namespace`, `description`, `is_active`, `created_at`, `updated_at` | Unique `(workspace_id, slug)`. Represents an external system such as `Velora Nexus`. |
| `project_members` | `id` (PK), `workspace_id` (FK), `project_id` (FK), `user_id` (FK), `role_id` (FK) | Optional project-level role narrowing or elevation within a workspace. |

### 3.3 Connectors & Infrastructure Inventory (Modules 4 & 5)

| Table | Key Columns | Purpose & Notes |
| --- | --- | --- |
| `connectors` | `id` (PK), `workspace_id` (FK), `project_id` (FK), `name`, `connector_type` (`kubernetes`/`docker`/`hybrid`), `allowed_namespaces` (JSONB array), `capabilities` (JSONB), `status` (`pending`/`online`/`degraded`/`offline`/`revoked`), `agent_version`, `last_heartbeat_at`, `last_ip`, `created_by` (FK -> `users`), `created_at`, `updated_at` | Registered project connector metadata and strict scope constraints. |
| `connector_tokens` | `id` (PK), `workspace_id` (FK), `connector_id` (FK), `token_type` (`bootstrap`/`access`), `token_prefix`, `token_hash` (unique), `public_key_pem` (nullable), `expires_at` (nullable), `revoked_at`, `revoked_by` (FK), `created_at` | One-time enrollment tokens and active hashed credentials supporting instant revocation & rotation. |
| `infrastructure_resources` | `id` (PK), `workspace_id` (FK), `project_id` (FK), `connector_id` (FK), `runtime` (`kubernetes`/`docker`), `resource_kind` (`namespace`/`deployment`/`pod`/`service`/`container`/`stack`), `external_uid`, `namespace`, `name`, `status`, `labels` (JSONB), `spec_summary` (JSONB), `synced_at` | Current-state inventory snapshot synchronized by connectors for fast UI browsing without hitting target clusters on every page load. |

### 3.4 Monitoring & Logs (Modules 6 & 7)

| Table | Key Columns | Purpose & Notes |
| --- | --- | --- |
| `alert_rules` | `id` (PK), `workspace_id` (FK), `project_id` (FK), `name`, `source_type` (`prometheus`/`loki`/`healthcheck`), `query_expr`, `condition_operator`, `threshold_value`, `duration_seconds`, `severity` (`info`/`warning`/`high`/`critical`), `is_enabled`, `created_at` | Monitoring rule definitions evaluated by Celery workers via connector queries. |
| `alert_events` | `id` (PK), `workspace_id` (FK), `project_id` (FK), `rule_id` (FK), `status` (`firing`/`resolved`), `metric_value`, `labels` (JSONB), `incident_id` (nullable FK -> `incidents`), `fired_at`, `resolved_at` | Alert firing history linked to incidents. |
| `log_sources` | `id` (PK), `workspace_id` (FK), `project_id` (FK), `connector_id` (FK), `provider` (`loki`/`docker`/`kubernetes`), `endpoint_ref`, `default_selector`, `retention_hint_days`, `is_enabled` | Configuration for querying project logs through the connector. |
| `saved_log_queries` | `id` (PK), `workspace_id` (FK), `project_id` (FK), `user_id` (FK), `name`, `query_string`, `filters` (JSONB), `created_at` | User-saved LogQL/filter presets. |

### 3.5 Incidents & AI Troubleshooting (Modules 8 & 9)

| Table | Key Columns | Purpose & Notes |
| --- | --- | --- |
| `incidents` | `id` (PK), `workspace_id` (FK), `project_id` (FK), `title`, `description`, `severity`, `status` (`open`/`investigating`/`mitigating`/`resolved`/`closed`), `source` (`alert`/`manual`/`connector`), `affected_resource` (JSONB), `assigned_to` (nullable FK -> `users`), `opened_by` (nullable FK), `opened_at`, `resolved_at` | Core incident tracking entity. |
| `incident_events` | `id` (PK), `workspace_id` (FK), `incident_id` (FK), `event_type`, `actor_type` (`user`/`ai`/`system`/`connector`), `actor_id`, `summary`, `payload` (JSONB), `created_at` | Append-only timeline of everything that happened during an incident. |
| `ai_investigations` | `id` (PK), `workspace_id` (FK), `project_id` (FK), `incident_id` (nullable FK), `triggered_by` (FK -> `users`), `langgraph_thread_id`, `llm_provider`, `llm_model`, `status` (`queued`/`running`/`completed`/`failed`/`cancelled`), `prompt_summary`, `diagnosis` (JSONB: root_cause, confidence, evidence, affected_components), `error_message`, `started_at`, `completed_at` | Tracks each LangGraph troubleshooting workflow run and its structured diagnosis. |
| `ai_tool_calls` | `id` (PK), `workspace_id` (FK), `investigation_id` (FK), `tool_name`, `sanitized_args` (JSONB), `status` (`allowed`/`denied`/`success`/`error`), `redacted_output_summary`, `duration_ms`, `created_at` | Full observability into every tool call attempted by the AI agent. |
| `ai_action_proposals` | `id` (PK), `workspace_id` (FK), `project_id` (FK), `investigation_id` (FK), `incident_id` (nullable FK), `action_type` (enum/allowlisted string), `target_resource` (JSONB), `parameters` (JSONB), `rationale`, `risk_level` (`low`/`medium`/`high`/`critical`), `rollback_hint` (JSONB), `status` (`proposed`/`pending_approval`/`approved`/`rejected`/`expired`/`executed`), `created_at` | Structured remediation proposals generated by AI (or manually drafted), never self-executing. |

### 3.6 Approvals, Executions & Deployments (Modules 10, 11 & 12)

| Table | Key Columns | Purpose & Notes |
| --- | --- | --- |
| `approval_requests` | `id` (PK), `workspace_id` (FK), `project_id` (FK), `proposal_id` (nullable FK -> `ai_action_proposals`), `requested_by` (FK -> `users`), `action_type`, `target_resource` (JSONB), `parameters_snapshot` (JSONB), `snapshot_sha256`, `required_approvals` (int, default 1), `status` (`pending`/`approved`/`rejected`/`expired`/`cancelled`), `expires_at`, `created_at` | Immutable snapshot of the exact operation parameters presented to human approvers. |
| `approval_decisions` | `id` (PK), `workspace_id` (FK), `approval_request_id` (FK), `decided_by` (FK -> `users`), `decision` (`approved`/`rejected`), `comment`, `decided_at` | Append-only decision record; prevents self-approval when policy requires separation of duties. |
| `execution_jobs` | `id` (PK), `workspace_id` (FK), `project_id` (FK), `connector_id` (FK), `approval_request_id` (FK, unique), `initiated_by` (FK -> `users`), `action_type`, `command_payload` (JSONB), `status` (`queued`/`dispatched`/`running`/`succeeded`/`failed`/`timed_out`), `pre_check_result` (JSONB), `execution_result` (JSONB), `post_check_result` (JSONB), `started_at`, `finished_at` | Deterministic execution lifecycle linked 1:1 to an approved `approval_request`. |
| `deployments` | `id` (PK), `workspace_id` (FK), `project_id` (FK), `execution_job_id` (nullable FK), `resource_name`, `namespace`, `revision`, `image_tag`, `action` (`deploy`/`restart`/`scale`/`rollback`), `previous_state` (JSONB), `new_state` (JSONB), `status`, `created_at` | Deployment and rollback history used to drive one-click rollback proposals. |

### 3.7 Audit & Security Governance (Modules 13 & 14)

| Table | Key Columns | Purpose & Notes |
| --- | --- | --- |
| `audit_logs` | `id` (PK), `workspace_id` (nullable FK), `project_id` (nullable FK), `actor_type` (`user`/`connector`/`system`), `actor_id`, `action` (e.g. `approval.approved`), `resource_type`, `resource_id`, `correlation_id`, `ip_address`, `user_agent`, `metadata` (JSONB), `outcome` (`success`/`denied`/`failure`), `created_at` | Append-only audit table. Application DB role should only have `INSERT`/`SELECT` privileges on `audit_logs` (no `UPDATE`/`DELETE`). |
| `secret_entries` | `id` (PK), `workspace_id` (FK), `project_id` (nullable FK), `name`, `secret_type` (`llm_api_key`/`webhook`/`registry`), `encrypted_value` (bytea/text), `key_version`, `created_by` (FK), `updated_at` | Envelope-encrypted secrets (encrypted with `NEXUS_MASTER_ENCRYPTION_KEY`). |
| `workspace_security_policies` | `id` (PK), `workspace_id` (FK, unique), `require_two_person_approval_prod` (bool), `prevent_self_approval` (bool), `approval_ttl_minutes` (int), `allowed_llm_providers` (JSONB), `ai_auto_investigate_on_alert` (bool), `connector_ip_allowlist` (JSONB), `updated_at` | Configurable security guardrails per workspace. |

---

## 4. Indexing & Data Integrity Rules

1. **Composite Tenant Indexes**: Every tenant-scoped table indexes `(workspace_id, created_at DESC)` and `(workspace_id, project_id, status)` where relevant.
2. **Hash Lookups**: `user_sessions.refresh_token_hash` and `connector_tokens.token_hash` have unique B-tree indexes for O(log n) auth verification without exposing plaintext secrets.
3. **Referential Safety**: Foreign keys on governance tables (`audit_logs`, `approval_decisions`, `execution_jobs`) use `ON DELETE RESTRICT` to avoid silently destroying audit trails; workspaces/projects use soft deactivation (`is_active = false` / `status = 'archived'`) rather than destructive cascading deletes.
