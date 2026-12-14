import { CheckCircle2, Clock, Database, FolderKanban, Lock, Server, Users } from "lucide-react";
import { useEffect, useState } from "react";
import { useAuth } from "../../app/AuthContext";
import { useWorkspace } from "../../app/WorkspaceContext";
import {
  systemApi,
  workspaceApi,
  type DashboardSummary,
  type HealthReadyResponse,
  type SystemModuleStatus,
} from "../../lib/api";

export function OverviewPage() {
  const { user } = useAuth();
  const { activeWorkspace } = useWorkspace();
  const [health, setHealth] = useState<HealthReadyResponse | null>(null);
  const [modules, setModules] = useState<SystemModuleStatus[]>([]);
  const [summary, setSummary] = useState<DashboardSummary | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let active = true;
    async function load() {
      try {
        const [healthRes, modulesRes] = await Promise.all([
          systemApi.getHealthReady(),
          systemApi.getModules(),
        ]);
        if (active) {
          setHealth(healthRes);
          setModules(modulesRes.modules);
        }
      } finally {
        if (active) setLoading(false);
      }
    }
    void load();
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    let active = true;
    async function loadSummary() {
      if (!activeWorkspace) {
        setSummary(null);
        return;
      }
      try {
        const res = await workspaceApi.getSummary(activeWorkspace.id);
        if (active) setSummary(res);
      } catch {
        if (active) setSummary(null);
      }
    }
    void loadSummary();
    return () => {
      active = false;
    };
  }, [activeWorkspace]);

  const activeCount = modules.filter((m) => m.status === "active").length;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold text-neutral-900">NEXUS AI Control Plane</h1>
        <p className="text-sm text-neutral-500 mt-1">
          Connected to FastAPI modular monolith backend. Active session authenticated for{" "}
          <span className="text-neutral-800 font-medium">{user?.email}</span>.
        </p>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        <div className="rounded-xl border border-neutral-200 bg-white p-5">
          <div className="flex items-center justify-between text-xs text-neutral-500 mb-2">
            <span>Backend API</span>
            <Server className="h-4 w-4 text-red-600" />
          </div>
          <div className="text-lg font-semibold text-neutral-900">
            {loading ? "Checking..." : health?.status === "ready" ? "Operational" : "Degraded"}
          </div>
          <div className="text-xs text-neutral-500 mt-1">
            Environment: <span className="font-mono text-neutral-700">{health?.environment ?? "—"}</span>
          </div>
        </div>

        <div className="rounded-xl border border-neutral-200 bg-white p-5">
          <div className="flex items-center justify-between text-xs text-neutral-500 mb-2">
            <span>Database Engine</span>
            <Database className="h-4 w-4 text-emerald-700" />
          </div>
          <div className="text-lg font-semibold text-neutral-900">
            {loading
              ? "Checking..."
              : health?.database.connected
                ? "Connected"
                : "Disconnected"}
          </div>
          <div className="text-xs text-neutral-500 mt-1">
            Driver: <span className="font-mono text-neutral-700">{health?.database.driver ?? "—"}</span>
          </div>
        </div>

        <div className="rounded-xl border border-neutral-200 bg-white p-5">
          <div className="flex items-center justify-between text-xs text-neutral-500 mb-2">
            <span>Security Posture</span>
            <Lock className="h-4 w-4 text-red-600" />
          </div>
          <div className="text-lg font-semibold text-neutral-900">Argon2id + Rotating JWT</div>
          <div className="text-xs text-neutral-500 mt-1">
            Active modules: <span className="text-neutral-800 font-medium">{activeCount}</span> /{" "}
            {modules.length || 14}
          </div>
        </div>
      </div>

      {summary && (
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          <div className="rounded-xl border border-neutral-200 bg-white p-5">
            <div className="flex items-center justify-between text-xs text-neutral-500 mb-2">
              <span>Active Workspace</span>
              <Users className="h-4 w-4 text-red-600" />
            </div>
            <div className="text-lg font-semibold text-neutral-900">{summary.workspace_name}</div>
            <div className="text-xs text-neutral-500 mt-1">
              Role: <span className="font-mono text-red-600">{summary.role_slug}</span> •{" "}
              {summary.member_count} member(s)
            </div>
          </div>
          <div className="rounded-xl border border-neutral-200 bg-white p-5">
            <div className="flex items-center justify-between text-xs text-neutral-500 mb-2">
              <span>Registered Projects</span>
              <FolderKanban className="h-4 w-4 text-emerald-700" />
            </div>
            <div className="text-lg font-semibold text-neutral-900">{summary.active_projects}</div>
            <div className="text-xs text-neutral-500 mt-1">
              Total: {summary.total_projects} • Connectors online: {summary.connectors_online}
            </div>
          </div>
          <div className="rounded-xl border border-neutral-200 bg-white p-5">
            <div className="flex items-center justify-between text-xs text-neutral-500 mb-2">
              <span>Pending Invitations</span>
              <Clock className="h-4 w-4 text-amber-700" />
            </div>
            <div className="text-lg font-semibold text-neutral-900">{summary.pending_invitations}</div>
            <div className="text-xs text-neutral-500 mt-1">Awaiting acceptance</div>
          </div>
        </div>
      )}

      <div className="rounded-xl border border-neutral-200 bg-white overflow-hidden">
        <div className="px-5 py-4 border-b border-neutral-200 flex items-center justify-between">
          <div>
            <h2 className="text-sm font-semibold text-neutral-900">Platform Module Implementation Status</h2>
            <p className="text-xs text-neutral-500 mt-0.5">
              Live status reported by <code className="text-red-600">GET /api/v1/system/modules</code>
            </p>
          </div>
        </div>

        <div className="divide-y divide-neutral-200">
          {modules.map((mod) => (
            <div key={mod.id} className="px-5 py-3 flex items-center justify-between text-sm">
              <div className="flex items-center gap-3">
                {mod.status === "active" ? (
                  <CheckCircle2 className="h-4 w-4 text-emerald-700 shrink-0" />
                ) : (
                  <Clock className="h-4 w-4 text-neutral-500 shrink-0" />
                )}
                <div>
                  <span className="font-medium text-neutral-800">{mod.name}</span>
                  <span className="ml-2 text-xs font-mono text-neutral-500">({mod.id})</span>
                </div>
              </div>
              <div className="flex items-center gap-2">
                <span className="text-xs text-neutral-500">Phase {mod.phase}</span>
                <span
                  className={`text-[11px] font-medium px-2 py-0.5 rounded-full border ${
                    mod.status === "active"
                      ? "bg-emerald-50 text-emerald-700 border-emerald-200"
                      : "bg-neutral-100 text-neutral-500 border-neutral-300"
                  }`}
                >
                  {mod.status === "active" ? "Active" : "Planned"}
                </span>
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
