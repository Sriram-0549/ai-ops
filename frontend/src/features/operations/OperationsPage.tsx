import {
  AlertTriangle,
  ArrowUpRight,
  History,
  Link2,
  RefreshCw,
  RotateCw,
  Scaling,
  ShieldAlert,
} from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useWorkspace } from "../../app/WorkspaceContext";
import {
  operationsApi,
  projectApi,
  type OperationalWorkloadItem,
  type OperationsOverviewResponse,
  type Project,
} from "../../lib/api";

export function OperationsPage() {
  const { activeWorkspace, hasPermission } = useWorkspace();
  const workspaceId = activeWorkspace?.id ?? "";

  const [projects, setProjects] = useState<Project[]>([]);
  const [selectedProjectId, setSelectedProjectId] = useState("");
  const [overview, setOverview] = useState<OperationsOverviewResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [targetNs, setTargetNs] = useState("default");
  const [targetName, setTargetName] = useState("");
  const [desiredReplicas, setDesiredReplicas] = useState("2");
  const [rationale, setRationale] = useState("Adjust workload capacity via Nexus AI governance");

  const canOperate = hasPermission("operations.operate");

  const loadProjects = useCallback(async () => {
    if (!workspaceId) return;
    try {
      const list = await projectApi.list(workspaceId);
      const safeList = Array.isArray(list) ? list : [];
      setProjects(safeList);
      setSelectedProjectId((prev) =>
        prev && safeList.some((p) => p.id === prev) ? prev : (safeList[0]?.id ?? "")
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load projects");
    }
  }, [workspaceId]);

  useEffect(() => {
    void loadProjects();
  }, [loadProjects]);

  const loadOverview = useCallback(async () => {
    if (!workspaceId || !selectedProjectId) {
      setOverview(null);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const data = await operationsApi.getOverview(workspaceId, selectedProjectId);
      setOverview(data);
      if (data.workloads.length > 0) {
        const first = data.workloads[0];
        setTargetNs(first.namespace || "default");
        setTargetName(first.name);
        if (first.desired_replicas !== null) {
          setDesiredReplicas(String(first.desired_replicas));
        }
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load operations overview");
    } finally {
      setLoading(false);
    }
  }, [workspaceId, selectedProjectId]);

  useEffect(() => {
    void loadOverview();
  }, [loadOverview]);

  async function submitScale(ns: string, name: string, replicas: number, reason: string) {
    if (!workspaceId || !selectedProjectId) return;
    setSubmitting(true);
    setError(null);
    setNotice(null);
    try {
      const res = await operationsApi.proposeScale(workspaceId, selectedProjectId, {
        namespace: ns,
        deployment: name,
        replicas,
        rationale: reason,
      });
      setNotice(
        `${res.governance_note} Approval ID: ${res.approval_request.id.slice(0, 8)}...`
      );
      await loadOverview();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to submit scale proposal");
    } finally {
      setSubmitting(false);
    }
  }

  async function submitRestart(w: OperationalWorkloadItem) {
    if (!workspaceId || !selectedProjectId) return;
    setSubmitting(true);
    setError(null);
    setNotice(null);
    try {
      const res = await operationsApi.proposeRestart(workspaceId, selectedProjectId, {
        resource_kind: w.resource_kind.toLowerCase() === "container" ? "Container" : "Deployment",
        namespace: w.namespace || "default",
        name: w.name,
        rationale: `Restart ${w.name} via Nexus AI Operations`,
      });
      setNotice(
        `${res.governance_note} Approval ID: ${res.approval_request.id.slice(0, 8)}...`
      );
      await loadOverview();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to submit restart proposal");
    } finally {
      setSubmitting(false);
    }
  }

  const isReady = overview?.connection_state === "ready";
  const opsEnabled = isReady && canOperate && !submitting;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold text-neutral-900 flex items-center gap-2.5">
            <Scaling className="h-6 w-6 text-red-600" />
            Scaling & Operations
          </h1>
          <p className="text-sm text-neutral-500 mt-1">
            Connection-dependent replica scaling, workload restarts, and operational history.
          </p>
        </div>
        <div className="flex items-center gap-3">
          <select
            aria-label="Select project"
            value={selectedProjectId}
            onChange={(e) => setSelectedProjectId(e.target.value)}
            className="rounded-lg border border-neutral-300 bg-white px-3 py-2 text-sm text-neutral-900 focus:border-red-600 focus:outline-none"
          >
            {projects.length === 0 && <option value="">No projects</option>}
            {projects.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name} ({p.environment})
              </option>
            ))}
          </select>
          <button
            type="button"
            onClick={() => void loadOverview()}
            disabled={loading}
            className="inline-flex items-center gap-2 rounded-lg border border-neutral-300 bg-white px-3 py-2 text-sm text-neutral-800 hover:bg-neutral-100 disabled:opacity-50"
          >
            <RefreshCw className={`h-4 w-4 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </button>
        </div>
      </div>

      {error && (
        <div className="rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-800">
          {error}
        </div>
      )}
      {notice && (
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-4 text-sm text-emerald-800 flex items-center justify-between gap-3">
          <span>{notice}</span>
          <Link
            to="/approvals"
            className="inline-flex items-center gap-1 font-medium text-emerald-700 underline"
          >
            Review in Approvals <ArrowUpRight className="h-3.5 w-3.5" />
          </Link>
        </div>
      )}

      {overview && overview.connection_state === "no_connection" && (
        <div className="rounded-xl border border-neutral-200 bg-white p-8 text-center space-y-3">
          <Link2 className="h-10 w-10 text-red-600 mx-auto" />
          <h2 className="text-lg font-medium text-neutral-900">No Application Connected</h2>
          <p className="text-sm text-neutral-500 max-w-lg mx-auto">
            {overview.connection_reason} Connect an infrastructure agent to enable scaling and
            workload operations for this project.
          </p>
          <div>
            <Link
              to="/connections"
              className="inline-flex items-center gap-2 rounded-lg bg-red-600 px-4 py-2 text-sm font-medium text-neutral-900 hover:bg-red-700"
            >
              <Link2 className="h-4 w-4" />
              Connect Application
            </Link>
          </div>
        </div>
      )}

      {overview && overview.connection_state === "revoked" && (
        <div className="rounded-xl border border-red-200 bg-red-50 p-5 flex items-start gap-3">
          <ShieldAlert className="h-5 w-5 text-red-600 mt-0.5" />
          <div>
            <h2 className="text-sm font-semibold text-red-800">Connection Revoked</h2>
            <p className="text-sm text-red-700 mt-0.5">{overview.connection_reason}</p>
          </div>
        </div>
      )}

      {overview && overview.connection_state === "unavailable" && (
        <div className="rounded-xl border border-amber-300 bg-amber-50 p-5 flex items-start gap-3">
          <AlertTriangle className="h-5 w-5 text-amber-700 mt-0.5" />
          <div>
            <h2 className="text-sm font-semibold text-amber-900">Infrastructure Unavailable</h2>
            <p className="text-sm text-amber-800 mt-0.5">{overview.connection_reason}</p>
          </div>
        </div>
      )}

      {overview && overview.connection_state !== "no_connection" && (
        <>
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
            <div className="lg:col-span-2 rounded-xl border border-neutral-200 bg-white p-5">
              <h2 className="text-base font-semibold text-neutral-900 mb-4">Workloads & Replicas</h2>
              {overview.workloads.length === 0 ? (
                <div className="text-sm text-neutral-500 py-6 text-center border border-dashed border-neutral-200 rounded-lg">
                  No workloads discovered yet for this connected project.
                </div>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-sm">
                    <thead className="text-xs uppercase text-neutral-500 border-b border-neutral-200">
                      <tr>
                        <th className="py-2 pr-3">Workload</th>
                        <th className="py-2 pr-3">Current / Desired</th>
                        <th className="py-2 pr-3">Status</th>
                        <th className="py-2">Actions</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-neutral-200">
                      {overview.workloads.map((w) => {
                        const desired = w.desired_replicas ?? 1;
                        return (
                          <tr key={w.id}>
                            <td className="py-2.5 pr-3 font-medium text-neutral-900">
                              {w.name}
                              <div className="text-xs text-neutral-500">
                                {w.resource_kind} · {w.namespace || "default"}
                              </div>
                            </td>
                            <td className="py-2.5 pr-3 text-neutral-700">
                              {w.current_replicas ?? w.ready_replicas ?? 0} /{" "}
                              {w.desired_replicas ?? "—"}
                            </td>
                            <td className="py-2.5 pr-3 text-xs text-neutral-700">{w.status}</td>
                            <td className="py-2.5 flex flex-wrap gap-1.5">
                              {w.resource_kind.toLowerCase() === "deployment" && (
                                <>
                                  <button
                                    type="button"
                                    disabled={!opsEnabled || desired >= 50}
                                    onClick={() =>
                                      void submitScale(
                                        w.namespace || "default",
                                        w.name,
                                        desired + 1,
                                        `Scale up ${w.name} to ${desired + 1} replicas`
                                      )
                                    }
                                    className="rounded border border-neutral-300 px-2 py-1 text-xs text-neutral-800 hover:bg-neutral-100 disabled:opacity-40"
                                  >
                                    Scale +1
                                  </button>
                                  <button
                                    type="button"
                                    disabled={!opsEnabled || desired <= 0}
                                    onClick={() =>
                                      void submitScale(
                                        w.namespace || "default",
                                        w.name,
                                        Math.max(0, desired - 1),
                                        `Scale down ${w.name} to ${Math.max(0, desired - 1)} replicas`
                                      )
                                    }
                                    className="rounded border border-neutral-300 px-2 py-1 text-xs text-neutral-800 hover:bg-neutral-100 disabled:opacity-40"
                                  >
                                    Scale -1
                                  </button>
                                </>
                              )}
                              <button
                                type="button"
                                disabled={!opsEnabled}
                                onClick={() => void submitRestart(w)}
                                className="inline-flex items-center gap-1 rounded border border-red-300 bg-red-50 px-2 py-1 text-xs text-red-700 hover:bg-red-100 disabled:opacity-40"
                              >
                                <RotateCw className="h-3 w-3" /> Restart
                              </button>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </div>

            <form
              onSubmit={(e) => {
                e.preventDefault();
                void submitScale(
                  targetNs.trim(),
                  targetName.trim(),
                  Number(desiredReplicas),
                  rationale.trim()
                );
              }}
              className="rounded-xl border border-neutral-200 bg-white p-5 space-y-3"
            >
              <h2 className="text-base font-semibold text-neutral-900">Propose Custom Scale</h2>
              {!canOperate && (
                <p className="text-xs text-amber-800">Missing `operations.operate` permission.</p>
              )}
              <input
                aria-label="Scale namespace"
                value={targetNs}
                onChange={(e) => setTargetNs(e.target.value)}
                placeholder="Namespace"
                required
                disabled={!opsEnabled}
                className="w-full rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-2 text-sm text-neutral-900 disabled:opacity-50"
              />
              <input
                aria-label="Scale deployment"
                value={targetName}
                onChange={(e) => setTargetName(e.target.value)}
                placeholder="Deployment name"
                required
                disabled={!opsEnabled}
                className="w-full rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-2 text-sm text-neutral-900 disabled:opacity-50"
              />
              <input
                aria-label="Desired replicas"
                type="number"
                min={0}
                max={50}
                value={desiredReplicas}
                onChange={(e) => setDesiredReplicas(e.target.value)}
                required
                disabled={!opsEnabled}
                className="w-full rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-2 text-sm text-neutral-900 disabled:opacity-50"
              />
              <input
                aria-label="Scale rationale"
                value={rationale}
                onChange={(e) => setRationale(e.target.value)}
                required
                disabled={!opsEnabled}
                className="w-full rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-2 text-sm text-neutral-900 disabled:opacity-50"
              />
              <button
                type="submit"
                disabled={!opsEnabled}
                className="w-full rounded-lg bg-red-600 px-4 py-2 text-sm font-medium text-neutral-900 hover:bg-red-700 disabled:opacity-40"
              >
                Submit Scale for Approval
              </button>
            </form>
          </div>

          <div className="rounded-xl border border-neutral-200 bg-white p-5">
            <h2 className="text-base font-semibold text-neutral-900 flex items-center gap-2 mb-4">
              <History className="h-4 w-4 text-red-600" />
              Operational History
            </h2>
            {overview.history.length === 0 ? (
              <div className="text-sm text-neutral-500 py-4">
                No executed scaling or restart operations recorded yet.
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead className="text-xs uppercase text-neutral-500 border-b border-neutral-200">
                    <tr>
                      <th className="py-2 pr-3">Action</th>
                      <th className="py-2 pr-3">Target</th>
                      <th className="py-2 pr-3">Adapter</th>
                      <th className="py-2 pr-3">Status</th>
                      <th className="py-2">Summary</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-neutral-200">
                    {overview.history.map((h) => (
                      <tr key={h.execution_job_id}>
                        <td className="py-2.5 pr-3 font-mono text-xs text-red-600">
                          {h.action_name}
                        </td>
                        <td className="py-2.5 pr-3 text-xs text-neutral-700">
                          {String(h.parameters.deployment ?? h.parameters.container_name ?? "")}
                        </td>
                        <td className="py-2.5 pr-3 text-xs">
                          <span className="rounded border border-neutral-300 px-2 py-0.5 text-neutral-700">
                            {h.adapter_mode === "mock" ? "Mock Adapter" : h.adapter_mode}
                          </span>
                        </td>
                        <td className="py-2.5 pr-3 text-xs text-neutral-800">{h.status}</td>
                        <td className="py-2.5 text-xs text-neutral-700">
                          {h.error_message ?? h.result_summary ?? "—"}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </>
      )}
    </div>
  );
}
