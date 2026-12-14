import {
  CheckCircle2,
  History,
  Play,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  TerminalSquare,
  XCircle,
} from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { useWorkspace } from "../../app/WorkspaceContext";
import {
  approvalsApi,
  executionsApi,
  projectApi,
  type ActionSpecItem,
  type ApprovalRequestItem,
  type ExecutionAuditEventItem,
  type ExecutionJobItem,
  type ExecutionOverview,
  type Project,
} from "../../lib/api";

const STATUS_STYLE: Record<string, string> = {
  succeeded: "bg-emerald-50 text-emerald-700 border-emerald-200",
  verification_failed: "bg-amber-50 text-amber-800 border-amber-200",
  failed: "bg-red-50 text-red-700 border-red-200",
  timed_out: "bg-red-50 text-red-700 border-red-200",
  cancelled: "bg-neutral-200 text-neutral-700 border-neutral-300",
  running: "bg-red-50 text-red-600 border-red-200",
  pending: "bg-neutral-100 text-neutral-700 border-neutral-300",
};

export function ExecutionsPage() {
  const { activeWorkspace, hasPermission } = useWorkspace();
  const workspaceId = activeWorkspace?.id ?? "";

  const [projects, setProjects] = useState<Project[]>([]);
  const [selectedProjectId, setSelectedProjectId] = useState("");
  const [overview, setOverview] = useState<ExecutionOverview | null>(null);
  const [actions, setActions] = useState<ActionSpecItem[]>([]);
  const [jobs, setJobs] = useState<ExecutionJobItem[]>([]);
  const [approvedRequests, setApprovedRequests] = useState<ApprovalRequestItem[]>([]);
  const [selectedJobId, setSelectedJobId] = useState("");
  const [selectedJob, setSelectedJob] = useState<ExecutionJobItem | null>(null);
  const [auditEvents, setAuditEvents] = useState<ExecutionAuditEventItem[]>([]);
  const [statusFilter, setStatusFilter] = useState("");
  const [loading, setLoading] = useState(false);
  const [runningId, setRunningId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const canRun = hasPermission("executions.run");

  const loadProjects = useCallback(async () => {
    if (!workspaceId) return;
    try {
      const list = await projectApi.list(workspaceId);
      setProjects(list);
      setSelectedProjectId((prev) =>
        prev && list.some((p) => p.id === prev) ? prev : (list[0]?.id ?? "")
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load projects");
    }
  }, [workspaceId]);

  useEffect(() => {
    void loadProjects();
  }, [loadProjects]);

  const loadExecutions = useCallback(async () => {
    if (!workspaceId || !selectedProjectId) {
      setOverview(null);
      setJobs([]);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const [ov, actList, execRes, appRes] = await Promise.all([
        executionsApi.getOverview(workspaceId, selectedProjectId),
        executionsApi.listActions(workspaceId, selectedProjectId),
        executionsApi.list(workspaceId, selectedProjectId, {
          status: statusFilter || undefined,
          limit: 50,
          offset: 0,
        }),
        approvalsApi.list(workspaceId, selectedProjectId, {
          status: "approved",
          limit: 25,
          offset: 0,
        }),
      ]);
      setOverview(ov);
      setActions(actList);
      setJobs(execRes.items);
      setApprovedRequests(appRes.items);
      if (execRes.items.length > 0) {
        setSelectedJobId((prev) =>
          prev && execRes.items.some((j) => j.id === prev) ? prev : execRes.items[0].id
        );
      } else {
        setSelectedJobId("");
        setSelectedJob(null);
        setAuditEvents([]);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load execution data");
    } finally {
      setLoading(false);
    }
  }, [workspaceId, selectedProjectId, statusFilter]);

  useEffect(() => {
    void loadExecutions();
  }, [loadExecutions]);

  const loadJobDetail = useCallback(async () => {
    if (!workspaceId || !selectedProjectId || !selectedJobId) return;
    try {
      const [job, audit] = await Promise.all([
        executionsApi.get(workspaceId, selectedProjectId, selectedJobId),
        executionsApi.getAudit(workspaceId, selectedProjectId, selectedJobId),
      ]);
      setSelectedJob(job);
      setAuditEvents(audit);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load execution details");
    }
  }, [workspaceId, selectedProjectId, selectedJobId]);

  useEffect(() => {
    void loadJobDetail();
  }, [loadJobDetail]);

  async function handleTrigger(approvalId: string) {
    if (!workspaceId || !selectedProjectId) return;
    setRunningId(approvalId);
    setError(null);
    setNotice(null);
    try {
      const job = await executionsApi.trigger(workspaceId, selectedProjectId, {
        approval_request_id: approvalId,
      });
      setNotice(
        `Execution ${job.id.slice(0, 8)} finished with status '${job.status}' (verification: ${job.verification_status}).`
      );
      setSelectedJobId(job.id);
      await loadExecutions();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Execution blocked or failed");
    } finally {
      setRunningId(null);
    }
  }

  const executedApprovalIds = new Set(jobs.map((j) => j.approval_request_id));
  const pendingApproved = approvedRequests.filter((a) => !executedApprovalIds.has(a.id));

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl font-semibold text-neutral-900">Secure Execution Engine</h1>
          <p className="text-sm text-neutral-500 mt-1">
            Allowlisted, approval-verified execution with post-run read-only outcome verification.
          </p>
        </div>

        <div className="flex items-center gap-3">
          <select
            aria-label="Project selector"
            value={selectedProjectId}
            onChange={(e) => setSelectedProjectId(e.target.value)}
            className="rounded-lg border border-neutral-300 bg-white px-3 py-2 text-sm text-neutral-900"
          >
            {projects.length === 0 ? (
              <option value="">No projects available</option>
            ) : (
              projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name} ({p.slug})
                </option>
              ))
            )}
          </select>

          <button
            type="button"
            onClick={() => void loadExecutions()}
            disabled={loading}
            className="inline-flex items-center gap-2 rounded-lg border border-neutral-300 bg-white px-3 py-2 text-xs font-medium text-neutral-800 hover:bg-neutral-100 cursor-pointer"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </button>
        </div>
      </div>

      <div className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-xs text-red-700 flex items-center gap-2.5">
        <ShieldCheck className="h-4 w-4 text-red-600 shrink-0" />
        <span>
          <strong>Execution Boundary:</strong> Only allowlisted actions backed by a valid,
          unexpired, SHA-256-verified formal approval may execute. Local mode uses the safe{" "}
          <code>mock</code> adapter—no real clusters or shell commands are invoked.
        </span>
      </div>

      {error && (
        <div className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">
          {error}
        </div>
      )}
      {notice && (
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800">
          {notice}
        </div>
      )}

      {/* Overview Cards */}
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-5">
        <div className="rounded-xl border border-neutral-200 bg-white p-4">
          <div className="text-xs text-neutral-500">Verified Succeeded</div>
          <div className="mt-1 text-2xl font-semibold text-emerald-700">
            {overview?.succeeded ?? 0}
          </div>
        </div>
        <div className="rounded-xl border border-neutral-200 bg-white p-4">
          <div className="text-xs text-neutral-500">Verification Failed</div>
          <div className="mt-1 text-2xl font-semibold text-amber-800">
            {overview?.verification_failed ?? 0}
          </div>
        </div>
        <div className="rounded-xl border border-neutral-200 bg-white p-4">
          <div className="text-xs text-neutral-500">Failed</div>
          <div className="mt-1 text-2xl font-semibold text-red-700">{overview?.failed ?? 0}</div>
        </div>
        <div className="rounded-xl border border-neutral-200 bg-white p-4">
          <div className="text-xs text-neutral-500">Timed Out</div>
          <div className="mt-1 text-2xl font-semibold text-red-700">
            {overview?.timed_out ?? 0}
          </div>
        </div>
        <div className="rounded-xl border border-neutral-200 bg-white p-4">
          <div className="text-xs text-neutral-500">Total Executions</div>
          <div className="mt-1 text-2xl font-semibold text-neutral-900">{overview?.total ?? 0}</div>
        </div>
      </div>

      {/* Approved Requests Ready for Execution */}
      <div className="rounded-xl border border-neutral-200 bg-white p-5 space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-semibold text-neutral-900 flex items-center gap-2">
            <TerminalSquare className="h-4 w-4 text-red-600" />
            Approved Requests Ready for Execution ({pendingApproved.length})
          </h2>
          {!canRun && (
            <span className="text-xs text-amber-800">
              Requires <code>executions.run</code> permission
            </span>
          )}
        </div>
        {pendingApproved.length === 0 ? (
          <p className="text-xs text-neutral-500">
            No unexecuted approved requests waiting. Approve a proposal in the Approvals Queue
            before triggering execution.
          </p>
        ) : (
          <div className="divide-y divide-neutral-200">
            {pendingApproved.map((req) => (
              <div key={req.id} className="py-3 flex flex-wrap items-center justify-between gap-3">
                <div className="space-y-1">
                  <div className="text-sm font-medium text-neutral-900">
                    {String(req.proposal_snapshot_json?.proposed_action ?? "Action")}
                  </div>
                  <div className="text-xs text-neutral-500">
                    Approval {req.id.slice(0, 8)} • SHA-256 {req.snapshot_sha256.slice(0, 12)}...
                    {!req.hash_verified && (
                      <span className="ml-2 text-red-600">
                        Blocked: Snapshot verification failed
                      </span>
                    )}
                    {req.is_expired && (
                      <span className="ml-2 text-amber-700">Blocked: Approval expired</span>
                    )}
                  </div>
                </div>
                <button
                  type="button"
                  disabled={!canRun || !req.hash_verified || req.is_expired || runningId === req.id}
                  onClick={() => void handleTrigger(req.id)}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-red-700 hover:bg-red-600 disabled:opacity-40 disabled:cursor-not-allowed px-3 py-1.5 text-xs font-semibold text-neutral-900 cursor-pointer"
                >
                  <Play className="h-3.5 w-3.5" />
                  {runningId === req.id ? "Executing..." : "Execute Approved Action"}
                </button>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Filter Bar */}
      <div className="flex flex-wrap items-center gap-2">
        {["", "succeeded", "verification_failed", "failed", "timed_out", "cancelled"].map((st) => (
          <button
            key={st || "all"}
            type="button"
            onClick={() => setStatusFilter(st)}
            className={`rounded-lg px-3 py-1.5 text-xs font-medium border cursor-pointer ${
              statusFilter === st
                ? "bg-red-100 text-red-600 border-red-300"
                : "bg-white text-neutral-500 border-neutral-200 hover:text-neutral-800"
            }`}
          >
            {st ? st.replace("_", " ") : "All"}
          </button>
        ))}
      </div>

      {/* Execution History + Detail */}
      <div className="grid grid-cols-1 gap-6 xl:grid-cols-12">
        <div className="xl:col-span-6 rounded-xl border border-neutral-200 bg-white overflow-hidden">
          <div className="px-4 py-3 border-b border-neutral-200 flex items-center justify-between">
            <h2 className="text-sm font-semibold text-neutral-900">Execution History</h2>
            <span className="text-xs text-neutral-500">{jobs.length} shown</span>
          </div>
          {jobs.length === 0 ? (
            <div className="p-8 text-center text-sm text-neutral-500">
              No execution records yet for this project.
            </div>
          ) : (
            <div className="divide-y divide-neutral-200">
              {jobs.map((job) => (
                <button
                  key={job.id}
                  type="button"
                  onClick={() => setSelectedJobId(job.id)}
                  className={`w-full text-left p-4 transition-colors cursor-pointer ${
                    job.id === selectedJobId ? "bg-neutral-100" : "hover:bg-neutral-100"
                  }`}
                >
                  <div className="flex items-start justify-between gap-3">
                    <div>
                      <div className="text-sm font-mono font-medium text-neutral-900">
                        {job.action_name}
                      </div>
                      <div className="text-xs text-neutral-500 mt-1">
                        Approval {job.approval_request_id.slice(0, 8)} • Adapter: {job.adapter_mode}
                      </div>
                    </div>
                    <div className="flex flex-col items-end gap-1">
                      <span
                        className={`rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${
                          STATUS_STYLE[job.status] ?? STATUS_STYLE.pending
                        }`}
                      >
                        {job.status}
                      </span>
                      <span className="text-[11px] text-neutral-500">
                        Verify: {job.verification_status}
                      </span>
                    </div>
                  </div>
                </button>
              ))}
            </div>
          )}
        </div>

        <div className="xl:col-span-6 space-y-4">
          {!selectedJob ? (
            <div className="rounded-xl border border-neutral-200 bg-white p-8 text-center text-sm text-neutral-500">
              Select an execution record to inspect validated parameters, verification outcome, and
              audit timeline.
            </div>
          ) : (
            <>
              <div className="rounded-xl border border-neutral-200 bg-white p-5 space-y-3">
                <div className="flex items-start justify-between">
                  <div>
                    <div className="text-xs text-neutral-500">Execution {selectedJob.id.slice(0, 8)}</div>
                    <h2 className="text-lg font-mono font-semibold text-neutral-900">
                      {selectedJob.action_name}
                    </h2>
                  </div>
                  <span
                    className={`rounded-full border px-2.5 py-0.5 text-xs font-medium ${
                      STATUS_STYLE[selectedJob.status] ?? STATUS_STYLE.pending
                    }`}
                  >
                    {selectedJob.status}
                  </span>
                </div>

                <div className="flex items-center gap-2 text-xs">
                  {selectedJob.verification_status === "verified" ? (
                    <span className="inline-flex items-center gap-1 text-emerald-700">
                      <CheckCircle2 className="h-4 w-4" />
                      Outcome Verified
                    </span>
                  ) : selectedJob.verification_status === "failed" ? (
                    <span className="inline-flex items-center gap-1 text-amber-800">
                      <ShieldAlert className="h-4 w-4" />
                      Outcome Verification Failed
                    </span>
                  ) : (
                    <span className="inline-flex items-center gap-1 text-red-700">
                      <XCircle className="h-4 w-4" />
                      Verification {selectedJob.verification_status}
                    </span>
                  )}
                </div>

                {selectedJob.result_summary && (
                  <div className="rounded-lg border border-neutral-200 bg-neutral-50 p-3 text-xs text-neutral-800">
                    {selectedJob.result_summary}
                  </div>
                )}
                {selectedJob.error_message && (
                  <div className="rounded-lg border border-red-200 bg-red-50 p-3 text-xs text-red-800">
                    {selectedJob.error_message}
                  </div>
                )}

                <div className="text-xs text-neutral-500">
                  Validated Parameters:
                  <pre className="mt-1 rounded-lg border border-neutral-200 bg-neutral-50 p-2.5 text-neutral-700 overflow-auto">
                    {JSON.stringify(selectedJob.validated_parameters_json, null, 2)}
                  </pre>
                </div>
              </div>

              <div className="rounded-xl border border-neutral-200 bg-white p-5 space-y-2">
                <div className="flex items-center gap-2 text-sm font-semibold text-neutral-900">
                  <History className="h-4 w-4 text-red-600" />
                  Execution Audit Trail
                </div>
                {auditEvents.map((ev) => (
                  <div
                    key={ev.id}
                    className="rounded-lg border border-neutral-200 bg-neutral-900/30 px-3 py-2 text-xs"
                  >
                    <div className="flex items-center justify-between text-neutral-500">
                      <span className="font-mono text-red-600">{ev.event_type}</span>
                      <span>{new Date(ev.created_at).toLocaleString()}</span>
                    </div>
                    <div className="text-neutral-800 mt-1">{ev.summary}</div>
                  </div>
                ))}
              </div>
            </>
          )}

          {/* Allowlisted Registry Reference */}
          <div className="rounded-xl border border-neutral-200 bg-white p-5 space-y-2">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-neutral-500">
              Allowlisted Action Registry ({actions.length})
            </h3>
            <div className="space-y-1.5">
              {actions.map((a) => (
                <div
                  key={a.action_id}
                  className="rounded-lg border border-neutral-200 bg-neutral-50 px-3 py-2 text-xs flex items-center justify-between gap-2"
                >
                  <div>
                    <span className="font-mono text-red-600">{a.action_id}</span>
                    <span className="text-neutral-500 ml-2">{a.resource_type}</span>
                  </div>
                  <span className="text-neutral-500">
                    {a.risk_level} • {a.timeout_seconds}s
                  </span>
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
