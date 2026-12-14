export interface ApiErrorDetail {
  loc?: (string | number)[];
  msg?: string;
  type?: string;
}

export class ApiError extends Error {
  readonly code: string;
  readonly status: number;
  readonly correlationId?: string;
  readonly details?: ApiErrorDetail[];

  constructor(
    message: string,
    code: string,
    status: number,
    correlationId?: string,
    details?: ApiErrorDetail[]
  ) {
    super(message);
    this.name = "ApiError";
    this.code = code;
    this.status = status;
    this.correlationId = correlationId;
    this.details = details;
  }
}

export interface UserProfile {
  id: string;
  email: string;
  full_name: string;
  is_active: boolean;
  is_superadmin: boolean;
  last_login_at: string | null;
  created_at: string;
}

export interface TokenPairResponse {
  access_token: string;
  refresh_token: string;
  token_type: string;
  expires_in: number;
  user: UserProfile;
}

export interface HealthReadyResponse {
  status: string;
  database: { connected: boolean; driver: string };
  redis: { configured: boolean };
  environment: string;
}

export interface SystemModuleStatus {
  id: string;
  name: string;
  phase: number;
  status: "active" | "planned";
}

export interface SystemModulesResponse {
  platform: string;
  environment: string;
  modules: SystemModuleStatus[];
}

const API_BASE = (import.meta.env.VITE_API_BASE_URL as string | undefined) || "/api/v1";

let accessTokenMemory: string | null = null;
const REFRESH_STORAGE_KEY = "nexus_refresh_token";

export function setAuthTokens(accessToken: string | null, refreshToken: string | null): void {
  accessTokenMemory = accessToken;
  if (refreshToken) {
    sessionStorage.setItem(REFRESH_STORAGE_KEY, refreshToken);
  } else {
    sessionStorage.removeItem(REFRESH_STORAGE_KEY);
  }
}

export function getStoredRefreshToken(): string | null {
  return sessionStorage.getItem(REFRESH_STORAGE_KEY);
}

export function getAccessToken(): string | null {
  return accessTokenMemory;
}

async function parseError(response: Response): Promise<ApiError> {
  try {
    const data = await response.json();
    if (data?.error) {
      return new ApiError(
        data.error.message || "Request failed",
        data.error.code || "HTTP_ERROR",
        response.status,
        data.error.correlation_id,
        data.error.details
      );
    }
  } catch {
    // Ignore JSON parse error
  }
  return new ApiError(response.statusText || "Request failed", "HTTP_ERROR", response.status);
}

let refreshInFlight: Promise<TokenPairResponse | null> | null = null;

export async function refreshSessionToken(): Promise<TokenPairResponse | null> {
  const refreshToken = getStoredRefreshToken();
  if (!refreshToken) return null;

  if (!refreshInFlight) {
    refreshInFlight = (async () => {
      try {
        const res = await fetch(`${API_BASE}/auth/refresh`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ refresh_token: refreshToken }),
        });
        if (!res.ok) {
          setAuthTokens(null, null);
          return null;
        }
        const data = (await res.json()) as TokenPairResponse;
        setAuthTokens(data.access_token, data.refresh_token);
        return data;
      } catch {
        setAuthTokens(null, null);
        return null;
      } finally {
        refreshInFlight = null;
      }
    })();
  }
  return refreshInFlight;
}

export async function apiRequest<T>(
  path: string,
  options: RequestInit & { skipAuth?: boolean; retryOn401?: boolean } = {}
): Promise<T> {
  const { skipAuth = false, retryOn401 = true, headers, ...rest } = options;
  const reqHeaders = new Headers(headers);
  if (!reqHeaders.has("Content-Type") && rest.body) {
    reqHeaders.set("Content-Type", "application/json");
  }
  if (!skipAuth && accessTokenMemory) {
    reqHeaders.set("Authorization", `Bearer ${accessTokenMemory}`);
  }

  const url = path.startsWith("/health") ? path : `${API_BASE}${path}`;
  const response = await fetch(url, { ...rest, headers: reqHeaders });

  if (response.status === 401 && !skipAuth && retryOn401 && getStoredRefreshToken()) {
    const refreshed = await refreshSessionToken();
    if (refreshed) {
      return apiRequest<T>(path, { ...options, retryOn401: false });
    }
  }

  if (!response.ok) {
    throw await parseError(response);
  }

  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}

export const authApi = {
  register(payload: { email: string; full_name: string; password: string }) {
    return apiRequest<TokenPairResponse>("/auth/register", {
      method: "POST",
      body: JSON.stringify(payload),
      skipAuth: true,
    });
  },
  login(payload: { email: string; password: string }) {
    return apiRequest<TokenPairResponse>("/auth/login", {
      method: "POST",
      body: JSON.stringify(payload),
      skipAuth: true,
    });
  },
  logout(refreshToken: string) {
    return apiRequest<void>("/auth/logout", {
      method: "POST",
      body: JSON.stringify({ refresh_token: refreshToken }),
      skipAuth: true,
    });
  },
};

