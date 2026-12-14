import {
  AlertTriangle,
  Check,
  Copy,
  Eye,
  KeyRound,
  Link2,
  Plus,
  RefreshCw,
  ShieldOff,
  Trash2,
  Unplug,
} from "lucide-react";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useWorkspace } from "../../app/WorkspaceContext";
import {
  ApiError,
  connectorApi,
  projectApi,
  type Connector,
  type ConnectorDetail,
  type ConnectorType,
  type Project,
} from "../../lib/api";

const STATUS_STYLES: Record<string, string> = {
  connected: "bg-emerald-50 text-emerald-700 border-emerald-200",
  pending: "bg-amber-50 text-amber-800 border-amber-200",
  enrolling: "bg-red-50 text-red-600 border-red-200",
  disconnected: "bg-neutral-200 text-neutral-700 border-neutral-300",
  error: "bg-red-50 text-red-700 border-red-200",
  revoked: "bg-red-50 text-red-600 border-red-200",
};

const STATUS_LABELS: Record<string, string> = {
  connected: "Connected",
  pending: "Pending (Not Enrolled)",
  enrolling: "Enrolling",
  disconnected: "Disconnected",
  error: "Error",
  revoked: "Revoked",
};

export function ConnectionsPage() {
  const { activeWorkspace, hasPermission } = useWorkspace();
  const activeWorkspaceId = activeWorkspace?.id ?? "";
  const [projects, setProjects] = useState<Project[]>([]);
  const [selectedProjectId, setSelectedProjectId] = useState<string>("");
  const [connectors, setConnectors] = useState<Connector[]>([]);
  const [detail, setDetail] = useState<ConnectorDetail | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // One-time bootstrap token display
  const [bootstrapSecret, setBootstrapSecret] = useState<{
    token: string;
    expiresAt: string;
    connectorName: string;
  } | null>(null);
  const [copied, setCopied] = useState(false);

  // Registration form
  const [name, setName] = useState("");
  const [connectorType, setConnectorType] = useState<ConnectorType>("kubernetes");
  const [namespacesInput, setNamespacesInput] = useState("");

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
        if (active) {
          setError(err instanceof ApiError ? err.message : "Failed to load projects.");
        }
      }
    }
    void loadProjects();
    return () => {
      active = false;
    };
  }, [activeWorkspaceId]);

  const loadConnectors = useCallback(async () => {
    if (!activeWorkspaceId || !selectedProjectId) {
      setConnectors([]);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const list = await connectorApi.list(activeWorkspaceId, selectedProjectId);
      setConnectors(list);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load connections.");
    } finally {
      setLoading(false);
    }
  }, [activeWorkspaceId, selectedProjectId]);

  useEffect(() => {
    void loadConnectors();
  }, [loadConnectors]);

  async function handleRegister(e: FormEvent) {
    e.preventDefault();
    if (!activeWorkspace || !selectedProjectId) return;
    setError(null);
    setNotice(null);
    setBootstrapSecret(null);

    const allowedNamespaces = namespacesInput
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);

    try {
      const res = await connectorApi.register(activeWorkspace.id, selectedProjectId, {
        name,
        connector_type: connectorType,
        allowed_namespaces: allowedNamespaces,
      });
      setName("");
      setNamespacesInput("");
      setBootstrapSecret({
        token: res.bootstrap_token,
        expiresAt: res.bootstrap_expires_at,
        connectorName: res.connector.name,
      });
      setNotice(`Registered connector "${res.connector.name}".`);
      await loadConnectors();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to register connector.");
    }
  }

  async function handleInspect(connectorId: string) {
    if (!activeWorkspace || !selectedProjectId) return;
    setError(null);
    try {
      const res = await connectorApi.getDetail(activeWorkspace.id, selectedProjectId, connectorId);
      setDetail(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load connector details.");
    }
  }

  async function handleRotate(c: Connector) {
    if (!activeWorkspace || !selectedProjectId) return;
    setError(null);
    setNotice(null);
    setBootstrapSecret(null);
    try {
      const res = await connectorApi.rotate(activeWorkspace.id, selectedProjectId, c.id);
      setBootstrapSecret({
        token: res.bootstrap_token,
        expiresAt: res.bootstrap_expires_at,
        connectorName: res.connector.name,
      });
      setNotice(`Rotated credentials for "${c.name}". Previous tokens are immediately invalid.`);
      await loadConnectors();
      if (detail?.connector.id === c.id) {
        await handleInspect(c.id);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to rotate credentials.");
    }
  }

  async function handleRevoke(c: Connector) {
    if (!activeWorkspace || !selectedProjectId) return;
    setError(null);
    setNotice(null);
    try {
      await connectorApi.revoke(activeWorkspace.id, selectedProjectId, c.id);
      setNotice(`Connector "${c.name}" has been permanently revoked.`);
      await loadConnectors();
      if (detail?.connector.id === c.id) {
        await handleInspect(c.id);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to revoke connector.");
    }
  }

  async function handleDeactivate(c: Connector) {
    if (!activeWorkspace || !selectedProjectId) return;
    setError(null);
    setNotice(null);
    try {
      await connectorApi.deactivate(activeWorkspace.id, selectedProjectId, c.id);
      setNotice(`Connector "${c.name}" deactivated.`);
      await loadConnectors();
      if (detail?.connector.id === c.id) {
        await handleInspect(c.id);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to deactivate connector.");
    }
  }

  async function handleDelete(c: Connector) {
    if (!activeWorkspace || !selectedProjectId) return;
    setError(null);
    setNotice(null);
    try {
      await connectorApi.remove(activeWorkspace.id, selectedProjectId, c.id);
      setNotice(`Connector "${c.name}" deleted.`);
      if (detail?.connector.id === c.id) {
        setDetail(null);
      }
      await loadConnectors();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to delete connector.");
    }
  }

  async function copyBootstrapToken() {
    if (!bootstrapSecret) return;
    await navigator.clipboard?.writeText(bootstrapSecret.token);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 2000);
  }

  if (!activeWorkspace) {
    return (
      <div className="rounded-xl border border-neutral-200 bg-white p-8 text-center text-sm text-neutral-500">
        Select or create a workspace first to manage infrastructure connections.
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold text-neutral-900">Infrastructure Connections</h1>
          <p className="text-sm text-neutral-500 mt-1">
            Register outbound-only project connectors, issue one-time enrollment tokens, and manage credential lifecycles.
          </p>
        </div>

        <div className="w-64">
          <label className="block text-[11px] uppercase tracking-wider text-neutral-500 mb-1">
            Target Project
          </label>
          <select
            aria-label="Target project"
            value={selectedProjectId}
            onChange={(e) => {
              setSelectedProjectId(e.target.value);
              setDetail(null);
            }}
            className="w-full rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-2 text-sm text-neutral-900 focus:border-red-600 focus:outline-none"
          >
            {projects.length === 0 ? (
              <option value="">No projects in workspace</option>
            ) : (
              projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name} ({p.environment})
                </option>
              ))
            )}
          </select>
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

      {bootstrapSecret && (
        <div className="rounded-xl border border-red-300 bg-red-50 p-4 space-y-2">
          <div className="flex items-center justify-between">
            <div className="text-xs font-semibold text-red-700 flex items-center gap-2">
              <KeyRound className="h-4 w-4 text-red-600" />
              One-Time Enrollment Token for {bootstrapSecret.connectorName}
            </div>
            <button
              type="button"
              onClick={copyBootstrapToken}
              className="inline-flex items-center gap-1 rounded border border-red-300 bg-neutral-50 px-2.5 py-1 text-xs text-red-700 hover:bg-white cursor-pointer"
            >
              {copied ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
              {copied ? "Copied" : "Copy"}
            </button>
          </div>
          <code className="block break-all font-mono text-xs text-red-600 bg-neutral-50 p-2.5 rounded border border-neutral-200">
            {bootstrapSecret.token}
          </code>
          <p className="text-[11px] text-red-700/80">
            Save this token now—it is stored hashed and will never be shown again. Expires at{" "}
            {new Date(bootstrapSecret.expiresAt).toLocaleString()}.
          </p>
        </div>
      )}

      {selectedProjectId && hasPermission("connectors.manage") && (
        <form
          onSubmit={handleRegister}
          className="rounded-xl border border-neutral-200 bg-white p-5 space-y-4"
        >
          <div className="flex items-center gap-2 text-sm font-semibold text-neutral-900">
            <Plus className="h-4 w-4 text-red-600" />
            Register New Connection
          </div>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
            <div>
              <label className="block text-xs text-neutral-500 mb-1">Connector Name</label>
              <input
                type="text"
                required
                minLength={2}
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="e.g. prod-k8s-agent"
                className="w-full rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-2 text-sm text-neutral-900 focus:border-red-600 focus:outline-none"
              />
            </div>
            <div>
              <label className="block text-xs text-neutral-500 mb-1">Infrastructure Type</label>
              <select
                aria-label="Infrastructure type"
                value={connectorType}
                onChange={(e) => setConnectorType(e.target.value as ConnectorType)}
                className="w-full rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-2 text-sm text-neutral-900"
              >
                <option value="kubernetes">kubernetes</option>
                <option value="docker">docker</option>
                <option value="hybrid">hybrid</option>
              </select>
            </div>
            <div>
              <label className="block text-xs text-neutral-500 mb-1">
                Allowed Namespaces (comma-separated)
              </label>
              <input
                type="text"
                value={namespacesInput}
                onChange={(e) => setNamespacesInput(e.target.value)}
                placeholder="e.g. app-prod, monitoring"
                className="w-full rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-2 text-sm font-mono text-neutral-900"
              />
            </div>
          </div>
          <div className="flex justify-end">
            <button
              type="submit"
              className="inline-flex items-center gap-2 rounded-lg bg-red-600 hover:bg-red-700 px-4 py-2 text-xs font-semibold text-neutral-900 cursor-pointer"
            >
              <Link2 className="h-3.5 w-3.5" />
              Register & Generate Bootstrap Token
            </button>
          </div>
        </form>
      )}

      {/* Connections List */}
      <div className="rounded-xl border border-neutral-200 bg-white overflow-hidden">
        <div className="px-5 py-4 border-b border-neutral-200 flex items-center justify-between">
          <h2 className="text-sm font-semibold text-neutral-900">
            Registered Connectors ({connectors.length})
          </h2>
        </div>

        {!selectedProjectId ? (
          <div className="p-6 text-sm text-neutral-500">
            Create a project first in the Projects page before registering connections.
          </div>
        ) : loading ? (
          <div className="p-6 text-sm text-neutral-500">Loading connections...</div>
        ) : connectors.length === 0 ? (
          <div className="p-6 text-sm text-neutral-500">
            No connectors registered for this project yet.
          </div>
        ) : (
          <div className="divide-y divide-neutral-200/80">
            {connectors.map((c) => (
              <div key={c.id} className="px-5 py-4 space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div className="space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-sm font-semibold text-neutral-900">{c.name}</span>
                      <span
                        className={`text-[11px] font-medium px-2 py-0.5 rounded-full border ${
                          STATUS_STYLES[c.status] ?? STATUS_STYLES.disconnected
                        }`}
                      >
                        {STATUS_LABELS[c.status] ?? c.status}
                      </span>
                      <span className="text-[11px] px-2 py-0.5 rounded-full bg-neutral-100 text-neutral-700 border border-neutral-300">
                        {c.connector_type}
                      </span>
                      {!c.is_active && (
                        <span className="text-[11px] px-2 py-0.5 rounded-full bg-neutral-100 text-neutral-500 border border-neutral-300">
                          Inactive
                        </span>
                      )}
                    </div>
                    <div className="text-xs text-neutral-500 flex flex-wrap gap-4">
                      <span>
                        Last Heartbeat:{" "}
                        {c.last_heartbeat_at
                          ? new Date(c.last_heartbeat_at).toLocaleString()
                          : "Never enrolled"}
                      </span>
                      <span>Agent: {c.agent_version ?? "—"}</span>
                      <span>
                        Namespaces:{" "}
                        {c.allowed_namespaces.length > 0 ? c.allowed_namespaces.join(", ") : "—"}
                      </span>
                    </div>
                    {c.last_error && (
                      <div className="flex items-center gap-1.5 text-xs text-red-700 pt-0.5">
                        <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
                        <span>{c.last_error}</span>
                      </div>
                    )}
                  </div>

                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      onClick={() => handleInspect(c.id)}
                      className="rounded-lg border border-neutral-300 bg-neutral-100 hover:bg-neutral-100 px-2.5 py-1.5 text-xs text-neutral-800 inline-flex items-center gap-1 cursor-pointer"
                    >
                      <Eye className="h-3.5 w-3.5" />
                      Details
                    </button>
                    {hasPermission("connectors.manage") && c.status !== "revoked" && c.is_active && (
                      <>
                        <button
                          type="button"
                          onClick={() => handleRotate(c)}
                          className="rounded-lg border border-red-200 bg-red-50 hover:bg-red-100 px-2.5 py-1.5 text-xs text-red-700 inline-flex items-center gap-1 cursor-pointer"
                        >
                          <RefreshCw className="h-3.5 w-3.5" />
                          Rotate
                        </button>
                        <button
                          type="button"
                          onClick={() => handleDeactivate(c)}
                          className="rounded-lg border border-amber-200 bg-amber-50 hover:bg-amber-100 px-2.5 py-1.5 text-xs text-amber-900 inline-flex items-center gap-1 cursor-pointer"
                        >
                          <Unplug className="h-3.5 w-3.5" />
                          Deactivate
                        </button>
                        <button
                          type="button"
                          onClick={() => handleRevoke(c)}
                          className="rounded-lg border border-red-200 bg-red-50 hover:bg-red-100 px-2.5 py-1.5 text-xs text-red-700 inline-flex items-center gap-1 cursor-pointer"
                        >
                          <ShieldOff className="h-3.5 w-3.5" />
                          Revoke
                        </button>
                      </>
                    )}
                    {hasPermission("connectors.manage") && (
                      <button
                        type="button"
                        onClick={() => handleDelete(c)}
                        className="rounded-lg border border-neutral-300 hover:border-red-200 px-2.5 py-1.5 text-xs text-neutral-500 hover:text-red-700 inline-flex items-center gap-1 cursor-pointer"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                        Delete
                      </button>
                    )}
                  </div>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Connector Detail & Event History */}
      {detail && (
        <div className="rounded-xl border border-neutral-200 bg-white p-5 space-y-4">
          <div className="flex items-center justify-between">
            <div>
              <h3 className="text-sm font-semibold text-neutral-900">
                Connection Details — {detail.connector.name}
              </h3>
              <p className="text-xs text-neutral-500 font-mono mt-0.5">
                ID: {detail.connector.id} • Active Token Prefix: {detail.active_token_prefix ?? "None"}
              </p>
            </div>
            <button
              type="button"
              onClick={() => setDetail(null)}
              className="text-xs text-neutral-500 hover:text-neutral-900 cursor-pointer"
            >
              Close
            </button>
          </div>

          <div className="space-y-2">
            <div className="text-xs font-medium text-neutral-700">Connection History</div>
            {detail.events.length === 0 ? (
              <div className="text-xs text-neutral-500">No connection events recorded.</div>
            ) : (
              <div className="divide-y divide-neutral-200 rounded-lg border border-neutral-200 bg-neutral-50">
                {detail.events.map((ev) => (
                  <div key={ev.id} className="px-3 py-2 flex items-center justify-between gap-3 text-xs">
                    <div>
                      <span className="font-mono text-red-600 mr-2">{ev.event_type}</span>
                      <span className="text-neutral-800">{ev.message}</span>
                    </div>
                    <span className="text-neutral-500 shrink-0">
                      {new Date(ev.created_at).toLocaleString()}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
