import {
  ChevronLeft,
  ChevronRight,
  Database,
  FileText,
  RefreshCw,
  Search,
  ShieldAlert,
  X,
} from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { useWorkspace } from "../../app/WorkspaceContext";
import {
  ApiError,
  logsApi,
  projectApi,
  type KubernetesEventItem,
  type LogEntry,
  type LogsStatusSummary,
  type Project,
} from "../../lib/api";

const SEVERITY_BADGE: Record<string, string> = {
  DEBUG: "bg-neutral-100 text-neutral-700 border-neutral-300",
  INFO: "bg-red-50 text-red-600 border-red-200",
  WARNING: "bg-amber-50 text-amber-800 border-amber-200",
  ERROR: "bg-red-50 text-red-700 border-red-200",
  CRITICAL: "bg-red-50 text-red-800 border-red-300",
};

const PAGE_SIZE = 25;

export function LogsPage() {
  const { activeWorkspace } = useWorkspace();
  const activeWorkspaceId = activeWorkspace?.id ?? "";

  const [projects, setProjects] = useState<Project[]>([]);
  const [selectedProjectId, setSelectedProjectId] = useState<string>("");
  const [activeTab, setActiveTab] = useState<"logs" | "events">("logs");

  // Filters
  const [severity, setSeverity] = useState<string>("");
  const [namespaceFilter, setNamespaceFilter] = useState<string>("");
  const [resourceFilter, setResourceFilter] = useState<string>("");
  const [searchQuery, setSearchQuery] = useState<string>("");
  const [lookbackMinutes, setLookbackMinutes] = useState<number>(0);
  const [eventType, setEventType] = useState<string>("");
  const [offset, setOffset] = useState<number>(0);

  // Data
  const [logs, setLogs] = useState<LogEntry[]>([]);
  const [logsTotal, setLogsTotal] = useState<number>(0);
  const [events, setEvents] = useState<KubernetesEventItem[]>([]);
  const [eventsTotal, setEventsTotal] = useState<number>(0);
  const [statusSummary, setStatusSummary] = useState<LogsStatusSummary | null>(null);
  const [selectedLog, setSelectedLog] = useState<LogEntry | null>(null);
  const [selectedEvent, setSelectedEvent] = useState<KubernetesEventItem | null>(null);

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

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

  const loadData = useCallback(async () => {
    if (!activeWorkspaceId || !selectedProjectId) return;
    setLoading(true);
    setError(null);
    const startTime =
      lookbackMinutes > 0
        ? new Date(Date.now() - lookbackMinutes * 60 * 1000).toISOString()
        : undefined;

    try {
      const [statusRes, logsRes, eventsRes] = await Promise.all([
        logsApi.getStatus(activeWorkspaceId, selectedProjectId),
        logsApi.searchLogs(activeWorkspaceId, selectedProjectId, {
          severity: severity || undefined,
          start_time: startTime,
          namespace: namespaceFilter || undefined,
          pod: resourceFilter || undefined,
          q: searchQuery || undefined,
          limit: PAGE_SIZE,
          offset: activeTab === "logs" ? offset : 0,
        }),
        logsApi.searchEvents(activeWorkspaceId, selectedProjectId, {
          event_type: eventType || undefined,
          namespace: namespaceFilter || undefined,
          resource_name: resourceFilter || undefined,
          q: searchQuery || undefined,
          limit: PAGE_SIZE,
          offset: activeTab === "events" ? offset : 0,
        }),
      ]);
      setStatusSummary(statusRes);
      setLogs(logsRes.items);
      setLogsTotal(logsRes.total);
      setEvents(eventsRes.items);
      setEventsTotal(eventsRes.total);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load logs and events.");
    } finally {
      setLoading(false);
    }
  }, [
    activeWorkspaceId,
    selectedProjectId,
    severity,
    lookbackMinutes,
    namespaceFilter,
    resourceFilter,
    searchQuery,
    eventType,
    offset,
    activeTab,
  ]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  if (!activeWorkspace) {
    return (
      <div className="rounded-xl border border-neutral-200 bg-white p-8 text-center text-sm text-neutral-500">
        Select or create a workspace first to inspect logs and Kubernetes events.
      </div>
    );
  }

  const currentTotal = activeTab === "logs" ? logsTotal : eventsTotal;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold text-neutral-900">Centralized Logs & Events</h1>
          <p className="text-sm text-neutral-500 mt-1">
            Secret-redacted untrusted application logs and read-only Kubernetes events per project.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <select
            aria-label="Logs project"
            value={selectedProjectId}
            onChange={(e) => {
              setSelectedProjectId(e.target.value);
              setOffset(0);
              setSelectedLog(null);
              setSelectedEvent(null);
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

          <button
            type="button"
            onClick={() => loadData()}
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

      {/* Status Summary & Loki Availability */}
      {statusSummary && (
        <div className="grid grid-cols-1 md:grid-cols-4 gap-3">
          <div className="rounded-xl border border-neutral-200 bg-white p-4">
            <div className="text-[11px] text-neutral-500">Stored Logs</div>
            <div className="text-xl font-semibold text-neutral-900 mt-1">{statusSummary.total_logs}</div>
          </div>
          <div className="rounded-xl border border-neutral-200 bg-white p-4">
            <div className="text-[11px] text-neutral-500">Kubernetes Events</div>
            <div className="text-xl font-semibold text-neutral-900 mt-1">
              {statusSummary.total_events}
            </div>
          </div>
          <div className="rounded-xl border border-neutral-200 bg-white p-4">
            <div className="text-[11px] text-neutral-500">Latest Collection</div>
            <div className="text-xs font-medium text-neutral-900 mt-1.5">
              {statusSummary.latest_collection
                ? `${statusSummary.latest_collection.status} (${new Date(
                    statusSummary.latest_collection.collected_at
                  ).toLocaleTimeString()})`
                : "No batches received"}
            </div>
          </div>
          <div className="rounded-xl border border-neutral-200 bg-white p-4">
            <div className="text-[11px] text-neutral-500 flex items-center gap-1">
              <Database className="h-3 w-3" />
              Loki Provider
            </div>
            <div className="text-xs font-medium text-neutral-800 mt-1.5">
              {statusSummary.loki_available
                ? "Configured"
                : statusSummary.loki_status_reason ?? "Unavailable"}
            </div>
          </div>
        </div>
      )}

      {/* Tabs & Filters */}
      <div className="rounded-xl border border-neutral-200 bg-white overflow-hidden">
        <div className="px-5 py-4 border-b border-neutral-200 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => {
                setActiveTab("logs");
                setOffset(0);
              }}
              className={`px-3 py-1.5 rounded-lg text-xs font-medium cursor-pointer ${
                activeTab === "logs"
                  ? "bg-red-50 text-red-600 border border-red-200"
                  : "text-neutral-500 hover:text-neutral-900 border border-transparent"
              }`}
            >
              Logs ({logsTotal})
            </button>
            <button
              type="button"
              onClick={() => {
                setActiveTab("events");
                setOffset(0);
              }}
              className={`px-3 py-1.5 rounded-lg text-xs font-medium cursor-pointer ${
                activeTab === "events"
                  ? "bg-red-50 text-red-600 border border-red-200"
                  : "text-neutral-500 hover:text-neutral-900 border border-transparent"
              }`}
            >
              Kubernetes Events ({eventsTotal})
            </button>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <div className="relative">
              <Search className="h-3.5 w-3.5 text-neutral-500 absolute left-2.5 top-2.5" />
              <input
                type="text"
                value={searchQuery}
                onChange={(e) => {
                  setSearchQuery(e.target.value);
                  setOffset(0);
                }}
                placeholder="Search message..."
                className="rounded-lg border border-neutral-300 bg-neutral-50 pl-8 pr-3 py-1.5 text-xs text-neutral-900"
              />
            </div>

            {activeTab === "logs" ? (
              <>
                <select
                  aria-label="Filter by severity"
                  value={severity}
                  onChange={(e) => {
                    setSeverity(e.target.value);
                    setOffset(0);
                  }}
                  className="rounded-lg border border-neutral-300 bg-neutral-50 px-2.5 py-1.5 text-xs text-neutral-900"
                >
                  <option value="">All severities</option>
                  <option value="DEBUG">DEBUG</option>
                  <option value="INFO">INFO</option>
                  <option value="WARNING">WARNING</option>
                  <option value="ERROR">ERROR</option>
                  <option value="CRITICAL">CRITICAL</option>
                </select>

                <select
                  aria-label="Filter by time range"
                  value={lookbackMinutes}
                  onChange={(e) => {
                    setLookbackMinutes(Number(e.target.value));
                    setOffset(0);
                  }}
                  className="rounded-lg border border-neutral-300 bg-neutral-50 px-2.5 py-1.5 text-xs text-neutral-900"
                >
                  <option value={0}>All time</option>
                  <option value={15}>Last 15m</option>
                  <option value={60}>Last 1h</option>
                  <option value={360}>Last 6h</option>
                  <option value={1440}>Last 24h</option>
                </select>
              </>
            ) : (
              <select
                aria-label="Filter by event type"
                value={eventType}
                onChange={(e) => {
                  setEventType(e.target.value);
                  setOffset(0);
                }}
                className="rounded-lg border border-neutral-300 bg-neutral-50 px-2.5 py-1.5 text-xs text-neutral-900"
              >
                <option value="">All event types</option>
                <option value="Normal">Normal</option>
                <option value="Warning">Warning</option>
              </select>
            )}

            <input
              type="text"
              value={namespaceFilter}
              onChange={(e) => {
                setNamespaceFilter(e.target.value);
                setOffset(0);
              }}
              placeholder="Namespace"
              className="w-28 rounded-lg border border-neutral-300 bg-neutral-50 px-2.5 py-1.5 text-xs font-mono text-neutral-900"
            />
            <input
              type="text"
              value={resourceFilter}
              onChange={(e) => {
                setResourceFilter(e.target.value);
                setOffset(0);
              }}
              placeholder="Pod / Resource"
              className="w-32 rounded-lg border border-neutral-300 bg-neutral-50 px-2.5 py-1.5 text-xs font-mono text-neutral-900"
            />
          </div>
        </div>

        {activeTab === "logs" ? (
          logs.length === 0 ? (
            <div className="p-8 text-center text-sm text-neutral-500">
              No logs have been received for this project matching the current filters.
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="bg-neutral-50 text-neutral-500 border-b border-neutral-200">
                  <tr>
                    <th className="px-4 py-2.5">Timestamp</th>
                    <th className="px-4 py-2.5">Severity</th>
                    <th className="px-4 py-2.5">Source</th>
                    <th className="px-4 py-2.5">Namespace</th>
                    <th className="px-4 py-2.5">Resource</th>
                    <th className="px-4 py-2.5">Message</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-neutral-200">
                  {logs.map((log) => (
                    <tr
                      key={log.id}
                      onClick={() => setSelectedLog(log)}
                      className="hover:bg-neutral-100 cursor-pointer"
                    >
                      <td className="px-4 py-2.5 text-neutral-500 whitespace-nowrap font-mono">
                        {new Date(log.timestamp).toLocaleString()}
                      </td>
                      <td className="px-4 py-2.5">
                        <span
                          className={`px-2 py-0.5 rounded-full text-[10px] border ${
                            SEVERITY_BADGE[log.severity] ?? SEVERITY_BADGE.INFO
                          }`}
                        >
                          {log.severity}
                        </span>
                      </td>
                      <td className="px-4 py-2.5 text-neutral-700">{log.source}</td>
                      <td className="px-4 py-2.5 font-mono text-neutral-500">
                        {log.namespace || "—"}
                      </td>
                      <td className="px-4 py-2.5 font-mono text-neutral-700">
                        {log.pod_name || log.resource_name || "—"}
                      </td>
                      <td className="px-4 py-2.5 text-neutral-800 max-w-md truncate font-mono">
                        {log.message}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )
        ) : events.length === 0 ? (
          <div className="p-8 text-center text-sm text-neutral-500">
            No Kubernetes events have been received for this project matching the current filters.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="bg-neutral-50 text-neutral-500 border-b border-neutral-200">
                <tr>
                  <th className="px-4 py-2.5">Last Observed</th>
                  <th className="px-4 py-2.5">Type</th>
                  <th className="px-4 py-2.5">Reason</th>
                  <th className="px-4 py-2.5">Namespace</th>
                  <th className="px-4 py-2.5">Involved Object</th>
                  <th className="px-4 py-2.5">Count</th>
                  <th className="px-4 py-2.5">Message</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-neutral-200">
                {events.map((ev) => (
                  <tr
                    key={ev.id}
                    onClick={() => setSelectedEvent(ev)}
                    className="hover:bg-neutral-100 cursor-pointer"
                  >
                    <td className="px-4 py-2.5 text-neutral-500 whitespace-nowrap font-mono">
                      {new Date(ev.last_observed_at).toLocaleString()}
                    </td>
                    <td className="px-4 py-2.5">
                      <span
                        className={`px-2 py-0.5 rounded-full text-[10px] border ${
                          ev.event_type === "Warning"
                            ? "bg-amber-50 text-amber-800 border-amber-200"
                            : "bg-emerald-50 text-emerald-700 border-emerald-200"
                        }`}
                      >
                        {ev.event_type}
                      </span>
                    </td>
                    <td className="px-4 py-2.5 font-medium text-neutral-900">{ev.reason}</td>
                    <td className="px-4 py-2.5 font-mono text-neutral-500">
                      {ev.namespace || "—"}
                    </td>
                    <td className="px-4 py-2.5 font-mono text-neutral-700">
                      {ev.involved_kind}/{ev.involved_name}
                    </td>
                    <td className="px-4 py-2.5 font-mono text-neutral-700">{ev.count}</td>
                    <td className="px-4 py-2.5 text-neutral-800 max-w-md truncate">{ev.message}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {/* Pagination */}
        <div className="px-5 py-3 border-t border-neutral-200 flex items-center justify-between text-xs text-neutral-500">
          <span>
            Showing {currentTotal === 0 ? 0 : offset + 1}–
            {Math.min(offset + PAGE_SIZE, currentTotal)} of {currentTotal}
          </span>
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={offset === 0}
              onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
              className="rounded border border-neutral-300 px-2 py-1 disabled:opacity-40 cursor-pointer"
            >
              <ChevronLeft className="h-3.5 w-3.5" />
            </button>
            <button
              type="button"
              disabled={offset + PAGE_SIZE >= currentTotal}
              onClick={() => setOffset(offset + PAGE_SIZE)}
              className="rounded border border-neutral-300 px-2 py-1 disabled:opacity-40 cursor-pointer"
            >
              <ChevronRight className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
      </div>

      {/* Log Detail Panel */}
      {selectedLog && (
        <div className="rounded-xl border border-red-300 bg-white p-5 space-y-3">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2 text-sm font-semibold text-neutral-900">
              <FileText className="h-4 w-4 text-red-600" />
              Log Entry Detail
              {selectedLog.is_untrusted && (
                <span className="text-[10px] px-2 py-0.5 rounded bg-amber-50 text-amber-800 border border-amber-200">
                  Untrusted Telemetry (Sanitized)
                </span>
              )}
            </div>
            <button
              type="button"
              onClick={() => setSelectedLog(null)}
              className="text-neutral-500 hover:text-neutral-900 cursor-pointer"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
          <div className="text-xs text-neutral-500 flex flex-wrap gap-4 font-mono">
            <span>Correlation ID: {selectedLog.correlation_id ?? "—"}</span>
            <span>Container: {selectedLog.container_name ?? "—"}</span>
            <span>Pod: {selectedLog.pod_name ?? "—"}</span>
          </div>
          <pre className="rounded-lg border border-neutral-200 bg-neutral-50 p-3 text-xs font-mono text-neutral-800 whitespace-pre-wrap">
            {selectedLog.message}
          </pre>
        </div>
      )}

      {/* Event Detail Panel */}
      {selectedEvent && (
        <div className="rounded-xl border border-amber-300 bg-white p-5 space-y-3">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2 text-sm font-semibold text-neutral-900">
              <ShieldAlert className="h-4 w-4 text-amber-700" />
              Kubernetes Event: {selectedEvent.reason}
            </div>
            <button
              type="button"
              onClick={() => setSelectedEvent(null)}
              className="text-neutral-500 hover:text-neutral-900 cursor-pointer"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
          <div className="text-xs text-neutral-500 flex flex-wrap gap-4 font-mono">
            <span>
              Resource: {selectedEvent.involved_kind}/{selectedEvent.involved_name}
            </span>
            <span>Source: {selectedEvent.source_component ?? "—"}</span>
            <span>Count: {selectedEvent.count}</span>
          </div>
          <pre className="rounded-lg border border-neutral-200 bg-neutral-50 p-3 text-xs font-mono text-neutral-800 whitespace-pre-wrap">
            {selectedEvent.message}
          </pre>
        </div>
      )}
    </div>
  );
}