export const userApi = {
  getMe() {
    return apiRequest<UserProfile>("/users/me");
  },
  updateMe(payload: {
    full_name?: string;
    current_password?: string;
    new_password?: string;
  }) {
    return apiRequest<UserProfile>("/users/me", {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
  },
};

export const systemApi = {
  getHealthReady() {
    return apiRequest<HealthReadyResponse>("/health/ready", { skipAuth: true });
  },
  getModules() {
    return apiRequest<SystemModulesResponse>("/system/modules");
  },
};

export interface Workspace {
  id: string;
  name: string;
  slug: string;
  description: string | null;
  owner_id: string;
  status: string;
  role_slug: string | null;
  permissions: string[];
  created_at: string;
  updated_at: string;
}

export interface WorkspaceMember {
  id: string;
  workspace_id: string;
  user_id: string;
  email: string;
  full_name: string;
  role_id: string;
  role_slug: string;
  role_name: string;
  status: string;
  joined_at: string;
}

export interface WorkspaceInvitation {
  id: string;
  workspace_id: string;
  workspace_name?: string | null;
  email: string;
  role_id: string;
  role_slug: string;
  status: string;
  expires_at: string;
  created_at: string;
  invite_token?: string | null;
}

export interface DashboardSummary {
  workspace_id: string;
  workspace_name: string;
  role_slug: string;
  total_projects: number;
  active_projects: number;
  member_count: number;
  pending_invitations: number;
  connectors_online: number;
  active_incidents: number;
  pending_approvals: number;
}

export interface PermissionItem {
  id: string;
  code: string;
  module: string;
  description: string;
}

export interface RoleItem {
  id: string;
  workspace_id: string | null;
  name: string;
  slug: string;
  is_system: boolean;
  description: string;
  permissions: PermissionItem[];
}

export interface ProjectSettings {
  log_retention_days: number;
  auto_triage_enabled: boolean;
  max_replicas_limit: number;
  alert_cooldown_seconds: number;
}

export interface Project {
  id: string;
  workspace_id: string;
  name: string;
  slug: string;
  environment: "dev" | "staging" | "prod";
  runtime_type: "kubernetes" | "docker" | "hybrid";
  primary_namespace: string | null;
  description: string | null;
  settings: ProjectSettings;
  created_by: string;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export const workspaceApi = {
  list() {
    return apiRequest<Workspace[]>("/workspaces");
  },
  create(payload: { name: string; slug?: string; description?: string }) {
    return apiRequest<Workspace>("/workspaces", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },
  update(workspaceId: string, payload: { name?: string; description?: string }) {
    return apiRequest<Workspace>(`/workspaces/${workspaceId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
  },
  getSummary(workspaceId: string) {
    return apiRequest<DashboardSummary>(`/workspaces/${workspaceId}/dashboard/summary`);
  },
  listMembers(workspaceId: string) {
    return apiRequest<WorkspaceMember[]>(`/workspaces/${workspaceId}/members`);
  },
  addMember(workspaceId: string, payload: { email: string; role_slug: string }) {
    return apiRequest<WorkspaceMember>(`/workspaces/${workspaceId}/members`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },
  removeMember(workspaceId: string, memberId: string) {
    return apiRequest<void>(`/workspaces/${workspaceId}/members/${memberId}`, {
      method: "DELETE",
    });
  },
  listInvitations(workspaceId: string) {
    return apiRequest<WorkspaceInvitation[]>(`/workspaces/${workspaceId}/invitations`);
  },
  createInvitation(workspaceId: string, payload: { email: string; role_slug: string }) {
    return apiRequest<WorkspaceInvitation>(`/workspaces/${workspaceId}/invitations`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },
  listPendingInvitations() {
    return apiRequest<WorkspaceInvitation[]>("/workspaces/invitations/pending");
  },
  acceptInvitation(token: string) {
    return apiRequest<Workspace>("/workspaces/invitations/accept", {
      method: "POST",
      body: JSON.stringify({ token }),
    });
  },
};

export const rbacApi = {
  listRoles(workspaceId: string) {
    return apiRequest<RoleItem[]>(`/workspaces/${workspaceId}/roles`);
  },
  listPermissions(workspaceId: string) {
    return apiRequest<PermissionItem[]>(`/workspaces/${workspaceId}/permissions`);
  },
  createRole(
    workspaceId: string,
    payload: { name: string; slug: string; description: string; permission_codes: string[] }
  ) {
    return apiRequest<RoleItem>(`/workspaces/${workspaceId}/roles`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },
  updateMemberRole(workspaceId: string, memberId: string, roleId: string) {
    return apiRequest<{ id: string; role_id: string }>(
      `/workspaces/${workspaceId}/members/${memberId}/role`,
      {
        method: "PATCH",
        body: JSON.stringify({ role_id: roleId }),
      }
    );
  },
};

export const projectApi = {
  list(workspaceId: string, includeInactive = false) {
    return apiRequest<Project[]>(
      `/workspaces/${workspaceId}/projects?include_inactive=${includeInactive}`
    );
  },
  create(
    workspaceId: string,
    payload: {
      name: string;
      slug?: string;
      environment: "dev" | "staging" | "prod";
      runtime_type: "kubernetes" | "docker" | "hybrid";
      primary_namespace?: string;
      description?: string;
      settings?: Partial<ProjectSettings>;
    }
  ) {
    return apiRequest<Project>(`/workspaces/${workspaceId}/projects`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },
  update(
    workspaceId: string,
    projectId: string,
    payload: {
      name?: string;
      environment?: "dev" | "staging" | "prod";
      runtime_type?: "kubernetes" | "docker" | "hybrid";
      primary_namespace?: string | null;
      description?: string | null;
      is_active?: boolean;
      settings?: ProjectSettings;
    }
  ) {
    return apiRequest<Project>(`/workspaces/${workspaceId}/projects/${projectId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
  },
  remove(workspaceId: string, projectId: string) {
    return apiRequest<void>(`/workspaces/${workspaceId}/projects/${projectId}`, {
      method: "DELETE",
    });
  },
};

export type ConnectorType = "kubernetes" | "docker" | "hybrid";
export type ConnectorStatus =
  | "pending"
  | "enrolling"
  | "connected"
  | "disconnected"
  | "revoked"
  | "error";

export interface Connector {
  id: string;
  workspace_id: string;
  project_id: string;
  name: string;
  connector_type: ConnectorType;
  allowed_namespaces: string[];
  capabilities: string[];
  status: ConnectorStatus;
  is_active: boolean;
  agent_version: string | null;
  last_heartbeat_at: string | null;
  last_ip: string | null;
  last_error: string | null;
  last_error_at: string | null;
  revoked_at: string | null;
  created_by: string;
  created_at: string;
  updated_at: string;
}

export interface ConnectorRegistrationResponse {
  connector: Connector;
  bootstrap_token: string;
  token_prefix: string;
  bootstrap_expires_at: string;
}

export interface ConnectorEvent {
  id: string;
  event_type: string;
  actor_type: string;
  actor_id: string | null;
  correlation_id: string | null;
  message: string;
  metadata_json: Record<string, unknown>;
  created_at: string;
}

export interface ConnectorDetail {
  connector: Connector;
  active_token_prefix: string | null;
  active_token_expires_at: string | null;
  events: ConnectorEvent[];
}

export const connectorApi = {
  list(workspaceId: string, projectId: string) {
    return apiRequest<Connector[]>(
      `/workspaces/${workspaceId}/projects/${projectId}/connectors`
    );
  },
  register(
    workspaceId: string,
    projectId: string,
    payload: {
      name: string;
      connector_type: ConnectorType;
      allowed_namespaces: string[];
      capabilities?: string[];
    }
  ) {
    return apiRequest<ConnectorRegistrationResponse>(
      `/workspaces/${workspaceId}/projects/${projectId}/connectors`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    );
  },
  getDetail(workspaceId: string, projectId: string, connectorId: string) {
    return apiRequest<ConnectorDetail>(
      `/workspaces/${workspaceId}/projects/${projectId}/connectors/${connectorId}`
    );
  },
  rotate(workspaceId: string, projectId: string, connectorId: string) {
    return apiRequest<ConnectorRegistrationResponse>(
      `/workspaces/${workspaceId}/projects/${projectId}/connectors/${connectorId}/rotate`,
      { method: "POST" }
    );
  },
  revoke(workspaceId: string, projectId: string, connectorId: string) {
    return apiRequest<Connector>(
      `/workspaces/${workspaceId}/projects/${projectId}/connectors/${connectorId}/revoke`,
      { method: "POST" }
    );
  },
  deactivate(workspaceId: string, projectId: string, connectorId: string) {
    return apiRequest<Connector>(
      `/workspaces/${workspaceId}/projects/${projectId}/connectors/${connectorId}/deactivate`,
      { method: "POST" }
    );
  },
  remove(workspaceId: string, projectId: string, connectorId: string) {
    return apiRequest<void>(
      `/workspaces/${workspaceId}/projects/${projectId}/connectors/${connectorId}`,
      { method: "DELETE" }
    );
  },
};

export interface MonitoringOverview {
  project_id: string;
  health_status: "healthy" | "warning" | "critical" | "unavailable";
  total_resources: number;
  healthy_resources: number;
  warning_resources: number;
  critical_resources: number;
  unavailable_resources: number;
  deleted_resources: number;
  node_count: number;
  pod_count: number;
  deployment_count: number;
  service_count: number;
  firing_alerts: number;
  last_successful_collection_at: string | null;
  latest_collection_status: string | null;
  prometheus_available: boolean;
}

export interface InfrastructureResource {
  id: string;
  workspace_id: string;
  project_id: string;
  connector_id: string;
  runtime: string;
  resource_kind: string;
  namespace: string;
  name: string;
  status: string;
  is_ready: boolean | null;
  is_deleted: boolean;
  restart_count: number;
  details_json: Record<string, unknown>;
  collected_at: string;
  last_successful_update_at: string | null;
  deleted_at: string | null;
}

export interface ResourceInventoryHistory {
  id: string;
  resource_id: string;
  previous_status: string | null;
  new_status: string;
  change_type: string;
  summary: string;
  recorded_at: string;
}

export interface MonitoringMetric {
  id: string;
  source: string;
  metric_name: string;
  resource_kind: string | null;
  resource_name: string | null;
  namespace: string;
  value: number;
  unit: string;
  metric_timestamp: string;
}

export interface ResourceDetail {
  resource: InfrastructureResource;
  history: ResourceInventoryHistory[];
  recent_metrics: MonitoringMetric[];
}

export interface MonitoringCollectionRecord {
  id: string;
  connector_id: string;
  source: string;
  discovery_status: string;
  status_reason: string | null;
  resource_counts_json: Record<string, number>;
  errors_json: Array<Record<string, unknown>>;
  collected_at: string;
}

export interface MetricPoint {
  timestamp: string;
  value: number;
  unit: string;
  resource_name: string | null;
  namespace: string;
  source: string;
}

export interface PrometheusMetricsResponse {
  available: boolean;
  source: string;
  status_reason: string | null;
  cpu_series: MetricPoint[];
  memory_series: MetricPoint[];
  latest_cpu_percent: number | null;
  latest_memory_percent: number | null;
}

export type AlertConditionType =
  | "pod_not_ready"
  | "deployment_unavailable"
  | "node_not_ready"
  | "excessive_pod_restarts"
  | "high_cpu_utilization"
  | "high_memory_utilization"
  | "collection_failure";

export interface AlertRule {
  id: string;
  workspace_id: string;
  project_id: string;
  name: string;
  condition_type: AlertConditionType;
  threshold_value: number | null;
  severity: "info" | "warning" | "high" | "critical";
  namespace: string | null;
  is_enabled: boolean;
  created_by: string;
  created_at: string;
  updated_at: string;
}

export interface AlertInstance {
  id: string;
  workspace_id: string;
  project_id: string;
  rule_id: string;
  resource_id: string | null;
  fingerprint: string;
  severity: string;
  status: "firing" | "resolved";
  condition_summary: string;
  evidence_json: Record<string, unknown>;
  created_at: string;
  resolved_at: string | null;
}

export const monitoringApi = {
  getOverview(workspaceId: string, projectId: string) {
    return apiRequest<MonitoringOverview>(
      `/workspaces/${workspaceId}/projects/${projectId}/monitoring/overview`
    );
  },
  listResources(
    workspaceId: string,
    projectId: string,
    params?: { kind?: string; namespace?: string; status?: string }
  ) {
    const qs = new URLSearchParams();
    if (params?.kind) qs.set("kind", params.kind);
    if (params?.namespace) qs.set("namespace", params.namespace);
    if (params?.status) qs.set("status", params.status);
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return apiRequest<InfrastructureResource[]>(
      `/workspaces/${workspaceId}/projects/${projectId}/monitoring/resources${suffix}`
    );
  },
  getResourceDetail(workspaceId: string, projectId: string, resourceId: string) {
    return apiRequest<ResourceDetail>(
      `/workspaces/${workspaceId}/projects/${projectId}/monitoring/resources/${resourceId}`
    );
  },
  listCollections(workspaceId: string, projectId: string) {
    return apiRequest<MonitoringCollectionRecord[]>(
      `/workspaces/${workspaceId}/projects/${projectId}/monitoring/collections`
    );
  },
  getMetrics(workspaceId: string, projectId: string, lookbackMinutes = 60) {
    return apiRequest<PrometheusMetricsResponse>(
      `/workspaces/${workspaceId}/projects/${projectId}/monitoring/metrics?lookback_minutes=${lookbackMinutes}`
    );
  },
  listAlertRules(workspaceId: string, projectId: string) {
    return apiRequest<AlertRule[]>(
      `/workspaces/${workspaceId}/projects/${projectId}/monitoring/alerts/rules`
    );
  },
  createAlertRule(
    workspaceId: string,
    projectId: string,
    payload: {
      name: string;
      condition_type: AlertConditionType;
      threshold_value?: number | null;
      severity: "info" | "warning" | "high" | "critical";
      namespace?: string | null;
    }
  ) {
    return apiRequest<AlertRule>(
      `/workspaces/${workspaceId}/projects/${projectId}/monitoring/alerts/rules`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    );
  },
  deleteAlertRule(workspaceId: string, projectId: string, ruleId: string) {
    return apiRequest<void>(
      `/workspaces/${workspaceId}/projects/${projectId}/monitoring/alerts/rules/${ruleId}`,
      { method: "DELETE" }
    );
  },
  listAlerts(workspaceId: string, projectId: string) {
    return apiRequest<AlertInstance[]>(
      `/workspaces/${workspaceId}/projects/${projectId}/monitoring/alerts`
    );
  },
  evaluateAlerts(workspaceId: string, projectId: string) {
    return apiRequest<{ evaluated_rules: number; fired: number; resolved: number }>(
      `/workspaces/${workspaceId}/projects/${projectId}/monitoring/alerts/evaluate`,
      { method: "POST" }
    );
  },
};

export interface LogEntry {
  id: string;
  workspace_id: string;
  project_id: string;
  connector_id: string;
  timestamp: string;
  ingested_at: string;
  source: string;
  severity: "DEBUG" | "INFO" | "WARNING" | "ERROR" | "CRITICAL";
  namespace: string;
  pod_name: string | null;
  container_name: string | null;
  resource_kind: string | null;
  resource_name: string | null;
  correlation_id: string | null;
  message: string;
  attributes_json: Record<string, unknown>;
  is_untrusted: boolean;
}

export interface PaginatedLogs {
  items: LogEntry[];
  total: number;
  limit: number;
  offset: number;
}

export interface KubernetesEventItem {
  id: string;
  workspace_id: string;
  project_id: string;
  connector_id: string;
  event_type: string;
  reason: string;
  message: string;
  namespace: string;
  involved_kind: string;
  involved_name: string;
  source_component: string | null;
  count: number;
  first_observed_at: string | null;
  last_observed_at: string;
  ingested_at: string;
}

export interface PaginatedEvents {
  items: KubernetesEventItem[];
  total: number;
  limit: number;
  offset: number;
}

export interface LogCollectionStatusItem {
  id: string;
  connector_id: string;
  source: string;
  status: string;
  status_reason: string | null;
  logs_ingested: number;
  events_ingested: number;
  duplicates_skipped: number;
  errors_json: Array<Record<string, unknown>>;
  collected_at: string;
}

export interface LogsStatusSummary {
  project_id: string;
  total_logs: number;
  total_events: number;
  loki_available: boolean;
  loki_status_reason: string | null;
  latest_collection: LogCollectionStatusItem | null;
  recent_collections: LogCollectionStatusItem[];
}

export const logsApi = {
  searchLogs(
    workspaceId: string,
    projectId: string,
    params?: {
      severity?: string;
      start_time?: string;
      end_time?: string;
      namespace?: string;
      pod?: string;
      q?: string;
      limit?: number;
      offset?: number;
    }
  ) {
    const qs = new URLSearchParams();
    if (params?.severity) qs.set("severity", params.severity);
    if (params?.start_time) qs.set("start_time", params.start_time);
    if (params?.end_time) qs.set("end_time", params.end_time);
    if (params?.namespace) qs.set("namespace", params.namespace);
    if (params?.pod) qs.set("pod", params.pod);
    if (params?.q) qs.set("q", params.q);
    if (params?.limit !== undefined) qs.set("limit", String(params.limit));
    if (params?.offset !== undefined) qs.set("offset", String(params.offset));
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return apiRequest<PaginatedLogs>(
      `/workspaces/${workspaceId}/projects/${projectId}/logs${suffix}`
    );
  },
  searchEvents(
    workspaceId: string,
    projectId: string,
    params?: {
      event_type?: string;
      reason?: string;
      namespace?: string;
      resource_name?: string;
      q?: string;
      limit?: number;
      offset?: number;
    }
  ) {
    const qs = new URLSearchParams();
    if (params?.event_type) qs.set("event_type", params.event_type);
    if (params?.reason) qs.set("reason", params.reason);
    if (params?.namespace) qs.set("namespace", params.namespace);
    if (params?.resource_name) qs.set("resource_name", params.resource_name);
    if (params?.q) qs.set("q", params.q);
    if (params?.limit !== undefined) qs.set("limit", String(params.limit));
    if (params?.offset !== undefined) qs.set("offset", String(params.offset));
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return apiRequest<PaginatedEvents>(
      `/workspaces/${workspaceId}/projects/${projectId}/logs/events${suffix}`
    );
  },
  getStatus(workspaceId: string, projectId: string) {
    return apiRequest<LogsStatusSummary>(
      `/workspaces/${workspaceId}/projects/${projectId}/logs/status`
    );
  },
};

export interface AIProviderStatus {
  configured: boolean;
  available: boolean;
  provider: string | null;
  model: string | null;
  status_reason: string | null;
}

export interface InvestigationToolCall {
  id: string;
  tool_name: string;
  sanitized_args_json: Record<string, unknown>;
  status: string;
  record_count: number;
  evidence_summary: string;
  duration_ms: number;
  created_at: string;
}

export interface InvestigationFinding {
  id: string;
  finding_type: "observation" | "root_cause" | "hypothesis";
  title: string;
  description: string;
  evidence_refs_json: string[];
  created_at: string;
}

export interface AIInvestigation {
  id: string;
  workspace_id: string;
  project_id: string;
  triggered_by: string;
  user_request: string;
  classification: string;
  status: string;
  provider_name: string | null;
  model_name: string | null;
  incident_summary: string | null;
  affected_resources_json: Array<Record<string, unknown>>;
  observations_json: string[];
  hypotheses_json: string[];
  missing_evidence_json: string[];
  confidence_level: string | null;
  confidence_explanation: string | null;
  recommended_next_steps_json: string[];
  error_message: string | null;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
}

export interface AIInvestigationDetail {
  investigation: AIInvestigation;
  findings: InvestigationFinding[];
  tool_calls: InvestigationToolCall[];
}

export interface RemediationProposal {
  id: string;
  workspace_id: string;
  project_id: string;
  investigation_id: string | null;
  created_by: string;
  problem_summary: string;
  affected_resource_json: Record<string, unknown>;
  proposed_action: string;
  parameters_json: Record<string, unknown>;
  rationale: string;
  expected_result: string;
  potential_risks: string;
  required_permission: string;
  approval_status: "pending" | "approved" | "rejected";
  decided_by: string | null;
  decided_at: string | null;
  decision_comment: string | null;
  created_at: string;
  updated_at: string;
}

export const aiAgentApi = {
  getStatus(workspaceId: string, projectId: string) {
    return apiRequest<AIProviderStatus>(
      `/workspaces/${workspaceId}/projects/${projectId}/ai/status`
    );
  },
  startInvestigation(workspaceId: string, projectId: string, userRequest: string) {
    return apiRequest<AIInvestigationDetail>(
      `/workspaces/${workspaceId}/projects/${projectId}/ai/investigations`,
      {
        method: "POST",
        body: JSON.stringify({ user_request: userRequest }),
      }
    );
  },
  listInvestigations(workspaceId: string, projectId: string) {
    return apiRequest<{ items: AIInvestigation[]; total: number }>(
      `/workspaces/${workspaceId}/projects/${projectId}/ai/investigations`
    );
  },
  getInvestigationDetail(workspaceId: string, projectId: string, investigationId: string) {
    return apiRequest<AIInvestigationDetail>(
      `/workspaces/${workspaceId}/projects/${projectId}/ai/investigations/${investigationId}`
    );
  },
  listProposals(workspaceId: string, projectId: string) {
    return apiRequest<{ items: RemediationProposal[]; total: number }>(
      `/workspaces/${workspaceId}/projects/${projectId}/ai/proposals`
    );
  },
  approveProposal(workspaceId: string, projectId: string, proposalId: string, comment?: string) {
    return apiRequest<RemediationProposal>(
      `/workspaces/${workspaceId}/projects/${projectId}/ai/proposals/${proposalId}/approve`,
      {
        method: "POST",
        body: JSON.stringify({ comment: comment || null }),
      }
    );
  },
  rejectProposal(workspaceId: string, projectId: string, proposalId: string, comment?: string) {
    return apiRequest<RemediationProposal>(
      `/workspaces/${workspaceId}/projects/${projectId}/ai/proposals/${proposalId}/reject`,
      {
        method: "POST",
        body: JSON.stringify({ comment: comment || null }),
      }
    );
  },
};

export type IncidentSeverity = "critical" | "high" | "medium" | "low";
export type IncidentStatus = "open" | "acknowledged" | "investigating" | "resolved" | "closed";

export interface Incident {
  id: string;
  workspace_id: string;
  project_id: string;
  incident_number: number;
  incident_key: string;
  title: string;
  description: string;
  severity: IncidentSeverity;
  status: IncidentStatus;
  source: string;
  alert_fingerprint: string | null;
  assigned_to: string | null;
  created_by: string | null;
  resolution_summary: string | null;
  acknowledged_at: string | null;
  resolved_at: string | null;
  closed_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface IncidentOverview {
  project_id: string;
  total: number;
  open_count: number;
  acknowledged_count: number;
  investigating_count: number;
  resolved_count: number;
  closed_count: number;
  critical_open: number;
}

export interface IncidentTimelineEvent {
  id: string;
  incident_id: string;
  event_type: string;
  actor_type: string;
  actor_id: string | null;
  correlation_id: string | null;
  summary: string;
  details_json: Record<string, unknown>;
  created_at: string;
}

export interface IncidentEvidenceBundle {
  incident_id: string;
  references: Array<{
    id: string;
    evidence_type: string;
    reference_id: string;
    note: string | null;
    created_at: string;
  }>;
  alerts: Array<Record<string, unknown>>;
  resources: Array<Record<string, unknown>>;
  logs: Array<Record<string, unknown>>;
  k8s_events: Array<Record<string, unknown>>;
  investigations: Array<Record<string, unknown>>;
  proposals: Array<Record<string, unknown>>;
}

export const incidentsApi = {
  getOverview(workspaceId: string, projectId: string) {
    return apiRequest<IncidentOverview>(
      `/workspaces/${workspaceId}/projects/${projectId}/incidents/overview`
    );
  },
  list(
    workspaceId: string,
    projectId: string,
    params?: { status?: string; severity?: string; source?: string; q?: string }
  ) {
    const qs = new URLSearchParams();
    if (params?.status) qs.set("status", params.status);
    if (params?.severity) qs.set("severity", params.severity);
    if (params?.source) qs.set("source", params.source);
    if (params?.q) qs.set("q", params.q);
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return apiRequest<{ items: Incident[]; total: number }>(
      `/workspaces/${workspaceId}/projects/${projectId}/incidents${suffix}`
    );
  },
  create(
    workspaceId: string,
    projectId: string,
    payload: { title: string; description: string; severity: IncidentSeverity }
  ) {
    return apiRequest<Incident>(
      `/workspaces/${workspaceId}/projects/${projectId}/incidents`,
      { method: "POST", body: JSON.stringify(payload) }
    );
  },
  update(
    workspaceId: string,
    projectId: string,
    incidentId: string,
    payload: { severity?: IncidentSeverity; status?: "investigating" }
  ) {
    return apiRequest<Incident>(
      `/workspaces/${workspaceId}/projects/${projectId}/incidents/${incidentId}`,
      { method: "PATCH", body: JSON.stringify(payload) }
    );
  },
  acknowledge(workspaceId: string, projectId: string, incidentId: string) {
    return apiRequest<Incident>(
      `/workspaces/${workspaceId}/projects/${projectId}/incidents/${incidentId}/acknowledge`,
      { method: "POST" }
    );
  },
  assign(workspaceId: string, projectId: string, incidentId: string, assignedTo: string | null) {
    return apiRequest<Incident>(
      `/workspaces/${workspaceId}/projects/${projectId}/incidents/${incidentId}/assign`,
      { method: "POST", body: JSON.stringify({ assigned_to: assignedTo }) }
    );
  },
  resolve(workspaceId: string, projectId: string, incidentId: string, resolutionSummary: string) {
    return apiRequest<Incident>(
      `/workspaces/${workspaceId}/projects/${projectId}/incidents/${incidentId}/resolve`,
      { method: "POST", body: JSON.stringify({ resolution_summary: resolutionSummary }) }
    );
  },
  close(workspaceId: string, projectId: string, incidentId: string) {
    return apiRequest<Incident>(
      `/workspaces/${workspaceId}/projects/${projectId}/incidents/${incidentId}/close`,
      { method: "POST" }
    );
  },
  reopen(workspaceId: string, projectId: string, incidentId: string) {
    return apiRequest<Incident>(
      `/workspaces/${workspaceId}/projects/${projectId}/incidents/${incidentId}/reopen`,
      { method: "POST" }
    );
  },
  getTimeline(workspaceId: string, projectId: string, incidentId: string) {
    return apiRequest<IncidentTimelineEvent[]>(
      `/workspaces/${workspaceId}/projects/${projectId}/incidents/${incidentId}/timeline`
    );
  },
  getEvidence(workspaceId: string, projectId: string, incidentId: string) {
    return apiRequest<IncidentEvidenceBundle>(
      `/workspaces/${workspaceId}/projects/${projectId}/incidents/${incidentId}/evidence`
    );
  },
  startInvestigation(workspaceId: string, projectId: string, incidentId: string) {
    return apiRequest<AIInvestigationDetail>(
      `/workspaces/${workspaceId}/projects/${projectId}/incidents/${incidentId}/investigations`,
      { method: "POST" }
    );
  },
};

// --- Phase 9: Human Approval & Action Governance ---

export type ApprovalStatus = "pending" | "approved" | "rejected" | "expired" | "cancelled";

export interface ApprovalDecisionItem {
  id: string;
  approval_request_id: string;
  decided_by: string;
  decision: string;
  comment: string | null;
  audit_metadata_json: Record<string, unknown>;
  decided_at: string;
}

export interface ApprovalHistoryEventItem {
  id: string;
  approval_request_id: string;
  event_type: string;
  actor_type: string;
  actor_id: string | null;
  correlation_id: string | null;
  summary: string;
  metadata_json: Record<string, unknown>;
  created_at: string;
}

export interface ApprovalSnapshotResponse {
  approval_request_id: string;
  snapshot_sha256: string;
  hash_verified: boolean;
  verification_error: string | null;
  snapshot: Record<string, unknown>;
}

export interface ApprovalRequestItem {
  id: string;
  workspace_id: string;
  project_id: string;
  proposal_id: string;
  incident_id: string | null;
  requested_by: string;
  status: ApprovalStatus;
  request_reason: string;
  proposal_snapshot_json: Record<string, unknown>;
  snapshot_sha256: string;
  hash_verified: boolean;
  is_expired: boolean;
  expires_at: string;
  decided_at: string | null;
  created_at: string;
  updated_at: string;
  decisions: ApprovalDecisionItem[];
}

export interface PaginatedApprovals {
  items: ApprovalRequestItem[];
  total: number;
  limit: number;
  offset: number;
}

export interface ApprovalOverview {
  total: number;
  pending: number;
  approved: number;
  rejected: number;
  expired: number;
  cancelled: number;
}

export const approvalsApi = {
  getOverview(workspaceId: string, projectId: string) {
    return apiRequest<ApprovalOverview>(
      `/workspaces/${workspaceId}/projects/${projectId}/approvals/overview`
    );
  },
  list(
    workspaceId: string,
    projectId: string,
    params?: {
      status?: string;
      requested_by?: string;
      reviewer_id?: string;
      incident_id?: string;
      expired_only?: boolean;
      limit?: number;
      offset?: number;
    }
  ) {
    const qs = new URLSearchParams();
    if (params?.status) qs.set("status", params.status);
    if (params?.requested_by) qs.set("requested_by", params.requested_by);
    if (params?.reviewer_id) qs.set("reviewer_id", params.reviewer_id);
    if (params?.incident_id) qs.set("incident_id", params.incident_id);
    if (params?.expired_only !== undefined) qs.set("expired_only", String(params.expired_only));
    if (params?.limit !== undefined) qs.set("limit", String(params.limit));
    if (params?.offset !== undefined) qs.set("offset", String(params.offset));
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return apiRequest<PaginatedApprovals>(
      `/workspaces/${workspaceId}/projects/${projectId}/approvals${suffix}`
    );
  },
  create(
    workspaceId: string,
    projectId: string,
    payload: {
      proposal_id: string;
      incident_id?: string | null;
      request_reason?: string;
      expires_in_minutes?: number;
    }
  ) {
    return apiRequest<ApprovalRequestItem>(
      `/workspaces/${workspaceId}/projects/${projectId}/approvals`,
      { method: "POST", body: JSON.stringify(payload) }
    );
  },
  get(workspaceId: string, projectId: string, approvalId: string) {
    return apiRequest<ApprovalRequestItem>(
      `/workspaces/${workspaceId}/projects/${projectId}/approvals/${approvalId}`
    );
  },
  getSnapshot(workspaceId: string, projectId: string, approvalId: string) {
    return apiRequest<ApprovalSnapshotResponse>(
      `/workspaces/${workspaceId}/projects/${projectId}/approvals/${approvalId}/snapshot`
    );
  },
  getHistory(workspaceId: string, projectId: string, approvalId: string) {
    return apiRequest<ApprovalHistoryEventItem[]>(
      `/workspaces/${workspaceId}/projects/${projectId}/approvals/${approvalId}/history`
    );
  },
  approve(workspaceId: string, projectId: string, approvalId: string, comment?: string) {
    return apiRequest<ApprovalRequestItem>(
      `/workspaces/${workspaceId}/projects/${projectId}/approvals/${approvalId}/approve`,
      { method: "POST", body: JSON.stringify({ comment: comment || null }) }
    );
  },
  reject(workspaceId: string, projectId: string, approvalId: string, comment?: string) {
    return apiRequest<ApprovalRequestItem>(
      `/workspaces/${workspaceId}/projects/${projectId}/approvals/${approvalId}/reject`,
      { method: "POST", body: JSON.stringify({ comment: comment || null }) }
    );
  },
  cancel(workspaceId: string, projectId: string, approvalId: string, reason?: string) {
    return apiRequest<ApprovalRequestItem>(
      `/workspaces/${workspaceId}/projects/${projectId}/approvals/${approvalId}/cancel`,
      { method: "POST", body: JSON.stringify({ reason: reason || null }) }
    );
  },
};

// --- Phase 10: Secure Execution Engine ---

export type ExecutionStatus =
  | "pending"
  | "validating"
  | "authorized"
  | "queued"
  | "running"
  | "succeeded"
  | "failed"
  | "cancelled"
  | "timed_out"
  | "verification_failed";

export interface ActionSpecItem {
  action_id: string;
  description: string;
  resource_type: string;
  required_permission: string;
  risk_level: string;
  expected_outcome: string;
  verification_procedure: string;
  timeout_seconds: number;
}

export interface ExecutionAuditEventItem {
  id: string;
  execution_job_id: string;
  event_type: string;
  actor_type: string;
  actor_id: string | null;
  correlation_id: string | null;
  summary: string;
  metadata_json: Record<string, unknown>;
  created_at: string;
}

export interface ExecutionJobItem {
  id: string;
  workspace_id: string;
  project_id: string;
  approval_request_id: string;
  decision_id: string;
  proposal_id: string;
  incident_id: string | null;
  initiated_by: string;
  idempotency_key: string;
  action_name: string;
  resource_type: string;
  validated_parameters_json: Record<string, unknown>;
  snapshot_sha256: string;
  adapter_mode: string;
  status: ExecutionStatus;
  result_summary: string | null;
  verification_status: string;
  verification_details_json: Record<string, unknown>;
  error_message: string | null;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface PaginatedExecutions {
  items: ExecutionJobItem[];
  total: number;
  limit: number;
  offset: number;
}

export interface ExecutionOverview {
  total: number;
  pending: number;
  running: number;
  succeeded: number;
  failed: number;
  verification_failed: number;
  timed_out: number;
  cancelled: number;
}

export const executionsApi = {
  getOverview(workspaceId: string, projectId: string) {
    return apiRequest<ExecutionOverview>(
      `/workspaces/${workspaceId}/projects/${projectId}/executions/overview`
    );
  },
  listActions(workspaceId: string, projectId: string) {
    return apiRequest<ActionSpecItem[]>(
      `/workspaces/${workspaceId}/projects/${projectId}/executions/actions`
    );
  },
  list(
    workspaceId: string,
    projectId: string,
    params?: {
      status?: string;
      approval_request_id?: string;
      incident_id?: string;
      limit?: number;
      offset?: number;
    }
  ) {
    const qs = new URLSearchParams();
    if (params?.status) qs.set("status", params.status);
    if (params?.approval_request_id) qs.set("approval_request_id", params.approval_request_id);
    if (params?.incident_id) qs.set("incident_id", params.incident_id);
    if (params?.limit !== undefined) qs.set("limit", String(params.limit));
    if (params?.offset !== undefined) qs.set("offset", String(params.offset));
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return apiRequest<PaginatedExecutions>(
      `/workspaces/${workspaceId}/projects/${projectId}/executions${suffix}`
    );
  },
  trigger(
    workspaceId: string,
    projectId: string,
    payload: { approval_request_id: string; idempotency_key?: string }
  ) {
    return apiRequest<ExecutionJobItem>(
      `/workspaces/${workspaceId}/projects/${projectId}/executions`,
      { method: "POST", body: JSON.stringify(payload) }
    );
  },
  get(workspaceId: string, projectId: string, executionId: string) {
    return apiRequest<ExecutionJobItem>(
      `/workspaces/${workspaceId}/projects/${projectId}/executions/${executionId}`
    );
  },
  getAudit(workspaceId: string, projectId: string, executionId: string) {
    return apiRequest<ExecutionAuditEventItem[]>(
      `/workspaces/${workspaceId}/projects/${projectId}/executions/${executionId}/audit`
    );
  },
  cancel(workspaceId: string, projectId: string, executionId: string, reason?: string) {
    return apiRequest<ExecutionJobItem>(
      `/workspaces/${workspaceId}/projects/${projectId}/executions/${executionId}/cancel`,
      { method: "POST", body: JSON.stringify({ reason: reason || null }) }
    );
  },
};

// --- Phase 11: Audit, Notifications & Administration ---

export interface AuditRecordItem {
  id: string;
  workspace_id: string;
  project_id: string | null;
  category: string;
  event_type: string;
  actor_type: string;
  actor_id: string | null;
  target_type: string | null;
  target_id: string | null;
  outcome: string;
  correlation_id: string | null;
  summary: string;
  metadata_json: Record<string, unknown>;
  created_at: string;
}

export interface AuditListResponse {
  items: AuditRecordItem[];
  total: number;
  limit: number;
  offset: number;
}

export interface AuditSummary {
  total: number;
  user_activity: number;
  infrastructure_action: number;
  security_event: number;
  admin_config: number;
  denied_or_failed: number;
}

export interface NotificationItem {
  id: string;
  workspace_id: string;
  project_id: string | null;
  recipient_user_id: string | null;
  notification_type: string;
  severity: string;
  title: string;
  message: string;
  source_type: string | null;
  source_id: string | null;
  is_read: boolean;
  read_at: string | null;
  created_at: string;
}

export interface NotificationListResponse {
  items: NotificationItem[];
  total: number;
  unread_count: number;
  limit: number;
  offset: number;
}

export interface WorkspaceConfig {
  workspace_id: string;
  approval_ttl_minutes: number;
  prevent_self_approval: boolean;
  incident_auto_create: boolean;
  incident_auto_resolve: boolean;
  notify_on_incident: boolean;
  notify_on_approval: boolean;
  audit_retention_days: number;
  updated_by: string | null;
  updated_at: string | null;
}

export interface SystemHealthStatus {
  environment: string;
  database_connected: boolean;
  database_dialect: string;
  redis_configured: boolean;
  ai_provider_configured: boolean;
  prometheus_configured: boolean;
  loki_configured: boolean;
  rate_limiting_enabled: boolean;
  default_approval_ttl_minutes: number;
  prevent_self_approval: boolean;
}

export const auditApi = {
  getSummary(workspaceId: string) {
    return apiRequest<AuditSummary>(`/workspaces/${workspaceId}/audit/summary`);
  },
  list(
    workspaceId: string,
    params?: { category?: string; outcome?: string; q?: string; limit?: number; offset?: number }
  ) {
    const qs = new URLSearchParams();
    if (params?.category) qs.set("category", params.category);
    if (params?.outcome) qs.set("outcome", params.outcome);
    if (params?.q) qs.set("q", params.q);
    if (params?.limit !== undefined) qs.set("limit", String(params.limit));
    if (params?.offset !== undefined) qs.set("offset", String(params.offset));
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return apiRequest<AuditListResponse>(`/workspaces/${workspaceId}/audit${suffix}`);
  },
  exportRecords(workspaceId: string, category?: string) {
    const suffix = category ? `?category=${encodeURIComponent(category)}` : "";
    return apiRequest<AuditRecordItem[]>(`/workspaces/${workspaceId}/audit/export${suffix}`);
  },
};

export const notificationsApi = {
  getUnreadCount(workspaceId: string) {
    return apiRequest<{ unread_count: number }>(
      `/workspaces/${workspaceId}/notifications/unread-count`
    );
  },
  list(
    workspaceId: string,
    params?: { notification_type?: string; unread_only?: boolean; limit?: number }
  ) {
    const qs = new URLSearchParams();
    if (params?.notification_type) qs.set("notification_type", params.notification_type);
    if (params?.unread_only) qs.set("unread_only", "true");
    if (params?.limit !== undefined) qs.set("limit", String(params.limit));
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return apiRequest<NotificationListResponse>(
      `/workspaces/${workspaceId}/notifications${suffix}`
    );
  },
  markRead(workspaceId: string, notificationId: string) {
    return apiRequest<NotificationItem>(
      `/workspaces/${workspaceId}/notifications/${notificationId}/read`,
      { method: "POST" }
    );
  },
  markAllRead(workspaceId: string) {
    return apiRequest<{ marked_read: number }>(
      `/workspaces/${workspaceId}/notifications/read-all`,
      { method: "POST" }
    );
  },
};

export const adminApi = {
  getHealth(workspaceId: string) {
    return apiRequest<SystemHealthStatus>(`/workspaces/${workspaceId}/admin/health`);
  },
  getConfig(workspaceId: string) {
    return apiRequest<WorkspaceConfig>(`/workspaces/${workspaceId}/admin/config`);
  },
  updateConfig(workspaceId: string, payload: Partial<WorkspaceConfig>) {
    return apiRequest<WorkspaceConfig>(`/workspaces/${workspaceId}/admin/config`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
  },
  updateMemberStatus(workspaceId: string, memberId: string, status: "active" | "suspended") {
    return apiRequest<{ id: string; workspace_id: string; user_id: string; status: string }>(
      `/workspaces/${workspaceId}/admin/members/${memberId}/status`,
      { method: "PATCH", body: JSON.stringify({ status }) }
    );
  },
};

// --- Phase 15: Encrypted Secrets Vault ---

export interface SecretMetadataItem {
  id: string;
  workspace_id: string;
  project_id: string | null;
  name: string;
  scope: string;
  description: string;
  key_version: number;
  masked_hint: string;
  status: "active" | "revoked";
  created_by: string;
  updated_by: string | null;
  revoked_by: string | null;
  revoked_at: string | null;
  last_accessed_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface SecretListResponse {
  items: SecretMetadataItem[];
  total: number;
}

export interface SecretRevealResponse {
  id: string;
  workspace_id: string;
  project_id: string | null;
  name: string;
  scope: string;
  key_version: number;
  value: string;
  revealed_at: string;
}

export interface VaultStatusResponse {
  configured: boolean;
  algorithm: string;
  key_version: number;
  error: string | null;
}

export const secretsVaultApi = {
  getStatus(workspaceId: string) {
    return apiRequest<VaultStatusResponse>(`/workspaces/${workspaceId}/security/secrets/status`);
  },
  list(workspaceId: string, projectId?: string) {
    const suffix = projectId ? `?project_id=${encodeURIComponent(projectId)}` : "";
    return apiRequest<SecretListResponse>(`/workspaces/${workspaceId}/security/secrets${suffix}`);
  },
  create(
    workspaceId: string,
    payload: { name: string; value: string; project_id?: string | null; description?: string }
  ) {
    return apiRequest<SecretMetadataItem>(`/workspaces/${workspaceId}/security/secrets`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },
  reveal(workspaceId: string, secretId: string, projectId?: string | null) {
    const suffix = projectId ? `?project_id=${encodeURIComponent(projectId)}` : "";
    return apiRequest<SecretRevealResponse>(
      `/workspaces/${workspaceId}/security/secrets/${secretId}/reveal${suffix}`,
      { method: "POST" }
    );
  },
  update(
    workspaceId: string,
    secretId: string,
    payload: { value?: string; description?: string },
    projectId?: string | null
  ) {
    const suffix = projectId ? `?project_id=${encodeURIComponent(projectId)}` : "";
    return apiRequest<SecretMetadataItem>(
      `/workspaces/${workspaceId}/security/secrets/${secretId}${suffix}`,
      { method: "PATCH", body: JSON.stringify(payload) }
    );
  },
  revoke(workspaceId: string, secretId: string, projectId?: string | null) {
    const suffix = projectId ? `?project_id=${encodeURIComponent(projectId)}` : "";
    return apiRequest<SecretMetadataItem>(
      `/workspaces/${workspaceId}/security/secrets/${secretId}/revoke${suffix}`,
      { method: "POST" }
    );
  },
};

export type ConnectionLifecycleState = "no_connection" | "revoked" | "unavailable" | "ready";

export interface ConnectorSummary {
  id: string;
  name: string;
  connector_type: string;
  status: string;
  is_active: boolean;
  last_heartbeat_at: string | null;
  last_error: string | null;
}

export interface DeploymentWorkloadItem {
  id: string;
  name: string;
  namespace: string;
  runtime: string;
  status: string;
  is_ready: boolean | null;
  image: string | null;
  tag: string | null;
  desired_replicas: number | null;
  ready_replicas: number | null;
  available_replicas: number | null;
  revision: number | null;
  strategy: string | null;
  collected_at: string;
  last_successful_update_at: string | null;
}

export interface GovernedOperationHistoryItem {
  execution_job_id: string;
  approval_request_id: string;
  proposal_id: string;
  action_name: string;
  resource_type: string;
  parameters: Record<string, unknown>;
  adapter_mode: string;
  status: string;
  verification_status: string;
  result_summary: string | null;
  error_message: string | null;
  requested_by: string | null;
  approved_by: string | null;
  executed_by: string | null;
  created_at: string;
  started_at: string | null;
  completed_at: string | null;
}

export interface DeploymentsOverviewResponse {
  project_id: string;
  connection_state: ConnectionLifecycleState;
  connection_reason: string;
  provider: string;
  connector: ConnectorSummary | null;
  supported_actions: string[];
  workloads: DeploymentWorkloadItem[];
  history: GovernedOperationHistoryItem[];
  pending_approvals: ApprovalRequestItem[];
}

export interface GovernedOperationSubmitResponse {
  approval_request: ApprovalRequestItem;
  governance_note: string;
}

export interface OperationalWorkloadItem {
  id: string;
  name: string;
  namespace: string;
  resource_kind: string;
  runtime: string;
  status: string;
  is_ready: boolean | null;
  current_replicas: number | null;
  desired_replicas: number | null;
  ready_replicas: number | null;
  restart_count: number;
  collected_at: string;
  last_successful_update_at: string | null;
}

export interface OperationsOverviewResponse {
  project_id: string;
  connection_state: ConnectionLifecycleState;
  connection_reason: string;
  provider: string;
  connector: ConnectorSummary | null;
  supported_actions: string[];
  workloads: OperationalWorkloadItem[];
  history: GovernedOperationHistoryItem[];
  pending_approvals: ApprovalRequestItem[];
}

export const deploymentsApi = {
  getOverview(workspaceId: string, projectId: string) {
    return apiRequest<DeploymentsOverviewResponse>(
      `/workspaces/${workspaceId}/projects/${projectId}/deployments/overview`
    );
  },
  proposeDeploy(
    workspaceId: string,
    projectId: string,
    payload: { namespace: string; deployment: string; image: string; tag: string; rationale: string }
  ) {
    return apiRequest<GovernedOperationSubmitResponse>(
      `/workspaces/${workspaceId}/projects/${projectId}/deployments/deploy`,
      { method: "POST", body: JSON.stringify(payload) }
    );
  },
  proposeRollback(
    workspaceId: string,
    projectId: string,
    payload: { namespace: string; deployment: string; revision?: number | null; rationale: string }
  ) {
    return apiRequest<GovernedOperationSubmitResponse>(
      `/workspaces/${workspaceId}/projects/${projectId}/deployments/rollback`,
      { method: "POST", body: JSON.stringify(payload) }
    );
  },
};

export const operationsApi = {
  getOverview(workspaceId: string, projectId: string) {
    return apiRequest<OperationsOverviewResponse>(
      `/workspaces/${workspaceId}/projects/${projectId}/operations/overview`
    );
  },
  proposeScale(
    workspaceId: string,
    projectId: string,
    payload: { namespace: string; deployment: string; replicas: number; rationale: string }
  ) {
    return apiRequest<GovernedOperationSubmitResponse>(
      `/workspaces/${workspaceId}/projects/${projectId}/operations/scale`,
      { method: "POST", body: JSON.stringify(payload) }
    );
  },
  proposeRestart(
    workspaceId: string,
    projectId: string,
    payload: {
      resource_kind: "Deployment" | "Container";
      namespace?: string;
      name: string;
      rationale: string;
    }
  ) {
    return apiRequest<GovernedOperationSubmitResponse>(
      `/workspaces/${workspaceId}/projects/${projectId}/operations/restart`,
      { method: "POST", body: JSON.stringify(payload) }
    );
  },
};
