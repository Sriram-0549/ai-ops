import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  FileCheck2,
  History,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  XCircle,
} from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { useAuth } from "../../app/AuthContext";
import { useWorkspace } from "../../app/WorkspaceContext";
import {
  approvalsApi,
  projectApi,
  workspaceApi,
  type ApprovalHistoryEventItem,
  type ApprovalOverview,
  type ApprovalRequestItem,
  type ApprovalSnapshotResponse,
  type Project,
  type WorkspaceMember,
} from "../../lib/api";

const STATUS_BADGE: Record<string, string> = {
  pending: "bg-amber-50 text-amber-800 border-amber-200",
  approved: "bg-emerald-50 text-emerald-700 border-emerald-200",
  rejected: "bg-red-50 text-red-700 border-red-200",
  expired: "bg-neutral-100 text-neutral-700 border-neutral-300",
  cancelled: "bg-neutral-200 text-neutral-500 border-neutral-300",
};

export function ApprovalsPage() {
  const { user } = useAuth();
  const { activeWorkspace, hasPermission } = useWorkspace();
  const workspaceId = activeWorkspace?.id ?? "";

  const [projects, setProjects] = useState<Project[]>([]);
  const [selectedProjectId, setSelectedProjectId] = useState<string>("");
  const [members, setMembers] = useState<WorkspaceMember[]>([]);
  const [overview, setOverview] = useState<ApprovalOverview | null>(null);
  const [requests, setRequests] = useState<ApprovalRequestItem[]>([]);
  const [statusFilter, setStatusFilter] = useState<string>("");
  const [selectedId, setSelectedId] = useState<string>("");
  const [selectedRequest, setSelectedRequest] = useState<ApprovalRequestItem | null>(null);
  const [snapshotInfo, setSnapshotInfo] = useState<ApprovalSnapshotResponse | null>(null);
  const [history, setHistory] = useState<ApprovalHistoryEventItem[]>([]);
  const [decisionComment, setDecisionComment] = useState<string>("");
  const [loading, setLoading] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const loadWorkspaceContext = useCallback(async () => {
    if (!workspaceId) return;
    setError(null);
    try {
      const [projList, memberList] = await Promise.all([
        projectApi.list(workspaceId),
        workspaceApi.listMembers(workspaceId),
      ]);
      setProjects(projList);
      setMembers(memberList);
      setSelectedProjectId((prev) =>
        prev && projList.some((p) => p.id === prev) ? prev : (projList[0]?.id ?? "")
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load workspace projects");
    }
  }, [workspaceId]);

  useEffect(() => {
    void loadWorkspaceContext();
  }, [loadWorkspaceContext]);

  const loadApprovals = useCallback(async () => {
    if (!workspaceId || !selectedProjectId) {
      setOverview(null);
      setRequests([]);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const [ov, listRes] = await Promise.all([
        approvalsApi.getOverview(workspaceId, selectedProjectId),
        approvalsApi.list(workspaceId, selectedProjectId, {
          status: statusFilter || undefined,
          limit: 50,
          offset: 0,
        }),
      ]);
      setOverview(ov);
      setRequests(listRes.items);
      if (listRes.items.length > 0) {
        setSelectedId((prev) =>
          prev && listRes.items.some((item) => item.id === prev) ? prev : listRes.items[0].id
        );
      } else {
        setSelectedId("");
        setSelectedRequest(null);
        setSnapshotInfo(null);
        setHistory([]);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load approval requests");
    } finally {
      setLoading(false);
    }
  }, [workspaceId, selectedProjectId, statusFilter]);

  useEffect(() => {
    void loadApprovals();
  }, [loadApprovals]);

  const loadSelectedDetails = useCallback(async () => {
    if (!workspaceId || !selectedProjectId || !selectedId) return;
    try {
      const [req, snap, hist] = await Promise.all([
        approvalsApi.get(workspaceId, selectedProjectId, selectedId),
        approvalsApi.getSnapshot(workspaceId, selectedProjectId, selectedId),
        approvalsApi.getHistory(workspaceId, selectedProjectId, selectedId),
      ]);
      setSelectedRequest(req);
      setSnapshotInfo(snap);
      setHistory(hist);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load approval details");
    }
  }, [workspaceId, selectedProjectId, selectedId]);

  useEffect(() => {
    void loadSelectedDetails();
  }, [loadSelectedDetails]);

  const resolveUserLabel = (userId: string) => {
    const m = members.find((mem) => mem.user_id === userId);
    return m ? `${m.full_name} (${m.email})` : userId.slice(0, 8);
  };

  const canDecideByRole = hasPermission("approvals.decide");
  const isSelfRequester = Boolean(selectedRequest && user && selectedRequest.requested_by === user.id);
  const isPending = selectedRequest?.status === "pending" && !selectedRequest?.is_expired;
  const hashValid = snapshotInfo ? snapshotInfo.hash_verified : (selectedRequest?.hash_verified ?? true);
  const canSubmitDecision = Boolean(
    selectedRequest && isPending && !isSelfRequester && canDecideByRole && hashValid && !submitting
  );

  async function handleDecision(choice: "approve" | "reject") {
    if (!workspaceId || !selectedProjectId || !selectedRequest) return;
    setSubmitting(true);
    setError(null);
    setNotice(null);
    try {
      if (choice === "approve") {
        await approvalsApi.approve(workspaceId, selectedProjectId, selectedRequest.id, decisionComment);
        setNotice("Approval recorded. Governance authorization only — no action was executed.");
      } else {
        await approvalsApi.reject(workspaceId, selectedProjectId, selectedRequest.id, decisionComment);
        setNotice("Rejection recorded in immutable approval history.");
      }
      setDecisionComment("");
      await Promise.all([loadApprovals(), loadSelectedDetails()]);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to record decision");
    } finally {
      setSubmitting(false);
    }
  }

  async function handleCancel() {
    if (!workspaceId || !selectedProjectId || !selectedRequest) return;
    setSubmitting(true);
    setError(null);
    setNotice(null);
    try {
      await approvalsApi.cancel(workspaceId, selectedProjectId, selectedRequest.id, decisionComment);
      setDecisionComment("");
      setNotice("Approval request cancelled.");
      await Promise.all([loadApprovals(), loadSelectedDetails()]);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to cancel approval request");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl font-semibold text-neutral-900">Human Approval Queue</h1>
          <p className="text-sm text-neutral-500 mt-1">
            Formal separation-of-duties governance with immutable SHA-256 proposal snapshots.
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
            onClick={() => void loadApprovals()}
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
          <strong>Governance Boundary:</strong> Approving a request authorizes the exact immutable
          snapshot at the governance layer only. No infrastructure-changing actions are executed.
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
          <div className="text-xs text-neutral-500">Pending</div>
          <div className="mt-1 text-2xl font-semibold text-amber-800">{overview?.pending ?? 0}</div>
        </div>
        <div className="rounded-xl border border-neutral-200 bg-white p-4">
          <div className="text-xs text-neutral-500">Approved</div>
          <div className="mt-1 text-2xl font-semibold text-emerald-700">{overview?.approved ?? 0}</div>
        </div>
        <div className="rounded-xl border border-neutral-200 bg-white p-4">
          <div className="text-xs text-neutral-500">Rejected</div>
          <div className="mt-1 text-2xl font-semibold text-red-700">{overview?.rejected ?? 0}</div>
        </div>
        <div className="rounded-xl border border-neutral-200 bg-white p-4">
          <div className="text-xs text-neutral-500">Expired</div>
          <div className="mt-1 text-2xl font-semibold text-neutral-700">{overview?.expired ?? 0}</div>
        </div>
        <div className="rounded-xl border border-neutral-200 bg-white p-4">
          <div className="text-xs text-neutral-500">Total Requests</div>
          <div className="mt-1 text-2xl font-semibold text-neutral-900">{overview?.total ?? 0}</div>
        </div>
      </div>

      {/* Filter Bar */}
      <div className="flex flex-wrap items-center gap-2">
        {["", "pending", "approved", "rejected", "expired", "cancelled"].map((st) => (
          <button
            key={st || "all"}
            type="button"
            onClick={() => setStatusFilter(st)}
            className={`rounded-lg px-3 py-1.5 text-xs font-medium border cursor-pointer transition-colors ${
              statusFilter === st
                ? "bg-red-100 text-red-600 border-red-300"
                : "bg-white text-neutral-500 border-neutral-200 hover:text-neutral-800"
            }`}
          >
            {st ? st.charAt(0).toUpperCase() + st.slice(1) : "All"}
          </button>
        ))}
      </div>

      <div className="grid grid-cols-1 gap-6 xl:grid-cols-12">
        {/* Approval Table */}
        <div className="xl:col-span-6 rounded-xl border border-neutral-200 bg-white overflow-hidden">
          <div className="px-4 py-3 border-b border-neutral-200 flex items-center justify-between">
            <h2 className="text-sm font-semibold text-neutral-900">Approval Requests</h2>
            <span className="text-xs text-neutral-500">{requests.length} shown</span>
          </div>

          {requests.length === 0 ? (
            <div className="p-8 text-center text-sm text-neutral-500">
              No approval requests found for this project. Submit a remediation proposal from the
              AI Agent or Incidents page to create one.
            </div>
          ) : (
            <div className="divide-y divide-neutral-200">
              {requests.map((req) => {
                const actionTitle = String(
                  req.proposal_snapshot_json?.proposed_action ?? "Remediation Action"
                );
                const isSelected = req.id === selectedId;
                return (
                  <button
                    key={req.id}
                    type="button"
                    onClick={() => setSelectedId(req.id)}
                    className={`w-full text-left p-4 transition-colors cursor-pointer ${
                      isSelected ? "bg-neutral-100" : "hover:bg-neutral-100"
                    }`}
                  >
                    <div className="flex items-start justify-between gap-3">
                      <div className="min-w-0">
                        <div className="text-sm font-medium text-neutral-900 truncate">{actionTitle}</div>
                        <div className="text-xs text-neutral-500 mt-1 truncate">
                          Requested by {resolveUserLabel(req.requested_by)}
                        </div>
                        <div className="flex flex-wrap items-center gap-3 mt-2 text-[11px] text-neutral-500">
                          <span className="inline-flex items-center gap-1">
                            <Clock className="h-3 w-3" />
                            Expires {new Date(req.expires_at).toLocaleString()}
                          </span>
                          {req.incident_id && (
                            <span className="text-red-600">
                              Incident {req.incident_id.slice(0, 8)}
                            </span>
                          )}
                        </div>
                      </div>
                      <div className="flex flex-col items-end gap-1.5 shrink-0">
                        <span
                          className={`rounded-full border px-2.5 py-0.5 text-[11px] font-medium capitalize ${
                            STATUS_BADGE[req.status] ?? STATUS_BADGE.pending
                          }`}
                        >
                          {req.status}
                        </span>
                        {!req.hash_verified && (
                          <span className="text-[11px] text-red-600 font-medium">
                            Hash Mismatch
                          </span>
                        )}
                      </div>
                    </div>
                  </button>
                );
              })}
            </div>
          )}
        </div>

        {/* Approval Detail & Decision Panel */}
        <div className="xl:col-span-6 space-y-4">
          {!selectedRequest ? (
            <div className="rounded-xl border border-neutral-200 bg-white p-8 text-center text-sm text-neutral-500">
              Select an approval request to inspect its immutable snapshot and record a decision.
            </div>
          ) : (
            <>
              <div className="rounded-xl border border-neutral-200 bg-white p-5 space-y-4">
                <div className="flex items-start justify-between gap-4">
                  <div>
                    <div className="text-xs uppercase tracking-wider text-neutral-500">
                      Approval Request {selectedRequest.id.slice(0, 8)}
                    </div>
                    <h2 className="text-lg font-semibold text-neutral-900 mt-1">
                      {String(selectedRequest.proposal_snapshot_json?.proposed_action ?? "Action")}
                    </h2>
                    <p className="text-xs text-neutral-500 mt-1">
                      {String(selectedRequest.proposal_snapshot_json?.problem_summary ?? "")}
                    </p>
                  </div>
                  <span
                    className={`rounded-full border px-2.5 py-0.5 text-xs font-medium capitalize ${
                      STATUS_BADGE[selectedRequest.status] ?? STATUS_BADGE.pending
                    }`}
                  >
                    {selectedRequest.status}
                  </span>
                </div>

                {/* Governance Warnings */}
                {!hashValid && (
                  <div className="rounded-lg border border-red-200 bg-red-50 p-3 text-xs text-red-800 flex items-start gap-2">
                    <ShieldAlert className="h-4 w-4 text-red-600 shrink-0 mt-0.5" />
                    <span>
                      {snapshotInfo?.verification_error ??
                        "Snapshot SHA-256 verification failed. Approval is blocked."}
                    </span>
                  </div>
                )}

                {isSelfRequester && isPending && (
                  <div className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-xs text-amber-900 flex items-start gap-2">
                    <AlertTriangle className="h-4 w-4 text-amber-700 shrink-0 mt-0.5" />
                    <span>
                      Separation of duties: you are the original requester and cannot approve or
                      reject your own request. Another authorized reviewer must decide.
                    </span>
                  </div>
                )}

                {!canDecideByRole && isPending && !isSelfRequester && (
                  <div className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-xs text-amber-900 flex items-start gap-2">
                    <AlertTriangle className="h-4 w-4 text-amber-700 shrink-0 mt-0.5" />
                    <span>
                      You lack the <code className="text-amber-900">approvals.decide</code>{" "}
                      permission required to approve or reject requests.
                    </span>
                  </div>
                )}

                {(selectedRequest.is_expired || selectedRequest.status === "expired") && (
                  <div className="rounded-lg border border-neutral-300 bg-neutral-100 p-3 text-xs text-neutral-700">
                    This approval request has expired and can no longer be approved or rejected.
                  </div>
                )}

                {selectedRequest.status !== "pending" && selectedRequest.status !== "expired" && (
                  <div className="rounded-lg border border-neutral-300 bg-neutral-100 p-3 text-xs text-neutral-700">
                    This request is already <strong>{selectedRequest.status}</strong>.
                  </div>
                )}

                {/* Decision Controls */}
                <div className="space-y-3 pt-2 border-t border-neutral-200">
                  <label className="block text-xs font-medium text-neutral-700">
                    Decision Comment / Cancellation Reason
                    <textarea
                      value={decisionComment}
                      onChange={(e) => setDecisionComment(e.target.value)}
                      rows={2}
                      placeholder="Document governance rationale..."
                      className="mt-1.5 w-full rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-2 text-sm text-neutral-900"
                    />
                  </label>

                  <div className="flex flex-wrap items-center gap-2.5">
                    <button
                      type="button"
                      disabled={!canSubmitDecision}
                      onClick={() => void handleDecision("approve")}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 disabled:opacity-40 disabled:cursor-not-allowed px-3.5 py-2 text-xs font-semibold text-white cursor-pointer"
                    >
                      <CheckCircle2 className="h-3.5 w-3.5" />
                      Approve
                    </button>

                    <button
                      type="button"
                      disabled={!canSubmitDecision}
                      onClick={() => void handleDecision("reject")}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-red-600 hover:bg-red-600 disabled:opacity-40 disabled:cursor-not-allowed px-3.5 py-2 text-xs font-semibold text-white cursor-pointer"
                    >
                      <XCircle className="h-3.5 w-3.5" />
                      Reject
                    </button>

                    {isPending && (isSelfRequester || canDecideByRole) && (
                      <button
                        type="button"
                        disabled={submitting}
                        onClick={() => void handleCancel()}
                        className="inline-flex items-center gap-1.5 rounded-lg border border-neutral-300 bg-neutral-100 hover:bg-neutral-200 px-3.5 py-2 text-xs font-medium text-neutral-800 cursor-pointer"
                      >
                        Cancel Request
                      </button>
                    )}
                  </div>
                </div>
              </div>

              {/* Immutable Snapshot Viewer */}
              <div className="rounded-xl border border-neutral-200 bg-white p-5 space-y-3">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2 text-sm font-semibold text-neutral-900">
                    <FileCheck2 className="h-4 w-4 text-red-600" />
                    Immutable Proposal Snapshot
                  </div>
                  <span
                    className={`text-xs font-medium ${
                      hashValid ? "text-emerald-700" : "text-red-600"
                    }`}
                  >
                    {hashValid ? "SHA-256 Verified" : "Verification Failed"}
                  </span>
                </div>
                <div className="text-[11px] font-mono text-neutral-500 break-all bg-neutral-50 border border-neutral-200 rounded-lg px-3 py-2">
                  SHA-256: {selectedRequest.snapshot_sha256}
                </div>
                <pre className="max-h-60 overflow-auto rounded-lg border border-neutral-200 bg-neutral-50 p-3 text-xs text-neutral-700">
                  {JSON.stringify(selectedRequest.proposal_snapshot_json, null, 2)}
                </pre>
              </div>

              {/* History */}
              <div className="rounded-xl border border-neutral-200 bg-white p-5 space-y-3">
                <div className="flex items-center gap-2 text-sm font-semibold text-neutral-900">
                  <History className="h-4 w-4 text-red-600" />
                  Approval History
                </div>
                {history.length === 0 ? (
                  <p className="text-xs text-neutral-500">No history events recorded.</p>
                ) : (
                  <div className="space-y-2">
                    {history.map((ev) => (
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
                )}
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
