import { FolderKanban, Pencil, Plus, Settings2, Trash2, X } from "lucide-react";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useWorkspace } from "../../app/WorkspaceContext";
import { ApiError, projectApi, type Project, type ProjectSettings } from "../../lib/api";

const DEFAULT_SETTINGS: ProjectSettings = {
  log_retention_days: 14,
  auto_triage_enabled: false,
  max_replicas_limit: 20,
  alert_cooldown_seconds: 300,
};

export function ProjectsPage() {
  const { activeWorkspace, hasPermission } = useWorkspace();
  const [projects, setProjects] = useState<Project[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Create form state
  const [name, setName] = useState("");
  const [environment, setEnvironment] = useState<"dev" | "staging" | "prod">("dev");
  const [runtimeType, setRuntimeType] = useState<"kubernetes" | "docker" | "hybrid">("kubernetes");
  const [namespace, setNamespace] = useState("");
  const [description, setDescription] = useState("");
  const [settings, setSettings] = useState<ProjectSettings>(DEFAULT_SETTINGS);

  // Edit modal/panel state
  const [editing, setEditing] = useState<Project | null>(null);
  const [editName, setEditName] = useState("");
  const [editEnv, setEditEnv] = useState<"dev" | "staging" | "prod">("dev");
  const [editRuntime, setEditRuntime] = useState<"kubernetes" | "docker" | "hybrid">("kubernetes");
  const [editNs, setEditNs] = useState("");
  const [editDesc, setEditDesc] = useState("");
  const [editSettings, setEditSettings] = useState<ProjectSettings>(DEFAULT_SETTINGS);

  const loadProjects = useCallback(async () => {
    if (!activeWorkspace) {
      setProjects([]);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const list = await projectApi.list(activeWorkspace.id);
      setProjects(list);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load projects.");
    } finally {
      setLoading(false);
    }
  }, [activeWorkspace]);

  useEffect(() => {
    void loadProjects();
  }, [loadProjects]);

  async function handleCreate(e: FormEvent) {
    e.preventDefault();
    if (!activeWorkspace) return;
    setError(null);
    setNotice(null);
    try {
      const created = await projectApi.create(activeWorkspace.id, {
        name,
        environment,
        runtime_type: runtimeType,
        primary_namespace: namespace.trim() || undefined,
        description: description.trim() || undefined,
        settings,
      });
      setName("");
      setNamespace("");
      setDescription("");
      setSettings(DEFAULT_SETTINGS);
      setNotice(`Project "${created.name}" created in workspace "${activeWorkspace.name}".`);
      await loadProjects();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to create project.");
    }
  }

  function startEdit(p: Project) {
    setEditing(p);
    setEditName(p.name);
    setEditEnv(p.environment);
    setEditRuntime(p.runtime_type);
    setEditNs(p.primary_namespace ?? "");
    setEditDesc(p.description ?? "");
    setEditSettings(p.settings);
  }

  async function handleUpdate(e: FormEvent) {
    e.preventDefault();
    if (!activeWorkspace || !editing) return;
    setError(null);
    setNotice(null);
    try {
      const updated = await projectApi.update(activeWorkspace.id, editing.id, {
        name: editName,
        environment: editEnv,
        runtime_type: editRuntime,
        primary_namespace: editNs.trim() || null,
        description: editDesc.trim() || null,
        settings: editSettings,
      });
      setEditing(null);
      setNotice(`Project "${updated.name}" updated.`);
      await loadProjects();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to update project.");
    }
  }

  async function handleDelete(project: Project) {
    if (!activeWorkspace) return;
    setError(null);
    setNotice(null);
    try {
      await projectApi.remove(activeWorkspace.id, project.id);
      setNotice(`Project "${project.name}" deleted.`);
      await loadProjects();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to delete project.");
    }
  }

  if (!activeWorkspace) {
    return (
      <div className="rounded-xl border border-neutral-200 bg-white p-8 text-center text-sm text-neutral-500">
        Select or create a workspace first to manage projects.
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold text-neutral-900">Projects — {activeWorkspace.name}</h1>
        <p className="text-sm text-neutral-500 mt-1">
          Isolated infrastructure projects with environment scopes, runtime types, and operational guardrails.
        </p>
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

      {hasPermission("projects.write") && (
        <form
          onSubmit={handleCreate}
          className="rounded-xl border border-neutral-200 bg-white p-5 space-y-4"
        >
          <div className="flex items-center gap-2 text-sm font-semibold text-neutral-900">
            <Plus className="h-4 w-4 text-red-600" />
            Register Project
          </div>
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-3">
            <div>
              <label className="block text-xs text-neutral-500 mb-1">Project Name</label>
              <input
                type="text"
                required
                minLength={2}
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="e.g. Core API Cluster"
                className="w-full rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-2 text-sm text-neutral-900 focus:border-red-600 focus:outline-none"
              />
            </div>
            <div>
              <label className="block text-xs text-neutral-500 mb-1">Environment</label>
              <select
                value={environment}
                onChange={(e) => setEnvironment(e.target.value as "dev" | "staging" | "prod")}
                className="w-full rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-2 text-sm text-neutral-900"
              >
                <option value="dev">dev</option>
                <option value="staging">staging</option>
                <option value="prod">prod</option>
              </select>
            </div>
            <div>
              <label className="block text-xs text-neutral-500 mb-1">Runtime Type</label>
              <select
                value={runtimeType}
                onChange={(e) =>
                  setRuntimeType(e.target.value as "kubernetes" | "docker" | "hybrid")
                }
                className="w-full rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-2 text-sm text-neutral-900"
              >
                <option value="kubernetes">kubernetes</option>
                <option value="docker">docker</option>
                <option value="hybrid">hybrid</option>
              </select>
            </div>
            <div>
              <label className="block text-xs text-neutral-500 mb-1">Primary Namespace (RFC 1123)</label>
              <input
                type="text"
                value={namespace}
                onChange={(e) => setNamespace(e.target.value)}
                placeholder="e.g. app-prod"
                className="w-full rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-2 text-sm font-mono text-neutral-900 focus:border-red-600 focus:outline-none"
              />
            </div>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-4 gap-3 pt-1">
            <div className="md:col-span-2">
              <label className="block text-xs text-neutral-500 mb-1">Description</label>
              <input
                type="text"
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                placeholder="Purpose of this project"
                className="w-full rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-2 text-sm text-neutral-900"
              />
            </div>
            <div>
              <label className="block text-xs text-neutral-500 mb-1">Log Retention (days)</label>
              <input
                type="number"
                min={1}
                max={365}
                value={settings.log_retention_days}
                onChange={(e) =>
                  setSettings({ ...settings, log_retention_days: Number(e.target.value) || 14 })
                }
                className="w-full rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-2 text-sm text-neutral-900"
              />
            </div>
            <div>
              <label className="block text-xs text-neutral-500 mb-1">Max Replicas Limit</label>
              <input
                type="number"
                min={1}
                max={100}
                value={settings.max_replicas_limit}
                onChange={(e) =>
                  setSettings({ ...settings, max_replicas_limit: Number(e.target.value) || 20 })
                }
                className="w-full rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-2 text-sm text-neutral-900"
              />
            </div>
          </div>

          <div className="flex items-center justify-between pt-1">
            <label className="inline-flex items-center gap-2 text-xs text-neutral-700 cursor-pointer">
              <input
                type="checkbox"
                checked={settings.auto_triage_enabled}
                onChange={(e) =>
                  setSettings({ ...settings, auto_triage_enabled: e.target.checked })
                }
                className="rounded border-neutral-300 bg-neutral-50"
              />
              Enable AI auto-triage on verified alerts
            </label>
            <button
              type="submit"
              className="inline-flex items-center gap-2 rounded-lg bg-red-600 hover:bg-red-700 px-4 py-2 text-xs font-semibold text-neutral-900 cursor-pointer"
            >
              <FolderKanban className="h-3.5 w-3.5" />
              Create Project
            </button>
          </div>
        </form>
      )}

      {/* Edit panel */}
      {editing && (
        <form
          onSubmit={handleUpdate}
          className="rounded-xl border border-red-300 bg-white p-5 space-y-4"
        >
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2 text-sm font-semibold text-neutral-900">
              <Settings2 className="h-4 w-4 text-red-600" />
              Edit Project: {editing.name}
            </div>
            <button
              type="button"
              onClick={() => setEditing(null)}
              className="text-neutral-500 hover:text-neutral-900 cursor-pointer"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
            <div>
              <label className="block text-xs text-neutral-500 mb-1">Name</label>
              <input
                type="text"
                required
                value={editName}
                onChange={(e) => setEditName(e.target.value)}
                className="w-full rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-2 text-sm text-neutral-900"
              />
            </div>
            <div>
              <label className="block text-xs text-neutral-500 mb-1">Environment</label>
              <select
                value={editEnv}
                onChange={(e) => setEditEnv(e.target.value as "dev" | "staging" | "prod")}
                className="w-full rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-2 text-sm text-neutral-900"
              >
                <option value="dev">dev</option>
                <option value="staging">staging</option>
                <option value="prod">prod</option>
              </select>
            </div>
            <div>
              <label className="block text-xs text-neutral-500 mb-1">Primary Namespace</label>
              <input
                type="text"
                value={editNs}
                onChange={(e) => setEditNs(e.target.value)}
                className="w-full rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-2 text-sm font-mono text-neutral-900"
              />
            </div>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
            <div>
              <label className="block text-xs text-neutral-500 mb-1">Runtime</label>
              <select
                value={editRuntime}
                onChange={(e) =>
                  setEditRuntime(e.target.value as "kubernetes" | "docker" | "hybrid")
                }
                className="w-full rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-2 text-sm text-neutral-900"
              >
                <option value="kubernetes">kubernetes</option>
                <option value="docker">docker</option>
                <option value="hybrid">hybrid</option>
              </select>
            </div>
            <div>
              <label className="block text-xs text-neutral-500 mb-1">Log Retention (days)</label>
              <input
                type="number"
                min={1}
                max={365}
                value={editSettings.log_retention_days}
                onChange={(e) =>
                  setEditSettings({
                    ...editSettings,
                    log_retention_days: Number(e.target.value) || 14,
                  })
                }
                className="w-full rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-2 text-sm text-neutral-900"
              />
            </div>
            <div>
              <label className="block text-xs text-neutral-500 mb-1">Max Replicas Limit</label>
              <input
                type="number"
                min={1}
                max={100}
                value={editSettings.max_replicas_limit}
                onChange={(e) =>
                  setEditSettings({
                    ...editSettings,
                    max_replicas_limit: Number(e.target.value) || 20,
                  })
                }
                className="w-full rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-2 text-sm text-neutral-900"
              />
            </div>
          </div>
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setEditing(null)}
              className="rounded-lg border border-neutral-300 px-3 py-1.5 text-xs text-neutral-700 cursor-pointer"
            >
              Cancel
            </button>
            <button
              type="submit"
              className="rounded-lg bg-red-600 hover:bg-red-700 px-4 py-1.5 text-xs font-semibold text-neutral-900 cursor-pointer"
            >
              Save Changes
            </button>
          </div>
        </form>
      )}

      {/* Projects list */}
      <div className="rounded-xl border border-neutral-200 bg-white overflow-hidden">
        <div className="px-5 py-4 border-b border-neutral-200 flex items-center justify-between">
          <h2 className="text-sm font-semibold text-neutral-900">Workspace Projects ({projects.length})</h2>
        </div>
        {loading ? (
          <div className="p-6 text-sm text-neutral-500">Loading projects...</div>
        ) : projects.length === 0 ? (
          <div className="p-6 text-sm text-neutral-500">
            No projects registered in this workspace yet.
          </div>
        ) : (
          <div className="divide-y divide-neutral-200/80">
            {projects.map((p) => (
              <div key={p.id} className="px-5 py-4 flex flex-wrap items-center justify-between gap-4">
                <div className="space-y-1">
                  <div className="flex items-center gap-2">
                    <span className="text-sm font-semibold text-neutral-900">{p.name}</span>
                    <span className="text-xs font-mono text-neutral-500">/{p.slug}</span>
                    <span
                      className={`text-[10px] font-medium px-2 py-0.5 rounded-full border ${
                        p.environment === "prod"
                          ? "bg-red-50 text-red-700 border-red-200"
                          : p.environment === "staging"
                            ? "bg-amber-50 text-amber-800 border-amber-200"
                            : "bg-emerald-50 text-emerald-700 border-emerald-200"
                      }`}
                    >
                      {p.environment}
                    </span>
                    <span className="text-[10px] px-2 py-0.5 rounded-full bg-neutral-100 text-neutral-700 border border-neutral-300">
                      {p.runtime_type}
                    </span>
                  </div>
                  {p.description && <p className="text-xs text-neutral-500">{p.description}</p>}
                  <div className="text-[11px] text-neutral-500 flex flex-wrap gap-3">
                    <span>Namespace: {p.primary_namespace ?? "—"}</span>
                    <span>Retention: {p.settings.log_retention_days}d</span>
                    <span>Max Replicas: {p.settings.max_replicas_limit}</span>
                    <span>Auto-Triage: {p.settings.auto_triage_enabled ? "On" : "Off"}</span>
                  </div>
                </div>

                <div className="flex items-center gap-2">
                  {hasPermission("projects.write") && (
                    <button
                      type="button"
                      onClick={() => startEdit(p)}
                      className="rounded-lg border border-neutral-300 bg-neutral-100 hover:bg-neutral-100 px-2.5 py-1.5 text-xs text-neutral-800 inline-flex items-center gap-1 cursor-pointer"
                    >
                      <Pencil className="h-3.5 w-3.5" />
                      Edit
                    </button>
                  )}
                  {hasPermission("projects.delete") && (
                    <button
                      type="button"
                      onClick={() => handleDelete(p)}
                      className="rounded-lg border border-red-200 bg-red-50 hover:bg-red-100 px-2.5 py-1.5 text-xs text-red-700 inline-flex items-center gap-1 cursor-pointer"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                      Delete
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
