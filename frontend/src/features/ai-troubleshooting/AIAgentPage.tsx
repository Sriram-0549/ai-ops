import {
  AlertCircle,
  Bot,
  CheckCircle2,
  ClipboardList,
  HelpCircle,
  Send,
  ShieldAlert,
  Sparkles,
  Wrench,
} from "lucide-react";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useWorkspace } from "../../app/WorkspaceContext";
import {
  aiAgentApi,
  ApiError,
  approvalsApi,
  projectApi,
  type AIInvestigation,
  type AIInvestigationDetail,
  type AIProviderStatus,
  type Project,
  type RemediationProposal,
} from "../../lib/api";

const SUGGESTED_QUESTIONS = [
  "Why is my application unavailable?",
  "Which pods are restarting or failing readiness checks?",
  "Are there any active alerts or recent ERROR logs?",
  "Summarize recent deployment and infrastructure health issues.",
];

export function AIAgentPage() {
  const { activeWorkspace, hasPermission } = useWorkspace();
  const activeWorkspaceId = activeWorkspace?.id ?? "";

  const [projects, setProjects] = useState<Project[]>([]);
  const [selectedProjectId, setSelectedProjectId] = useState<string>("");
  const [aiStatus, setAiStatus] = useState<AIProviderStatus | null>(null);
  const [investigations, setInvestigations] = useState<AIInvestigation[]>([]);
  const [activeDetail, setActiveDetail] = useState<AIInvestigationDetail | null>(null);
  const [proposals, setProposals] = useState<RemediationProposal[]>([]);

  const [prompt, setPrompt] = useState("");
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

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

  const loadAIData = useCallback(async () => {
    if (!activeWorkspaceId || !selectedProjectId) return;
    try {
      const [statusRes, invRes, propRes] = await Promise.all([
        aiAgentApi.getStatus(activeWorkspaceId, selectedProjectId),
        aiAgentApi.listInvestigations(activeWorkspaceId, selectedProjectId),
        hasPermission("approvals.read")
          ? aiAgentApi.listProposals(activeWorkspaceId, selectedProjectId)
          : Promise.resolve({ items: [], total: 0 }),
      ]);
      setAiStatus(statusRes);
      setInvestigations(invRes.items);
      setProposals(propRes.items);
      if (invRes.items.length > 0 && !activeDetail) {
        const detail = await aiAgentApi.getInvestigationDetail(
          activeWorkspaceId,
          selectedProjectId,
          invRes.items[0].id
        );
        setActiveDetail(detail);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load AI Agent data.");
    }
  }, [activeWorkspaceId, selectedProjectId, hasPermission, activeDetail]);

  useEffect(() => {
    void loadAIData();
  }, [loadAIData]);

  async function handleRunInvestigation(e: FormEvent) {
    e.preventDefault();
    if (!activeWorkspaceId || !selectedProjectId || !prompt.trim()) return;
    setError(null);
    setNotice(null);
    setRunning(true);
    try {
      const detail = await aiAgentApi.startInvestigation(
        activeWorkspaceId,
        selectedProjectId,
        prompt.trim()
      );
      setActiveDetail(detail);
      setPrompt("");
      await loadAIData();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Investigation failed.");
    } finally {
      setRunning(false);
    }
  }

  async function handleSelectInvestigation(id: string) {
    if (!activeWorkspaceId || !selectedProjectId) return;
    try {
      const detail = await aiAgentApi.getInvestigationDetail(
        activeWorkspaceId,
        selectedProjectId,
        id
      );
      setActiveDetail(detail);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load investigation.");
    }
  }

  async function handleSubmitFormalApproval(proposalId: string) {
    if (!activeWorkspaceId || !selectedProjectId) return;
    setError(null);
    setNotice(null);
    try {
      const req = await approvalsApi.create(activeWorkspaceId, selectedProjectId, {
        proposal_id: proposalId,
        request_reason: "Submitted from AI DevOps Agent for formal human approval.",
      });
      setNotice(
        `Submitted formal approval request ${req.id.slice(0, 8)} (SHA-256 ${req.snapshot_sha256.slice(0, 12)}...).`
      );
      await loadAIData();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to submit formal approval.");
    }
  }

  if (!activeWorkspace) {
    return (
      <div className="rounded-xl border border-neutral-200 bg-white p-8 text-center text-sm text-neutral-500">
        Select or create a workspace first to run AI DevOps investigations.
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold text-neutral-900 flex items-center gap-2">
            <Bot className="h-6 w-6 text-red-600" />
            AI DevOps Agent
          </h1>
          <p className="text-sm text-neutral-500 mt-1">
            Read-only, evidence-based root-cause investigation with prompt-injection fencing and human-gated proposals.
          </p>
        </div>

        <select
          aria-label="AI target project"
          value={selectedProjectId}
          onChange={(e) => {
            setSelectedProjectId(e.target.value);
            setActiveDetail(null);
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

      {/* AI Provider Status */}
      <div
        className={`rounded-xl border px-4 py-3 text-xs flex flex-wrap items-center justify-between gap-2 ${
          aiStatus?.available
            ? "border-emerald-200 bg-emerald-50 text-emerald-800"
            : "border-amber-300 bg-amber-50 text-amber-900"
        }`}
      >
        <div className="flex items-center gap-2">
          <Sparkles className="h-4 w-4 shrink-0" />
          {aiStatus?.available ? (
            <span>
              AI Provider Ready: <strong>{aiStatus.provider}</strong> ({aiStatus.model})
            </span>
          ) : (
            <span>
              <strong>AI Provider Unavailable:</strong>{" "}
              {aiStatus?.status_reason ??
                "No AI provider is configured. Investigations will not fabricate AI findings."}
            </span>
          )}
        </div>
        <span className="font-mono text-[11px] opacity-80">Read-Only Tools Only</span>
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

      {/* Investigation Prompt */}
      {hasPermission("ai.investigate") && selectedProjectId && (
        <form
          onSubmit={handleRunInvestigation}
          className="rounded-xl border border-neutral-200 bg-white p-5 space-y-3"
        >
          <label className="block text-xs font-medium text-neutral-700">
            Describe the incident or ask a DevOps investigation question
          </label>
          <div className="flex gap-2">
            <input
              type="text"
              required
              minLength={5}
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              placeholder="e.g. Why is my application unavailable?"
              className="flex-1 rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-2 text-sm text-neutral-900 focus:border-red-600 focus:outline-none"
            />
            <button
              type="submit"
              disabled={running}
              className="inline-flex items-center gap-1.5 rounded-lg bg-red-600 hover:bg-red-700 disabled:opacity-50 px-4 py-2 text-xs font-semibold text-neutral-900 cursor-pointer"
            >
              <Send className="h-3.5 w-3.5" />
              {running ? "Investigating..." : "Investigate"}
            </button>
          </div>
          <div className="flex flex-wrap gap-2 pt-1">
            {SUGGESTED_QUESTIONS.map((q) => (
              <button
                key={q}
                type="button"
                onClick={() => setPrompt(q)}
                className="text-[11px] rounded-full border border-neutral-300 bg-neutral-50 hover:bg-neutral-100 px-3 py-1 text-neutral-700 cursor-pointer"
              >
                {q}
              </button>
            ))}
          </div>
        </form>
      )}

      {/* Active Investigation Detail + History */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="rounded-xl border border-neutral-200 bg-white overflow-hidden">
          <div className="px-4 py-3 border-b border-neutral-200 text-xs font-semibold text-neutral-900">
            Investigation History ({investigations.length})
          </div>
          {investigations.length === 0 ? (
            <div className="p-4 text-xs text-neutral-500">No investigations run yet.</div>
          ) : (
            <div className="divide-y divide-neutral-200/80">
              {investigations.map((inv) => (
                <button
                  key={inv.id}
                  type="button"
                  onClick={() => handleSelectInvestigation(inv.id)}
                  className={`w-full text-left px-4 py-3 hover:bg-neutral-100 space-y-1 cursor-pointer ${
                    activeDetail?.investigation.id === inv.id ? "bg-red-50" : ""
                  }`}
                >
                  <div className="text-xs font-medium text-neutral-900 truncate">{inv.user_request}</div>
                  <div className="flex items-center justify-between text-[11px] text-neutral-500">
                    <span className="capitalize">{inv.status}</span>
                    <span>{new Date(inv.created_at).toLocaleTimeString()}</span>
                  </div>
                </button>
              ))}
            </div>
          )}
        </div>

        <div className="lg:col-span-2 rounded-xl border border-neutral-200 bg-white p-5 space-y-4">
          {!activeDetail ? (
            <div className="text-sm text-neutral-500 py-8 text-center">
              Run an investigation or select one from history to inspect findings and tool evidence.
            </div>
          ) : (
            <>
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-neutral-200 pb-3">
                <div>
                  <div className="text-sm font-semibold text-neutral-900">
                    {activeDetail.investigation.user_request}
                  </div>
                  <div className="text-xs text-neutral-500 mt-0.5">
                    Status: <span className="text-red-600">{activeDetail.investigation.status}</span>{" "}
                    • Classification: {activeDetail.investigation.classification}
                    {activeDetail.investigation.confidence_level && (
                      <> • Confidence: {activeDetail.investigation.confidence_level}</>
                    )}
                  </div>
                </div>
              </div>

              {activeDetail.investigation.error_message && (
                <div className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900 flex items-center gap-2">
                  <AlertCircle className="h-4 w-4 shrink-0" />
                  <span>{activeDetail.investigation.error_message}</span>
                </div>
              )}

              {activeDetail.investigation.incident_summary && (
                <div className="space-y-1">
                  <div className="text-xs font-semibold text-neutral-700">Incident Summary</div>
                  <p className="text-xs text-neutral-800 leading-relaxed">
                    {activeDetail.investigation.incident_summary}
                  </p>
                </div>
              )}

              {activeDetail.investigation.observations_json.length > 0 && (
                <div className="space-y-1">
                  <div className="text-xs font-semibold text-emerald-700 flex items-center gap-1.5">
                    <CheckCircle2 className="h-3.5 w-3.5" />
                    Confirmed Observations
                  </div>
                  <ul className="list-disc list-inside text-xs text-neutral-700 space-y-1">
                    {activeDetail.investigation.observations_json.map((o, idx) => (
                      <li key={idx}>{o}</li>
                    ))}
                  </ul>
                </div>
              )}

              {activeDetail.findings.filter((f) => f.finding_type === "root_cause").length > 0 && (
                <div className="space-y-2">
                  <div className="text-xs font-semibold text-red-700 flex items-center gap-1.5">
                    <ShieldAlert className="h-3.5 w-3.5" />
                    Probable Root Causes
                  </div>
                  {activeDetail.findings
                    .filter((f) => f.finding_type === "root_cause")
                    .map((rc) => (
                      <div
                        key={rc.id}
                        className="rounded-lg border border-neutral-200 bg-neutral-900/30 p-3 space-y-1 text-xs"
                      >
                        <div className="font-medium text-neutral-900">{rc.title}</div>
                        <div className="text-neutral-700">{rc.description}</div>
                        {rc.evidence_refs_json.length > 0 && (
                          <div className="text-[11px] font-mono text-red-600">
                            Evidence: {rc.evidence_refs_json.join(", ")}
                          </div>
                        )}
                      </div>
                    ))}
                </div>
              )}

              {activeDetail.investigation.hypotheses_json.length > 0 && (
                <div className="space-y-1">
                  <div className="text-xs font-semibold text-amber-800 flex items-center gap-1.5">
                    <HelpCircle className="h-3.5 w-3.5" />
                    Unverified Hypotheses
                  </div>
                  <ul className="list-disc list-inside text-xs text-neutral-700 space-y-1">
                    {activeDetail.investigation.hypotheses_json.map((h, idx) => (
                      <li key={idx}>{h}</li>
                    ))}
                  </ul>
                </div>
              )}

              {activeDetail.investigation.missing_evidence_json.length > 0 && (
                <div className="space-y-1">
                  <div className="text-xs font-semibold text-neutral-500">Missing Evidence</div>
                  <ul className="list-disc list-inside text-xs text-neutral-500 space-y-1">
                    {activeDetail.investigation.missing_evidence_json.map((m, idx) => (
                      <li key={idx}>{m}</li>
                    ))}
                  </ul>
                </div>
              )}

              {activeDetail.investigation.confidence_explanation && (
                <div className="text-xs text-neutral-500 border-t border-neutral-200 pt-2">
                  <strong>Confidence Explanation:</strong>{" "}
                  {activeDetail.investigation.confidence_explanation}
                </div>
              )}

              {activeDetail.tool_calls.length > 0 && (
                <div className="space-y-1.5 border-t border-neutral-200 pt-3">
                  <div className="text-xs font-semibold text-neutral-700 flex items-center gap-1.5">
                    <Wrench className="h-3.5 w-3.5 text-red-600" />
                    Read-Only Tool Evidence ({activeDetail.tool_calls.length})
                  </div>
                  <div className="space-y-1">
                    {activeDetail.tool_calls.map((tc) => (
                      <div
                        key={tc.id}
                        className="text-[11px] flex items-center justify-between rounded bg-neutral-50 px-2.5 py-1.5 border border-neutral-200"
                      >
                        <span className="font-mono text-red-600">{tc.tool_name}</span>
                        <span className="text-neutral-700 truncate mx-2">{tc.evidence_summary}</span>
                        <span className="text-neutral-500 shrink-0">
                          {tc.status} • {tc.duration_ms}ms
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </>
          )}
        </div>
      </div>

      {/* Remediation Proposals (Human Approval Only) */}
      <div className="rounded-xl border border-neutral-200 bg-white p-5 space-y-4">
        <div className="flex items-center justify-between">
          <div className="text-sm font-semibold text-neutral-900 flex items-center gap-2">
            <ClipboardList className="h-4 w-4 text-amber-700" />
            Remediation Proposals ({proposals.length})
          </div>
          <span className="text-[11px] text-neutral-500">
            Approval records governance sign-off only (does not execute actions)
          </span>
        </div>

        {proposals.length === 0 ? (
          <div className="text-xs text-neutral-500">No remediation proposals created yet.</div>
        ) : (
          <div className="divide-y divide-neutral-200/80">
            {proposals.map((p) => (
              <div key={p.id} className="py-3 flex flex-wrap items-center justify-between gap-3">
                <div className="space-y-1">
                  <div className="flex items-center gap-2 text-xs">
                    <span className="font-semibold text-neutral-900">{p.problem_summary}</span>
                    <span className="font-mono text-red-600">{p.proposed_action}</span>
                    <span
                      className={`px-2 py-0.5 rounded-full text-[10px] border ${
                        p.approval_status === "approved"
                          ? "bg-emerald-50 text-emerald-700 border-emerald-200"
                          : p.approval_status === "rejected"
                            ? "bg-red-50 text-red-700 border-red-200"
                            : "bg-amber-50 text-amber-800 border-amber-200"
                      }`}
                    >
                      {p.approval_status}
                    </span>
                  </div>
                  <div className="text-xs text-neutral-500">{p.rationale}</div>
                  <div className="text-[11px] text-neutral-500">
                    Risks: {p.potential_risks} • Required Permission: {p.required_permission}
                  </div>
                </div>

                <div className="flex items-center gap-2">
                  {p.approval_status === "pending" && hasPermission("approvals.request") && (
                    <button
                      type="button"
                      onClick={() => handleSubmitFormalApproval(p.id)}
                      className="rounded-lg bg-red-100 hover:bg-red-100 border border-red-300 px-2.5 py-1.5 text-xs text-red-700 inline-flex items-center gap-1 cursor-pointer"
                    >
                      <CheckCircle2 className="h-3.5 w-3.5" />
                      Submit for Formal Approval
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
