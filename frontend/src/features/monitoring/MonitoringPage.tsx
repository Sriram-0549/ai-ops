import {
  Activity,
  AlertTriangle,
  Bell,
  Cpu,
  HardDrive,
  Plus,
  RefreshCw,
  Search,
  Server,
  Trash2,
  X,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import { useWorkspace } from "../../app/WorkspaceContext";
import {
  ApiError,
  monitoringApi,
  projectApi,
  type AlertConditionType,
  type AlertInstance,
  type AlertRule,
  type InfrastructureResource,
  type MetricPoint,
  type MonitoringCollectionRecord,
  type MonitoringOverview,
  type Project,
  type PrometheusMetricsResponse,
  type ResourceDetail,
} from "../../lib/api";

const STATUS_BADGE: Record<string, string> = {
  healthy: "bg-emerald-50 text-emerald-700 border-emerald-200",
  warning: "bg-amber-50 text-amber-800 border-amber-200",
  critical: "bg-red-50 text-red-700 border-red-200",
  unavailable: "bg-neutral-200 text-neutral-700 border-neutral-300",
  deleted: "bg-neutral-100 text-neutral-500 border-neutral-300",
};

function SparkChart({
  title,
  points,
  latestValue,
  strokeColor,
}: {
  title: string;
  points: MetricPoint[];
  latestValue: number | null;
  strokeColor: string;
}) {
  if (points.length === 0) {
    return (
      <div className="rounded-lg border border-neutral-200 bg-neutral-50 p-4 text-xs text-neutral-500">
        <div className="font-medium text-neutral-800 mb-1">{title}</div>
        No samples returned for this time range.
      </div>
    );
  }

  const width = 420;
  const height = 110;
  const maxVal = Math.max(100, ...points.map((p) => p.value));
  const minVal = 0;
  const coords = points.map((p, idx) => {
    const x = points.length === 1 ? width / 2 : (idx / (points.length - 1)) * width;
    const y = height - ((p.value - minVal) / (maxVal - minVal || 1)) * (height - 16) - 8;
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  });

  return (
    <div className="rounded-lg border border-neutral-200 bg-neutral-50 p-4 space-y-2">
      <div className="flex items-center justify-between">
        <span className="text-xs font-medium text-neutral-700">{title}</span>
        <span className="text-sm font-semibold text-neutral-900 font-mono">
          {latestValue !== null ? `${latestValue.toFixed(1)}%` : "—"}
        </span>
      </div>
      <svg viewBox={`0 0 ${width} ${height}`} className="w-full h-28 overflow-visible">
        <polyline
          fill="none"
          stroke={strokeColor}
          strokeWidth="2.5"
          strokeLinejoin="round"
          strokeLinecap="round"
          points={coords.join(" ")}
        />
      </svg>
      <div className="flex justify-between text-[10px] text-neutral-500 font-mono">
        <span>{new Date(points[0].timestamp).toLocaleTimeString()}</span>
        <span>Source: {points[0].source}</span>
        <span>{new Date(points[points.length - 1].timestamp).toLocaleTimeString()}</span>
      </div>
    </div>
  );
}

export function MonitoringPage() {
  const { activeWorkspace, hasPermission } = useWorkspace();
  const activeWorkspaceId = activeWorkspace?.id ?? "";

  const [projects, setProjects] = useState<Project[]>([]);
  const [selectedProjectId, setSelectedProjectId] = useState<string>("");
  const [lookback, setLookback] = useState<number>(60);

  const [overview, setOverview] = useState<MonitoringOverview | null>(null);
  const [resources, setResources] = useState<InfrastructureResource[]>([]);
  const [metrics, setMetrics] = useState<PrometheusMetricsResponse | null>(null);
  const [collections, setCollections] = useState<MonitoringCollectionRecord[]>([]);
  const [rules, setRules] = useState<AlertRule[]>([]);
  const [alerts, setAlerts] = useState<AlertInstance[]>([]);
  const [detail, setDetail] = useState<ResourceDetail | null>(null);

  const [activeTab, setActiveTab] = useState<"node" | "pod" | "deployment" | "service">("pod");
  const [nsFilter, setNsFilter] = useState<string>("");
  const [searchQuery, setSearchQuery] = useState<string>("");

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Alert rule form
  const [ruleName, setRuleName] = useState("");
  const [ruleCond, setRuleCond] = useState<AlertConditionType>("pod_not_ready");
  const [ruleSeverity, setRuleSeverity] = useState<"info" | "warning" | "high" | "critical">(
    "warning"
  );
  const [ruleThreshold, setRuleThreshold] = useState<string>("");

  useEffect(() => {
    let active = true;
    async function loadProjects() {
      if (!activeWorkspaceId) {
        setProjects([]);
        setSelectedProjectId("");
        return;
      }
      try {
        const list = await projectApi.list(activeWorkspaceId);
        if (!active) return;
        setProjects(list);
        setSelectedProjectId((prev) =>
          prev && list.some((p) => p.id === prev) ? prev : list[0]?.id ?? ""
        );
      } catch (err) {
        if (active) setError(err instanceof ApiError ? err.message : "Failed to load projects.");
      }
    }
    void loadProjects();
    return () => {
      active = false;
    };
  }, [activeWorkspaceId]);

  const loadMonitoring = useCallback(async () => {
    if (!activeWorkspaceId || !selectedProjectId) return;
    setLoading(true);
    setError(null);
    try {
      const [ov, resList, met, colList, rList, aList] = await Promise.all([
        monitoringApi.getOverview(activeWorkspaceId, selectedProjectId),
        monitoringApi.listResources(activeWorkspaceId, selectedProjectId),
        monitoringApi.getMetrics(activeWorkspaceId, selectedProjectId, lookback),
        monitoringApi.listCollections(activeWorkspaceId, selectedProjectId),
        monitoringApi.listAlertRules(activeWorkspaceId, selectedProjectId),
        monitoringApi.listAlerts(activeWorkspaceId, selectedProjectId),
      ]);
      setOverview(ov);
      setResources(resList);
      setMetrics(met);
      setCollections(colList);
      setRules(rList);
      setAlerts(aList);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load monitoring data.");
    } finally {
      setLoading(false);
    }
  }, [activeWorkspaceId, selectedProjectId, lookback]);

  useEffect(() => {
    void loadMonitoring();
  }, [loadMonitoring]);

  const availableNamespaces = useMemo(() => {
    const set = new Set<string>();
    resources.forEach((r) => {
      if (r.namespace) set.add(r.namespace);
    });
    return Array.from(set).sort();
  }, [resources]);

  const filteredResources = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return resources.filter((r) => {
      if (r.resource_kind !== activeTab) return false;
      if (nsFilter && r.namespace !== nsFilter) return false;
      if (q && !r.name.toLowerCase().includes(q) && !r.namespace.toLowerCase().includes(q)) {
        return false;
      }
      return true;
    });
  }, [resources, activeTab, nsFilter, searchQuery]);

  async function handleInspectResource(resourceId: string) {
    if (!activeWorkspaceId || !selectedProjectId) return;
    try {
      const res = await monitoringApi.getResourceDetail(
        activeWorkspaceId,
        selectedProjectId,
        resourceId
      );
      setDetail(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load resource details.");
    }
  }

  async function handleCreateRule(e: FormEvent) {
    e.preventDefault();
    if (!activeWorkspaceId || !selectedProjectId) return;
    setError(null);
    setNotice(null);
    try {
      await monitoringApi.createAlertRule(activeWorkspaceId, selectedProjectId, {
        name: ruleName,
        condition_type: ruleCond,
        severity: ruleSeverity,
        threshold_value: ruleThreshold ? Number(ruleThreshold) : null,
      });
      setRuleName("");
      setRuleThreshold("");
      setNotice("Alert rule created.");
      await loadMonitoring();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to create alert rule.");
    }
  }

  async function handleDeleteRule(ruleId: string) {
    if (!activeWorkspaceId || !selectedProjectId) return;
    try {
      await monitoringApi.deleteAlertRule(activeWorkspaceId, selectedProjectId, ruleId);
      setNotice("Alert rule deleted.");
      await loadMonitoring();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to delete alert rule.");
    }
  }

  async function handleEvaluateAlerts() {
    if (!activeWorkspaceId || !selectedProjectId) return;
    try {
      const res = await monitoringApi.evaluateAlerts(activeWorkspaceId, selectedProjectId);
      setNotice(
        `Evaluated ${res.evaluated_rules} rule(s): ${res.fired} fired, ${res.resolved} resolved.`
      );
      await loadMonitoring();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to evaluate alerts.");
    }
  }

  if (!activeWorkspace) {
    return (
      <div className="rounded-xl border border-neutral-200 bg-white p-8 text-center text-sm text-neutral-500">
        Select or create a workspace first to view infrastructure monitoring.
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* Header & Controls */}
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold text-neutral-900">Infrastructure Monitoring</h1>
          <p className="text-sm text-neutral-500 mt-1">
            Real-time Kubernetes resource inventory, Prometheus utilization metrics, and rule-based alerts.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <select
            aria-label="Monitoring project"
            value={selectedProjectId}
            onChange={(e) => {
              setSelectedProjectId(e.target.value);
              setDetail(null);
            }}
            className="rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-2 text-sm text-neutral-900"
          >
            {projects.length === 0 ? (
              <option value="">No projects</option>
            ) : (
              projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name} ({p.environment})
                </option>
              ))
            )}
          </select>

          <select
            aria-label="Metric time range"
            value={lookback}
            onChange={(e) => setLookback(Number(e.target.value))}
            className="rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-2 text-sm text-neutral-900"
          >
            <option value={15}>Last 15m</option>
            <option value={60}>Last 1h</option>
            <option value={360}>Last 6h</option>
            <option value={1440}>Last 24h</option>
          </select>

          <button
            type="button"
            onClick={() => loadMonitoring()}
            disabled={loading || !selectedProjectId}
            className="inline-flex items-center gap-1.5 rounded-lg border border-neutral-300 bg-neutral-100 hover:bg-neutral-200 px-3 py-2 text-xs font-medium text-neutral-900 cursor-pointer"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </button>
        </div>
      </div>

      {error && (
        <div className="rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">
          {error}
        </div>
      )}
      {notice && (
        <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800">
          {notice}
        </div>
      )}

      {/* Overview Cards */}
      {overview && (
        <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-3">
          <div className="rounded-xl border border-neutral-200 bg-white p-4">
            <div className="text-[11px] text-neutral-500">Total Resources</div>
            <div className="text-xl font-semibold text-neutral-900 mt-1">{overview.total_resources}</div>
            <div className="text-[11px] text-neutral-500 mt-0.5 capitalize">
              Health: {overview.health_status}
            </div>
          </div>
          <div className="rounded-xl border border-neutral-200 bg-white p-4">
            <div className="text-[11px] text-emerald-700">Healthy</div>
            <div className="text-xl font-semibold text-emerald-700 mt-1">
              {overview.healthy_resources}
            </div>
          </div>
          <div className="rounded-xl border border-neutral-200 bg-white p-4">
            <div className="text-[11px] text-amber-700">Warning</div>
            <div className="text-xl font-semibold text-amber-800 mt-1">
              {overview.warning_resources}
            </div>
          </div>
          <div className="rounded-xl border border-neutral-200 bg-white p-4">
            <div className="text-[11px] text-red-600">Critical</div>
            <div className="text-xl font-semibold text-red-700 mt-1">
              {overview.critical_resources}
            </div>
          </div>
          <div className="rounded-xl border border-neutral-200 bg-white p-4">
            <div className="text-[11px] text-neutral-500">Unavailable</div>
            <div className="text-xl font-semibold text-neutral-700 mt-1">
              {overview.unavailable_resources}
            </div>
          </div>
          <div className="rounded-xl border border-neutral-200 bg-white p-4">
            <div className="text-[11px] text-neutral-500">Last Sync</div>
            <div className="text-xs font-medium text-neutral-900 mt-1.5">
              {overview.last_successful_collection_at
                ? new Date(overview.last_successful_collection_at).toLocaleString()
                : "No sync yet"}
            </div>
            <div className="text-[11px] text-neutral-500 mt-0.5">
              Firing alerts: {overview.firing_alerts}
            </div>
          </div>
        </div>
      )}

      {/* Prometheus Metrics Dashboard */}
      <div className="rounded-xl border border-neutral-200 bg-white p-5 space-y-4">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2 text-sm font-semibold text-neutral-900">
            <Activity className="h-4 w-4 text-red-600" />
            CPU & Memory Utilization (Prometheus)
          </div>
          <span
            className={`text-[11px] px-2 py-0.5 rounded-full border ${
              metrics?.available
                ? "bg-emerald-50 text-emerald-700 border-emerald-200"
                : "bg-neutral-100 text-neutral-500 border-neutral-300"
            }`}
          >
            {metrics?.available ? "Prometheus Connected" : "Prometheus Unavailable"}
          </span>
        </div>

        {metrics?.available ? (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <SparkChart
              title="Cluster CPU Utilization"
              points={metrics.cpu_series}
              latestValue={metrics.latest_cpu_percent}
              strokeColor="#22d3ee"
            />
            <SparkChart
              title="Cluster Memory Utilization"
              points={metrics.memory_series}
              latestValue={metrics.latest_memory_percent}
              strokeColor="#34d399"
            />
          </div>
        ) : (
          <div className="rounded-lg border border-dashed border-neutral-300 bg-neutral-50 p-5 flex items-center gap-3 text-xs text-neutral-500">
            <Cpu className="h-5 w-5 text-neutral-500 shrink-0" />
            <div>
              <div className="text-neutral-800 font-medium">Real Metrics Unavailable</div>
              <div>
                {metrics?.status_reason ??
                  "Configure NEXUS_PROMETHEUS_URL to collect live CPU and memory measurements. Placeholder values are never displayed."}
              </div>
            </div>
          </div>
        )}
      </div>

      {/* Kubernetes Resource Inventory */}
      <div className="rounded-xl border border-neutral-200 bg-white overflow-hidden">
        <div className="px-5 py-4 border-b border-neutral-200 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            {(["node", "pod", "deployment", "service"] as const).map((tab) => (
              <button
                key={tab}
                type="button"
                onClick={() => setActiveTab(tab)}
                className={`px-3 py-1.5 rounded-lg text-xs font-medium capitalize transition-colors cursor-pointer ${
                  activeTab === tab
                    ? "bg-red-50 text-red-600 border border-red-200"
                    : "text-neutral-500 hover:text-neutral-900 border border-transparent"
                }`}
              >
                {tab}s ({resources.filter((r) => r.resource_kind === tab).length})
              </button>
            ))}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <div className="relative">
              <Search className="h-3.5 w-3.5 text-neutral-500 absolute left-2.5 top-2.5" />
              <input
                type="text"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Search resources..."
                className="rounded-lg border border-neutral-300 bg-neutral-50 pl-8 pr-3 py-1.5 text-xs text-neutral-900"
              />
            </div>
            <select
              aria-label="Filter by namespace"
              value={nsFilter}
              onChange={(e) => setNsFilter(e.target.value)}
              className="rounded-lg border border-neutral-300 bg-neutral-50 px-2.5 py-1.5 text-xs text-neutral-900"
            >
              <option value="">All namespaces</option>
              {availableNamespaces.map((ns) => (
                <option key={ns} value={ns}>
                  {ns}
                </option>
              ))}
            </select>
          </div>
        </div>

        {filteredResources.length === 0 ? (
          <div className="p-6 text-sm text-neutral-500">
            No {activeTab}s discovered for the selected filters.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="bg-neutral-50 text-neutral-500 border-b border-neutral-200">
                <tr>
                  <th className="px-4 py-2.5">Name</th>
                  <th className="px-4 py-2.5">Namespace</th>
                  <th className="px-4 py-2.5">Status</th>
                  <th className="px-4 py-2.5">Ready</th>
                  <th className="px-4 py-2.5">Restarts</th>
                  <th className="px-4 py-2.5">Last Updated</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-neutral-200">
                {filteredResources.map((r) => (
                  <tr
                    key={r.id}
                    onClick={() => handleInspectResource(r.id)}
                    className="hover:bg-neutral-100 cursor-pointer"
                  >
                    <td className="px-4 py-2.5 font-medium text-neutral-900">{r.name}</td>
                    <td className="px-4 py-2.5 font-mono text-neutral-500">{r.namespace || "—"}</td>
                    <td className="px-4 py-2.5">
                      <span
                        className={`px-2 py-0.5 rounded-full text-[10px] border ${
                          STATUS_BADGE[r.status] ?? STATUS_BADGE.unavailable
                        }`}
                      >
                        {r.status}
                      </span>
                    </td>
                    <td className="px-4 py-2.5 text-neutral-700">
                      {r.is_ready === null ? "—" : r.is_ready ? "Ready" : "Not Ready"}
                    </td>
                    <td className="px-4 py-2.5 font-mono text-neutral-700">{r.restart_count}</td>
                    <td className="px-4 py-2.5 text-neutral-500">
                      {new Date(r.collected_at).toLocaleString()}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Resource Details Drawer */}
      {detail && (
        <div className="rounded-xl border border-red-300 bg-white p-5 space-y-4">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <Server className="h-4 w-4 text-red-600" />
              <span className="text-sm font-semibold text-neutral-900">
                {detail.resource.resource_kind}: {detail.resource.name}
              </span>
              <span className="text-xs font-mono text-neutral-500">
                {detail.resource.namespace || "cluster-scoped"}
              </span>
            </div>
            <button
              type="button"
              onClick={() => setDetail(null)}
              className="text-neutral-500 hover:text-neutral-900 cursor-pointer"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
          <pre className="rounded-lg border border-neutral-200 bg-neutral-50 p-3 text-[11px] font-mono text-neutral-700 overflow-x-auto">
            {JSON.stringify(detail.resource.details_json, null, 2)}
          </pre>
          {detail.history.length > 0 && (
            <div className="space-y-1.5">
              <div className="text-xs font-medium text-neutral-700">State History</div>
              {detail.history.map((h) => (
                <div key={h.id} className="text-xs flex justify-between text-neutral-500">
                  <span>{h.summary}</span>
                  <span>{new Date(h.recorded_at).toLocaleString()}</span>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Alerts & Rules */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="rounded-xl border border-neutral-200 bg-white p-5 space-y-4">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2 text-sm font-semibold text-neutral-900">
              <Bell className="h-4 w-4 text-amber-700" />
              Alert Rules ({rules.length})
            </div>
            {hasPermission("monitoring.manage") && (
              <button
                type="button"
                onClick={handleEvaluateAlerts}
                className="rounded-lg border border-neutral-300 bg-neutral-100 hover:bg-neutral-200 px-2.5 py-1 text-xs text-neutral-800 cursor-pointer"
              >
                Evaluate Now
              </button>
            )}
          </div>

          {hasPermission("monitoring.manage") && (
            <form onSubmit={handleCreateRule} className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
              <input
                type="text"
                required
                value={ruleName}
                onChange={(e) => setRuleName(e.target.value)}
                placeholder="Rule name"
                className="rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-1.5 text-xs text-neutral-900"
              />
              <select
                value={ruleCond}
                onChange={(e) => setRuleCond(e.target.value as AlertConditionType)}
                className="rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-1.5 text-xs text-neutral-900"
              >
                <option value="pod_not_ready">pod_not_ready</option>
                <option value="deployment_unavailable">deployment_unavailable</option>
                <option value="node_not_ready">node_not_ready</option>
                <option value="excessive_pod_restarts">excessive_pod_restarts</option>
                <option value="high_cpu_utilization">high_cpu_utilization</option>
                <option value="high_memory_utilization">high_memory_utilization</option>
                <option value="collection_failure">collection_failure</option>
              </select>
              <select
                value={ruleSeverity}
                onChange={(e) =>
                  setRuleSeverity(e.target.value as "info" | "warning" | "high" | "critical")
                }
                className="rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-1.5 text-xs text-neutral-900"
              >
                <option value="warning">warning</option>
                <option value="high">high</option>
                <option value="critical">critical</option>
                <option value="info">info</option>
              </select>
              <div className="flex gap-2">
                <input
                  type="number"
                  step="any"
                  value={ruleThreshold}
                  onChange={(e) => setRuleThreshold(e.target.value)}
                  placeholder="Threshold (optional)"
                  className="flex-1 rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-1.5 text-xs text-neutral-900"
                />
                <button
                  type="submit"
                  className="rounded-lg bg-red-600 hover:bg-red-700 px-3 py-1.5 text-xs font-semibold text-neutral-900 inline-flex items-center gap-1 cursor-pointer"
                >
                  <Plus className="h-3.5 w-3.5" />
                  Add
                </button>
              </div>
            </form>
          )}

          <div className="divide-y divide-neutral-200/80">
            {rules.map((r) => (
              <div key={r.id} className="py-2 flex items-center justify-between text-xs">
                <div>
                  <span className="text-neutral-900 font-medium">{r.name}</span>
                  <span className="ml-2 font-mono text-red-600">{r.condition_type}</span>
                </div>
                {hasPermission("monitoring.manage") && (
                  <button
                    type="button"
                    onClick={() => handleDeleteRule(r.id)}
                    className="text-neutral-500 hover:text-red-600 cursor-pointer"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                )}
              </div>
            ))}
          </div>
        </div>

        <div className="rounded-xl border border-neutral-200 bg-white p-5 space-y-4">
          <div className="flex items-center gap-2 text-sm font-semibold text-neutral-900">
            <AlertTriangle className="h-4 w-4 text-red-600" />
            Alert Instances ({alerts.length})
          </div>
          {alerts.length === 0 ? (
            <div className="text-xs text-neutral-500">No active or historical alerts.</div>
          ) : (
            <div className="divide-y divide-neutral-200/80">
              {alerts.map((a) => (
                <div key={a.id} className="py-2.5 space-y-1 text-xs">
                  <div className="flex items-center justify-between">
                    <span className="text-neutral-900 font-medium">{a.condition_summary}</span>
                    <span
                      className={`px-2 py-0.5 rounded-full text-[10px] border ${
                        a.status === "firing"
                          ? "bg-red-50 text-red-700 border-red-200"
                          : "bg-emerald-50 text-emerald-700 border-emerald-200"
                      }`}
                    >
                      {a.status}
                    </span>
                  </div>
                  <div className="text-[11px] text-neutral-500">
                    Severity: {a.severity} • Created: {new Date(a.created_at).toLocaleString()}
                  </div>
                </div>
              ))}
            </div>
          )}

          {collections.length > 0 && (
            <div className="pt-3 border-t border-neutral-200 space-y-1.5">
              <div className="text-xs font-medium text-neutral-700 flex items-center gap-1.5">
                <HardDrive className="h-3.5 w-3.5 text-neutral-500" />
                Recent Collections
              </div>
              {collections.slice(0, 5).map((c) => (
                <div key={c.id} className="text-[11px] flex justify-between text-neutral-500">
                  <span>
                    {c.discovery_status} {c.status_reason ? `— ${c.status_reason}` : ""}
                  </span>
                  <span>{new Date(c.collected_at).toLocaleString()}</span>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
