import {
  Bot,
  CheckCircle2,
  Clock,
  Plus,
  Search,
  ShieldAlert,
  UserCheck,
} from "lucide-react";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useWorkspace } from "../../app/WorkspaceContext";
import {
  ApiError,
  approvalsApi,
  incidentsApi,
  projectApi,
  workspaceApi,
  type ApprovalRequestItem,
  type Incident,
  type IncidentEvidenceBundle,
  type IncidentOverview,
  type IncidentSeverity,
  type IncidentTimelineEvent,
  type Project,
  type WorkspaceMember,
} from "../../lib/api";

const SEVERITY_STYLE: Record<string, string> = {
  critical: "bg-red-50 text-red-800 border-red-300",
  high: "bg-red-50 text-red-700 border-red-200",
  medium: "bg-amber-50 text-amber-800 border-amber-200",
  low: "bg-red-50 text-red-600 border-red-200",
};

export function IncidentsPage() {
  const { activeWorkspace, hasPermission } = useWorkspace();
  const activeWorkspaceId = activeWorkspace?.id ?? "";

  const [projects, setProjects] = useState<Project[]>([]);
  const [selectedProjectId, setSelectedProjectId] = useState<string>("");
  const [members, setMembers] = useState<WorkspaceMember[]>([]);
  const [overview, setOverview] = useState<IncidentOverview | null>(null);
  const [incidents, setIncidents] = useState<Incident[]>([]);
  const [selected, setSelected] = useState<Incident | null>(null);
  const [timeline, setTimeline] = useState<IncidentTimelineEvent[]>([]);
  const [evidence, setEvidence] = useState<IncidentEvidenceBundle | null>(null);
  const [linkedApprovals, setLinkedApprovals] = useState<ApprovalRequestItem[]>([]);

  // Filters
  const [statusFilter, setStatusFilter] = useState("");
  const [severityFilter, setSeverityFilter] = useState("");
  const [searchQuery, setSearchQuery] = useState("");

  // Create form
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [severity, setSeverity] = useState<IncidentSeverity>("medium");
  const [resolutionText, setResolutionText] = useState("");

  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [investigating, setInvestigating] = useState(false);

  useEffect(() => {
    let active = true;
    async function loadBase() {
      if (!activeWorkspaceId) {
        setProjects([]);
        setSelectedProjectId("");
        return;
      }
      try {
        const [pList, mList] = await Promise.all([
          projectApi.list(activeWorkspaceId),
          hasPermission("members.read")
            ? workspaceApi.listMembers(activeWorkspaceId)
            : Promise.resolve([]),
        ]);
        if (!active) return;
        setProjects(pList);
        setMembers(mList);
        setSelectedProjectId((prev) =>
          prev && pList.some((p) => p.id === prev) ? prev : pList[0]?.id ?? ""
        );
      } catch (err) {
        if (active) setError(err instanceof ApiError ? err.message : "Failed to load projects.");
      }
    }
    void loadBase();
    return () => {
      active = false;
    };
  }, [activeWorkspaceId, hasPermission]);

  const loadIncidents = useCallback(async () => {
    if (!activeWorkspaceId || !selectedProjectId) return;
    setError(null);
    try {
      const [ov, listRes] = await Promise.all([
        incidentsApi.getOverview(activeWorkspaceId, selectedProjectId),
        incidentsApi.list(activeWorkspaceId, selectedProjectId, {
          status: statusFilter || undefined,
          severity: severityFilter || undefined,
          q: searchQuery || undefined,
        }),
      ]);
      setOverview(ov);
      setIncidents(listRes.items);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load incidents.");
    }
  }, [activeWorkspaceId, selectedProjectId, statusFilter, severityFilter, searchQuery]);

  useEffect(() => {
    void loadIncidents();
  }, [loadIncidents]);

  const loadSelectedDetails = useCallback(
    async (inc: Incident) => {
      if (!activeWorkspaceId || !selectedProjectId) return;
      setSelected(inc);
      try {
        const [tl, ev, appRes] = await Promise.all([
          incidentsApi.getTimeline(activeWorkspaceId, selectedProjectId, inc.id),
          incidentsApi.getEvidence(activeWorkspaceId, selectedProjectId, inc.id),
          approvalsApi
            .list(activeWorkspaceId, selectedProjectId, { incident_id: inc.id, limit: 20 })
            .catch(() => ({ items: [] as ApprovalRequestItem[] })),
        ]);
        setTimeline(tl);
        setEvidence(ev);
        setLinkedApprovals(appRes.items);
      } catch (err) {
        setError(err instanceof ApiError ? err.message : "Failed to load incident details.");
      }
    },
    [activeWorkspaceId, selectedProjectId]
  );

  async function handleCreate(e: FormEvent) {
    e.preventDefault();
    if (!activeWorkspaceId || !selectedProjectId) return;
    setError(null);
    setNotice(null);
    try {
      const created = await incidentsApi.create(activeWorkspaceId, selectedProjectId, {
        title,
        description,
        severity,
      });
      setTitle("");
      setDescription("");
      setNotice(`Created ${created.incident_key}.`);
      await loadIncidents();
      await loadSelectedDetails(created);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to create incident.");
    }
  }

  async function runAction(fn: () => Promise<Incident>, successMsg: string) {
    setError(null);
    setNotice(null);
    try {
      const updated = await fn();
      setNotice(successMsg);
      await loadIncidents();
      await loadSelectedDetails(updated);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Action failed.");
    }
  }

  async function handleStartAI() {
    if (!activeWorkspaceId || !selectedProjectId || !selected) return;
    setInvestigating(true);
    setError(null);
    setNotice(null);
    try {
      const res = await incidentsApi.startInvestigation(
        activeWorkspaceId,
        selectedProjectId,
        selected.id
      );
      setNotice(`AI investigation finished with status: ${res.investigation.status}.`);
      await loadIncidents();
      await loadSelectedDetails(selected);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "AI investigation failed.");
    } finally {
      setInvestigating(false);
    }
  }

  if (!activeWorkspace) {
    return (
      <div className="rounded-xl border border-neutral-200 bg-white p-8 text-center text-sm text-neutral-500">
        Select or create a workspace first to manage incidents.
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold text-neutral-900 flex items-center gap-2">
            <ShieldAlert className="h-6 w-6 text-red-600" />
            Incident Management
          </h1>
          <p className="text-sm text-neutral-500 mt-1">
            Track alert-correlated and manual incidents with append-only timelines, evidence links, and AI triage.
          </p>
        </div>

        <select
          aria-label="Incidents project"
          value={selectedProjectId}
          onChange={(e) => {
            setSelectedProjectId(e.target.value);
            setSelected(null);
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
        <div className="grid grid-cols-2 md:grid-cols-5 gap-3">
          <div className="rounded-xl border border-neutral-200 bg-white p-4">
            <div className="text-[11px] text-neutral-500">Open</div>
            <div className="text-xl font-semibold text-red-700 mt-1">{overview.open_count}</div>
          </div>
          <div className="rounded-xl border border-neutral-200 bg-white p-4">
            <div className="text-[11px] text-neutral-500">Acknowledged</div>
            <div className="text-xl font-semibold text-amber-800 mt-1">
              {overview.acknowledged_count}
            </div>
          </div>
          <div className="rounded-xl border border-neutral-200 bg-white p-4">
            <div className="text-[11px] text-neutral-500">Investigating</div>
            <div className="text-xl font-semibold text-red-600 mt-1">
              {overview.investigating_count}
            </div>
          </div>
          <div className="rounded-xl border border-neutral-200 bg-white p-4">
            <div className="text-[11px] text-neutral-500">Resolved</div>
            <div className="text-xl font-semibold text-emerald-700 mt-1">
              {overview.resolved_count}
            </div>
          </div>
          <div className="rounded-xl border border-neutral-200 bg-white p-4">
            <div className="text-[11px] text-neutral-500">Critical Open</div>
            <div className="text-xl font-semibold text-red-600 mt-1">
              {overview.critical_open}
            </div>
          </div>
        </div>
      )}

      {/* Manual Incident Form */}
      {hasPermission("incidents.write") && selectedProjectId && (
        <form
          onSubmit={handleCreate}
          className="rounded-xl border border-neutral-200 bg-white p-5 space-y-3"
        >
          <div className="text-sm font-semibold text-neutral-900 flex items-center gap-2">
            <Plus className="h-4 w-4 text-red-600" />
            Create Manual Incident
          </div>
          <div className="grid grid-cols-1 md:grid-cols-4 gap-3">
            <input
              type="text"
              required
              minLength={3}
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="Incident title"
              className="md:col-span-2 rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-2 text-sm text-neutral-900"
            />
            <select
              aria-label="New incident severity"
              value={severity}
              onChange={(e) => setSeverity(e.target.value as IncidentSeverity)}
              className="rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-2 text-sm text-neutral-900"
            >
              <option value="critical">critical</option>
              <option value="high">high</option>
              <option value="medium">medium</option>
              <option value="low">low</option>
            </select>
            <button
              type="submit"
              className="rounded-lg bg-red-600 hover:bg-red-700 px-4 py-2 text-xs font-semibold text-neutral-900 cursor-pointer"
            >
              Open Incident
            </button>
          </div>
          <input
            type="text"
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="Incident description (optional)"
            className="w-full rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-2 text-xs text-neutral-900"
          />
        </form>
      )}

      {/* Incident List & Detail */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="rounded-xl border border-neutral-200 bg-white overflow-hidden">
          <div className="p-3 border-b border-neutral-200 space-y-2">
            <div className="relative">
              <Search className="h-3.5 w-3.5 text-neutral-500 absolute left-2.5 top-2.5" />
              <input
                type="text"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Search incidents..."
                className="w-full rounded-lg border border-neutral-300 bg-neutral-50 pl-8 pr-3 py-1.5 text-xs text-neutral-900"
              />
            </div>
            <div className="flex gap-2">
              <select
                aria-label="Filter by status"
                value={statusFilter}
                onChange={(e) => setStatusFilter(e.target.value)}
                className="flex-1 rounded-lg border border-neutral-300 bg-neutral-50 px-2 py-1 text-xs text-neutral-900"
              >
                <option value="">All statuses</option>
                <option value="open">open</option>
                <option value="acknowledged">acknowledged</option>
                <option value="investigating">investigating</option>
                <option value="resolved">resolved</option>
                <option value="closed">closed</option>
              </select>
              <select
                aria-label="Filter by severity"
                value={severityFilter}
                onChange={(e) => setSeverityFilter(e.target.value)}
                className="flex-1 rounded-lg border border-neutral-300 bg-neutral-50 px-2 py-1 text-xs text-neutral-900"
              >
                <option value="">All severities</option>
                <option value="critical">critical</option>
                <option value="high">high</option>
                <option value="medium">medium</option>
                <option value="low">low</option>
              </select>
            </div>
          </div>

          {incidents.length === 0 ? (
            <div className="p-6 text-center text-xs text-neutral-500">
              No incidents recorded for this project yet.
            </div>
          ) : (
            <div className="divide-y divide-neutral-200/80">
              {incidents.map((inc) => (
                <button
                  key={inc.id}
                  type="button"
                  onClick={() => loadSelectedDetails(inc)}
                  className={`w-full text-left px-4 py-3 hover:bg-neutral-100 space-y-1 cursor-pointer ${
                    selected?.id === inc.id ? "bg-red-50" : ""
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono text-[11px] text-red-600">{inc.incident_key}</span>
                    <span
                      className={`text-[10px] px-2 py-0.5 rounded-full border ${
                        SEVERITY_STYLE[inc.severity] ?? SEVERITY_STYLE.medium
                      }`}
                    >
                      {inc.severity}
                    </span>
                  </div>
                  <div className="text-xs font-medium text-neutral-900 truncate">{inc.title}</div>
                  <div className="text-[11px] text-neutral-500 flex justify-between">
                    <span className="capitalize">{inc.status}</span>
                    <span>{inc.source}</span>
                  </div>
                </button>
              ))}
            </div>
          )}
        </div>

        <div className="lg:col-span-2 rounded-xl border border-neutral-200 bg-white p-5 space-y-4">
          {!selected ? (
            <div className="text-sm text-neutral-500 py-10 text-center">
              Select an incident to inspect its timeline, linked evidence, and AI investigation.
            </div>
          ) : (
            <>
              <div className="flex flex-wrap items-start justify-between gap-3 border-b border-neutral-200 pb-3">
                <div>
                  <div className="flex items-center gap-2">
                    <span className="font-mono text-xs text-red-600">{selected.incident_key}</span>
                    <h2 className="text-base font-semibold text-neutral-900">{selected.title}</h2>
                  </div>
                  {selected.description && (
                    <p className="text-xs text-neutral-700 mt-1">{selected.description}</p>
                  )}
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  {hasPermission("incidents.write") && selected.status === "open" && (
                    <button
                      type="button"
                      onClick={() =>
                        runAction(
                          () =>
                            incidentsApi.acknowledge(
                              activeWorkspaceId,
                              selectedProjectId,
                              selected.id
                            ),
                          "Incident acknowledged."
                        )
                      }
                      className="rounded-lg border border-amber-300 bg-amber-50 px-2.5 py-1 text-xs text-amber-900 cursor-pointer"
                    >
                      Acknowledge
                    </button>
                  )}
                  {hasPermission("ai.investigate") &&
                    selected.status !== "closed" &&
                    selected.status !== "resolved" && (
                      <button
                        type="button"
                        disabled={investigating}
                        onClick={handleStartAI}
                        className="rounded-lg border border-red-300 bg-red-50 px-2.5 py-1 text-xs text-red-700 inline-flex items-center gap-1 cursor-pointer"
                      >
                        <Bot className="h-3.5 w-3.5" />
                        {investigating ? "Investigating..." : "Run AI Investigation"}
                      </button>
                    )}
                  {hasPermission("incidents.close") && selected.status === "resolved" && (
                    <button
                      type="button"
                      onClick={() =>
                        runAction(
                          () =>
                            incidentsApi.close(activeWorkspaceId, selectedProjectId, selected.id),
                          "Incident closed."
                        )
                      }
                      className="rounded-lg border border-neutral-300 bg-neutral-100 px-2.5 py-1 text-xs text-neutral-800 cursor-pointer"
                    >
                      Close
                    </button>
                  )}
                  {hasPermission("incidents.write") && selected.status === "resolved" && (
                    <button
                      type="button"
                      onClick={() =>
                        runAction(
                          () =>
                            incidentsApi.reopen(activeWorkspaceId, selectedProjectId, selected.id),
                          "Incident reopened."
                        )
                      }
                      className="rounded-lg border border-red-200 bg-red-50 px-2.5 py-1 text-xs text-red-800 cursor-pointer"
                    >
                      Reopen
                    </button>
                  )}
                </div>
              </div>

              {/* Assignment & Resolution */}
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                {hasPermission("incidents.assign") && (
                  <div className="flex items-center gap-2">
                    <UserCheck className="h-4 w-4 text-neutral-500 shrink-0" />
                    <select
                      aria-label="Assign incident"
                      value={selected.assigned_to ?? ""}
                      onChange={(e) =>
                        runAction(
                          () =>
                            incidentsApi.assign(
                              activeWorkspaceId,
                              selectedProjectId,
                              selected.id,
                              e.target.value || null
                            ),
                          "Assignment updated."
                        )
                      }
                      className="flex-1 rounded-lg border border-neutral-300 bg-neutral-50 px-2.5 py-1.5 text-xs text-neutral-900"
                    >
                      <option value="">Unassigned</option>
                      {members.map((m) => (
                        <option key={m.user_id} value={m.user_id}>
                          {m.full_name} ({m.role_slug})
                        </option>
                      ))}
                    </select>
                  </div>
                )}

                {hasPermission("incidents.resolve") &&
                  ["open", "acknowledged", "investigating"].includes(selected.status) && (
                    <div className="flex gap-2">
                      <input
                        type="text"
                        value={resolutionText}
                        onChange={(e) => setResolutionText(e.target.value)}
                        placeholder="Resolution summary..."
                        className="flex-1 rounded-lg border border-neutral-300 bg-neutral-50 px-2.5 py-1.5 text-xs text-neutral-900"
                      />
                      <button
                        type="button"
                        disabled={resolutionText.trim().length < 3}
                        onClick={() =>
                          runAction(
                            () =>
                              incidentsApi.resolve(
                                activeWorkspaceId,
                                selectedProjectId,
                                selected.id,
                                resolutionText.trim()
                              ),
                            "Incident resolved."
                          )
                        }
                        className="rounded-lg bg-emerald-50 border border-emerald-200 px-3 py-1.5 text-xs text-emerald-800 inline-flex items-center gap-1 disabled:opacity-40 cursor-pointer"
                      >
                        <CheckCircle2 className="h-3.5 w-3.5" />
                        Resolve
                      </button>
                    </div>
                  )}
              </div>

              {selected.resolution_summary && (
                <div className="rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-xs text-emerald-800">
                  <strong>Resolution:</strong> {selected.resolution_summary}
                </div>
              )}

              {/* Evidence */}
              {evidence && (
                <div className="space-y-2 border-t border-neutral-200 pt-3">
                  <div className="text-xs font-semibold text-neutral-700">
                    Linked Evidence ({evidence.references.length})
                  </div>
                  <div className="text-[11px] text-neutral-500 flex flex-wrap gap-3">
                    <span>Alerts: {evidence.alerts.length}</span>
                    <span>Resources: {evidence.resources.length}</span>
                    <span>Logs: {evidence.logs.length}</span>
                    <span>K8s Events: {evidence.k8s_events.length}</span>
                    <span>AI Investigations: {evidence.investigations.length}</span>
                    <span>Proposals: {evidence.proposals.length}</span>
                    <span>Formal Approvals: {linkedApprovals.length}</span>
                  </div>
                  {linkedApprovals.length > 0 && (
                    <div className="space-y-1.5 pt-2">
                      {linkedApprovals.map((req) => (
                        <div
                          key={req.id}
                          className="text-xs flex items-center justify-between rounded bg-neutral-50 px-3 py-2 border border-neutral-200"
                        >
                          <div className="truncate">
                            <span className="font-mono text-red-600 mr-2">
                              {String(req.proposal_snapshot_json?.proposed_action ?? "Action")}
                            </span>
                            <span className="text-neutral-500">
                              SHA-256: {req.snapshot_sha256.slice(0, 12)}...
                            </span>
                          </div>
                          <span className="capitalize text-xs font-medium text-neutral-800">
                            {req.status}
                          </span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}

              {/* Timeline */}
              <div className="space-y-2 border-t border-neutral-200 pt-3">
                <div className="text-xs font-semibold text-neutral-700 flex items-center gap-1.5">
                  <Clock className="h-3.5 w-3.5 text-red-600" />
                  Append-Only Timeline ({timeline.length})
                </div>
                <div className="space-y-1.5">
                  {timeline.map((ev) => (
                    <div
                      key={ev.id}
                      className="text-xs flex items-center justify-between rounded bg-neutral-50 px-3 py-2 border border-neutral-200"
                    >
                      <div>
                        <span className="font-mono text-[11px] text-red-600 mr-2">
                          {ev.event_type}
                        </span>
                        <span className="text-neutral-800">{ev.summary}</span>
                      </div>
                      <span className="text-[11px] text-neutral-500 shrink-0">
                        {new Date(ev.created_at).toLocaleString()}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
