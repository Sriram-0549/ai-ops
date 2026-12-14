import {
  AlertTriangle,
  ArrowUpRight,
  CheckCircle2,
  History,
  Link2,
  RefreshCw,
  Rocket,
  RotateCcw,
  ShieldAlert,
} from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useWorkspace } from "../../app/WorkspaceContext";
import {
  deploymentsApi,
  projectApi,
  type DeploymentsOverviewResponse,
  type DeploymentWorkloadItem,
  type Project,
} from "../../lib/api";

export function DeploymentsPage() {
  const { activeWorkspace, hasPermission } = useWorkspace();
  const workspaceId = activeWorkspace?.id ?? "";

  const [projects, setProjects] = useState<Project[]>([]);
  const [selectedProjectId, setSelectedProjectId] = useState("");
  const [overview, setOverview] = useState<DeploymentsOverviewResponse | null>(null);
  const [selectedWorkload, setSelectedWorkload] = useState<DeploymentWorkloadItem | null>(null);
  const [loading, setLoading] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [deployNs, setDeployNs] = useState("default");
  const [deployName, setDeployName] = useState("");
  const [deployImage, setDeployImage] = useState("");
  const [deployTag, setDeployTag] = useState("");
  const [deployRationale, setDeployRationale] = useState(
    "Roll out updated application version via Nexus AI"
  );

  const [rollbackRevision, setRollbackRevision] = useState("");
  const [rollbackRationale, setRollbackRationale] = useState(
    "Rollback deployment to prior healthy revision"
  );

  const canOperate = hasPermission("deployments.operate");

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
      const data = await deploymentsApi.getOverview(workspaceId, selectedProjectId);
      setOverview(data);
      if (data.workloads.length > 0) {
        const first = data.workloads[0];
        setSelectedWorkload(first);
        setDeployNs(first.namespace || "default");
        setDeployName(first.name);
        if (first.image) setDeployImage(first.image);
      } else {
        setSelectedWorkload(null);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load deployments overview");
    } finally {
      setLoading(false);
    }
  }, [workspaceId, selectedProjectId]);

  useEffect(() => {
    void loadOverview();
  }, [loadOverview]);

  function selectWorkload(w: DeploymentWorkloadItem) {
    setSelectedWorkload(w);
    setDeployNs(w.namespace || "default");
    setDeployName(w.name);
    if (w.image) setDeployImage(w.image);
    if (w.tag) setDeployTag(w.tag);
  }

  async function handleProposeDeploy(e: React.FormEvent) {
    e.preventDefault();
    if (!workspaceId || !selectedProjectId) return;
    setSubmitting(true);
    setError(null);
    setNotice(null);
    try {
      const res = await deploymentsApi.proposeDeploy(workspaceId, selectedProjectId, {
        namespace: deployNs.trim(),
        deployment: deployName.trim(),
        image: deployImage.trim(),
        tag: deployTag.trim(),
        rationale: deployRationale.trim(),
      });
      setNotice(
        `${res.governance_note} Approval ID: ${res.approval_request.id.slice(0, 8)}...`
      );
      await loadOverview();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to submit deployment proposal");
    } finally {
      setSubmitting(false);
    }
  }

  async function handleProposeRollback(e: React.FormEvent) {
    e.preventDefault();
    if (!workspaceId || !selectedProjectId || !deployName.trim()) return;
    setSubmitting(true);
    setError(null);
    setNotice(null);
    try {
      const rev = rollbackRevision.trim() ? Number(rollbackRevision.trim()) : null;
      const res = await deploymentsApi.proposeRollback(workspaceId, selectedProjectId, {
        namespace: deployNs.trim(),
        deployment: deployName.trim(),
        revision: rev,
        rationale: rollbackRationale.trim(),
      });
      setNotice(
        `${res.governance_note} Approval ID: ${res.approval_request.id.slice(0, 8)}...`
      );
      await loadOverview();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to submit rollback proposal");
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
            <Rocket className="h-6 w-6 text-red-600" />
            Deployments & Rollbacks
          </h1>
          <p className="text-sm text-neutral-500 mt-1">
            Connection-dependent application rollout, version selection, and rollback governance.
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
            {overview.connection_reason} Connect an infrastructure agent to enable deployment and
            rollback governance for this project.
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
        <div className="rounded-xl border border-red-200 bg-red-50 p-5 flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-start gap-3">
            <ShieldAlert className="h-5 w-5 text-red-600 mt-0.5" />
            <div>
              <h2 className="text-sm font-semibold text-red-800">Connection Revoked</h2>
              <p className="text-sm text-red-700 mt-0.5">{overview.connection_reason}</p>
            </div>
          </div>
          <Link
            to="/connections"
            className="rounded-lg border border-red-300 px-3 py-1.5 text-xs font-medium text-red-800 hover:bg-red-100"
          >
            Manage Connections
          </Link>
        </div>
      )}

      {overview && overview.connection_state === "unavailable" && (
        <div className="rounded-xl border border-amber-300 bg-amber-50 p-5 flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-start gap-3">
            <AlertTriangle className="h-5 w-5 text-amber-700 mt-0.5" />
            <div>
              <h2 className="text-sm font-semibold text-amber-900">Infrastructure Unavailable</h2>
              <p className="text-sm text-amber-800 mt-0.5">{overview.connection_reason}</p>
            </div>
          </div>
          <Link
            to="/connections"
            className="rounded-lg border border-amber-300 px-3 py-1.5 text-xs font-medium text-amber-900 hover:bg-amber-100"
          >
            Inspect Connector
          </Link>
        </div>
      )}

      {overview && overview.connection_state !== "no_connection" && (
        <>
          <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
            <div className="rounded-xl border border-neutral-200 bg-white p-4">
              <div className="text-xs text-neutral-500">Connection Status</div>
              <div className="mt-1 text-base font-semibold text-neutral-900 capitalize">
                {overview.connection_state}
              </div>
              <div className="text-xs text-neutral-500 mt-0.5">
                Provider: <span className="text-red-600">{overview.provider}</span>
              </div>
            </div>
            <div className="rounded-xl border border-neutral-200 bg-white p-4">
              <div className="text-xs text-neutral-500">Discovered Deployments</div>
              <div className="mt-1 text-2xl font-semibold text-neutral-900">
                {overview.workloads.length}
              </div>
            </div>
            <div className="rounded-xl border border-neutral-200 bg-white p-4">
              <div className="text-xs text-neutral-500">Pending Approvals</div>
              <div className="mt-1 text-2xl font-semibold text-amber-800">
                {overview.pending_approvals.length}
              </div>
            </div>
            <div className="rounded-xl border border-neutral-200 bg-white p-4">
              <div className="text-xs text-neutral-500">Operation History</div>
              <div className="mt-1 text-2xl font-semibold text-neutral-900">
                {overview.history.length}
              </div>
            </div>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
            <div className="lg:col-span-2 rounded-xl border border-neutral-200 bg-white p-5">
              <h2 className="text-base font-semibold text-neutral-900 mb-4">Application Deployments</h2>
              {overview.workloads.length === 0 ? (
                <div className="text-sm text-neutral-500 py-6 text-center border border-dashed border-neutral-200 rounded-lg">
                  No deployments discovered yet for this connected project.
                </div>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-sm">
                    <thead className="text-xs uppercase text-neutral-500 border-b border-neutral-200">
                      <tr>
                        <th className="py-2 pr-3">Deployment</th>
                        <th className="py-2 pr-3">Image / Tag</th>
                        <th className="py-2 pr-3">Replicas</th>
                        <th className="py-2 pr-3">Rev</th>
                        <th className="py-2">Status</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-neutral-200">
                      {overview.workloads.map((w) => (
                        <tr
                          key={w.id}
                          onClick={() => selectWorkload(w)}
                          className={`cursor-pointer hover:bg-neutral-100 ${
                            selectedWorkload?.id === w.id ? "bg-red-50" : ""
                          }`}
                        >
                          <td className="py-2.5 pr-3 font-medium text-neutral-900">
                            {w.name}
                            <div className="text-xs text-neutral-500">{w.namespace}</div>
                          </td>
                          <td className="py-2.5 pr-3 text-neutral-700 font-mono text-xs">
                            {w.image ? `${w.image}:${w.tag ?? "latest"}` : "—"}
                          </td>
                          <td className="py-2.5 pr-3 text-neutral-700">
                            {w.ready_replicas ?? 0}/{w.desired_replicas ?? 0}
                          </td>
                          <td className="py-2.5 pr-3 text-neutral-700">{w.revision ?? "—"}</td>
                          <td className="py-2.5">
                            <span className="inline-flex items-center gap-1 rounded-full border border-neutral-300 px-2 py-0.5 text-xs text-neutral-800">
                              {w.status}
                            </span>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>

            <div className="space-y-4">
              <form
                onSubmit={handleProposeDeploy}
                className="rounded-xl border border-neutral-200 bg-white p-5 space-y-3"
              >
                <h2 className="text-base font-semibold text-neutral-900 flex items-center gap-2">
                  <Rocket className="h-4 w-4 text-red-600" />
                  Propose Version Deployment
                </h2>
                {!canOperate && (
                  <p className="text-xs text-amber-800">
                    Missing `deployments.operate` permission.
                  </p>
                )}
                <div className="grid grid-cols-2 gap-2">
                  <input
                    aria-label="Deployment namespace"
                    value={deployNs}
                    onChange={(e) => setDeployNs(e.target.value)}
                    placeholder="Namespace"
                    required
                    disabled={!opsEnabled}
                    className="rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-2 text-sm text-neutral-900 disabled:opacity-50"
                  />
                  <input
                    aria-label="Deployment name"
                    value={deployName}
                    onChange={(e) => setDeployName(e.target.value)}
                    placeholder="Deployment name"
                    required
                    disabled={!opsEnabled}
                    className="rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-2 text-sm text-neutral-900 disabled:opacity-50"
                  />
                </div>
                <input
                  aria-label="Container image"
                  value={deployImage}
                  onChange={(e) => setDeployImage(e.target.value)}
                  placeholder="Image (e.g. ghcr.io/org/app)"
                  required
                  disabled={!opsEnabled}
                  className="w-full rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-2 text-sm text-neutral-900 disabled:opacity-50"
                />
                <input
                  aria-label="Version tag"
                  value={deployTag}
                  onChange={(e) => setDeployTag(e.target.value)}
                  placeholder="Tag (e.g. v1.4.2)"
                  required
                  disabled={!opsEnabled}
                  className="w-full rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-2 text-sm text-neutral-900 disabled:opacity-50"
                />
                <input
                  aria-label="Deployment rationale"
                  value={deployRationale}
                  onChange={(e) => setDeployRationale(e.target.value)}
                  placeholder="Rationale"
                  required
                  disabled={!opsEnabled}
                  className="w-full rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-2 text-sm text-neutral-900 disabled:opacity-50"
                />
                <button
                  type="submit"
                  disabled={!opsEnabled}
                  className="w-full rounded-lg bg-red-600 px-4 py-2 text-sm font-medium text-neutral-900 hover:bg-red-700 disabled:opacity-40"
                >
                  Submit Deployment for Approval
                </button>
              </form>

              <form
                onSubmit={handleProposeRollback}
                className="rounded-xl border border-neutral-200 bg-white p-5 space-y-3"
              >
                <h2 className="text-base font-semibold text-neutral-900 flex items-center gap-2">
                  <RotateCcw className="h-4 w-4 text-amber-700" />
                  Propose Rollback
                </h2>
                <input
                  aria-label="Target revision"
                  value={rollbackRevision}
                  onChange={(e) => setRollbackRevision(e.target.value)}
                  placeholder="Revision (optional, defaults to previous)"
                  disabled={!opsEnabled}
                  className="w-full rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-2 text-sm text-neutral-900 disabled:opacity-50"
                />
                <input
                  aria-label="Rollback rationale"
                  value={rollbackRationale}
                  onChange={(e) => setRollbackRationale(e.target.value)}
                  placeholder="Rollback rationale"
                  required
                  disabled={!opsEnabled}
                  className="w-full rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-2 text-sm text-neutral-900 disabled:opacity-50"
                />
                <button
                  type="submit"
                  disabled={!opsEnabled || !deployName.trim()}
                  className="w-full rounded-lg border border-amber-300 bg-amber-50 px-4 py-2 text-sm font-medium text-amber-900 hover:bg-amber-100 disabled:opacity-40"
                >
                  Submit Rollback for Approval
                </button>
              </form>
            </div>
          </div>

          <div className="rounded-xl border border-neutral-200 bg-white p-5">
            <h2 className="text-base font-semibold text-neutral-900 flex items-center gap-2 mb-4">
              <History className="h-4 w-4 text-red-600" />
              Deployment & Rollback History
            </h2>
            {overview.history.length === 0 ? (
              <div className="text-sm text-neutral-500 py-4">
                No executed deployment or rollback operations recorded yet.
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
                      <th className="py-2 pr-3">Governance Chain</th>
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
                          {String(h.parameters.deployment ?? "")} (
                          {String(h.parameters.namespace ?? "")})
                        </td>
                        <td className="py-2.5 pr-3 text-xs">
                          <span className="rounded border border-neutral-300 px-2 py-0.5 text-neutral-700">
                            {h.adapter_mode === "mock" ? "Mock Adapter" : h.adapter_mode}
                          </span>
                        </td>
                        <td className="py-2.5 pr-3 text-xs">
                          <span className="inline-flex items-center gap-1 text-emerald-700">
                            <CheckCircle2 className="h-3.5 w-3.5" />
                            {h.status} / {h.verification_status}
                          </span>
                        </td>
                        <td className="py-2.5 pr-3 text-xs text-neutral-500 font-mono">
                          req:{h.requested_by?.slice(0, 6) ?? "-"} / app:
                          {h.approved_by?.slice(0, 6) ?? "-"} / exec:
                          {h.executed_by?.slice(0, 6) ?? "-"}
                        </td>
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
