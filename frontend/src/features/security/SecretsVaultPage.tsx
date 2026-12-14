import {
  AlertTriangle,
  Eye,
  EyeOff,
  KeyRound,
  Lock,
  Plus,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Trash2,
} from "lucide-react";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useWorkspace } from "../../app/WorkspaceContext";
import {
  projectApi,
  secretsVaultApi,
  type Project,
  type SecretMetadataItem,
  type VaultStatusResponse,
} from "../../lib/api";

export function SecretsVaultPage() {
  const { activeWorkspace, hasPermission } = useWorkspace();
  const workspaceId = activeWorkspace?.id ?? "";

  const [projects, setProjects] = useState<Project[]>([]);
  const [scopeFilterProjectId, setScopeFilterProjectId] = useState("");
  const [vaultStatus, setVaultStatus] = useState<VaultStatusResponse | null>(null);
  const [secrets, setSecrets] = useState<SecretMetadataItem[]>([]);

  // In-memory only revealed plaintext map (never persisted to storage/logs)
  const [revealedValues, setRevealedValues] = useState<Record<string, string>>({});
  const [confirmRevokeId, setConfirmRevokeId] = useState<string | null>(null);
  const [editingSecret, setEditingSecret] = useState<SecretMetadataItem | null>(null);
  const [editValue, setEditValue] = useState("");
  const [editDescription, setEditDescription] = useState("");

  // Create form
  const [name, setName] = useState("");
  const [value, setValue] = useState("");
  const [description, setDescription] = useState("");
  const [targetProjectId, setTargetProjectId] = useState("");

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const canRead = hasPermission("security.read");
  const canManage = hasPermission("security.manage");

  useEffect(() => {
    // Clear revealed plaintext values whenever workspace changes or component unmounts
    setRevealedValues({});
    return () => setRevealedValues({});
  }, [workspaceId]);

  const loadVault = useCallback(async () => {
    if (!workspaceId || !canRead) return;
    setLoading(true);
    setError(null);
    try {
      const [projList, statusRes, listRes] = await Promise.all([
        projectApi.list(workspaceId),
        secretsVaultApi.getStatus(workspaceId),
        secretsVaultApi.list(workspaceId, scopeFilterProjectId || undefined),
      ]);
      setProjects(Array.isArray(projList) ? projList : []);
      setVaultStatus(statusRes);
      setSecrets(Array.isArray(listRes?.items) ? listRes.items : []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load Secrets Vault");
    } finally {
      setLoading(false);
    }
  }, [workspaceId, canRead, scopeFilterProjectId]);

  useEffect(() => {
    void loadVault();
  }, [loadVault]);

  async function handleCreate(e: FormEvent) {
    e.preventDefault();
    if (!workspaceId) return;
    setError(null);
    setNotice(null);
    try {
      const created = await secretsVaultApi.create(workspaceId, {
        name,
        value,
        project_id: targetProjectId || null,
        description,
      });
      setName("");
      setValue("");
      setDescription("");
      setNotice(`Encrypted secret '${created.name}' stored (v${created.key_version}).`);
      await loadVault();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create secret");
    }
  }

  async function handleReveal(secret: SecretMetadataItem) {
    if (!workspaceId) return;
    if (revealedValues[secret.id] !== undefined) {
      setRevealedValues((prev) => {
        const next = { ...prev };
        delete next[secret.id];
        return next;
      });
      return;
    }
    setError(null);
    try {
      const res = await secretsVaultApi.reveal(workspaceId, secret.id, secret.project_id);
      setRevealedValues((prev) => ({ ...prev, [secret.id]: res.value }));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to decrypt secret");
    }
  }

  async function handleUpdate(e: FormEvent) {
    e.preventDefault();
    if (!workspaceId || !editingSecret) return;
    setError(null);
    setNotice(null);
    try {
      await secretsVaultApi.update(
        workspaceId,
        editingSecret.id,
        {
          value: editValue ? editValue : undefined,
          description: editDescription,
        },
        editingSecret.project_id
      );
      setEditingSecret(null);
      setEditValue("");
      setEditDescription("");
      setNotice("Secret updated and re-encrypted.");
      await loadVault();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update secret");
    }
  }

  async function handleRevoke(secret: SecretMetadataItem) {
    if (!workspaceId) return;
    setError(null);
    setNotice(null);
    try {
      await secretsVaultApi.revoke(workspaceId, secret.id, secret.project_id);
      setConfirmRevokeId(null);
      setRevealedValues((prev) => {
        const next = { ...prev };
        delete next[secret.id];
        return next;
      });
      setNotice(`Secret '${secret.name}' revoked and encrypted payload cleared.`);
      await loadVault();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to revoke secret");
    }
  }

  if (!canRead) {
    return (
      <div className="rounded-xl border border-red-200 bg-red-50 p-6 text-sm text-red-800 flex items-center gap-3">
        <ShieldAlert className="h-5 w-5 text-red-600 shrink-0" />
        <span>
          Permission denied: you require <code>security.read</code> to view the Secrets Vault.
        </span>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl font-semibold text-neutral-900">Encrypted Secrets Vault</h1>
          <p className="text-sm text-neutral-500 mt-1">
            AES-256-GCM authenticated encryption with unique nonces, AAD tenant binding, and
            audited reveal access.
          </p>
        </div>

        <div className="flex items-center gap-3">
          <select
            aria-label="Scope filter"
            value={scopeFilterProjectId}
            onChange={(e) => setScopeFilterProjectId(e.target.value)}
            className="rounded-lg border border-neutral-300 bg-white px-3 py-2 text-sm text-neutral-900"
          >
            <option value="">All Workspace & Project Secrets</option>
            {projects.map((p) => (
              <option key={p.id} value={p.id}>
                Project: {p.name}
              </option>
            ))}
          </select>
          <button
            type="button"
            onClick={() => void loadVault()}
            disabled={loading}
            className="inline-flex items-center gap-2 rounded-lg border border-neutral-300 bg-white px-3 py-2 text-xs font-medium text-neutral-800 hover:bg-neutral-100 cursor-pointer"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </button>
        </div>
      </div>

      {vaultStatus && !vaultStatus.configured ? (
        <div className="rounded-xl border border-amber-300 bg-amber-50 px-4 py-3 text-xs text-amber-900 flex items-start gap-2.5">
          <AlertTriangle className="h-4 w-4 text-amber-700 shrink-0 mt-0.5" />
          <div>
            <strong>Vault Encryption Unconfigured:</strong> {vaultStatus.error}
          </div>
        </div>
      ) : vaultStatus ? (
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs text-emerald-800 flex items-center gap-2.5">
          <ShieldCheck className="h-4 w-4 text-emerald-700 shrink-0" />
          <span>
            Vault active: <strong>{vaultStatus.algorithm}</strong> (key version v
            {vaultStatus.key_version}). Plaintext values are never persisted in browser storage or
            returned in list APIs.
          </span>
        </div>
      ) : null}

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

      {/* Create Secret Form */}
      {canManage ? (
        <form
          onSubmit={handleCreate}
          className="rounded-xl border border-neutral-200 bg-white p-5 space-y-4"
        >
          <div className="flex items-center gap-2 text-sm font-semibold text-neutral-900">
            <Plus className="h-4 w-4 text-red-600" />
            Store Encrypted Secret
          </div>
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-4">
            <label className="block text-xs text-neutral-700">
              Secret Name
              <input
                type="text"
                required
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="e.g. PROMETHEUS_BEARER_TOKEN"
                className="mt-1 w-full rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-2 text-sm text-neutral-900"
              />
            </label>
            <label className="block text-xs text-neutral-700">
              Secret Value
              <input
                type="password"
                required
                autoComplete="new-password"
                value={value}
                onChange={(e) => setValue(e.target.value)}
                placeholder="Enter secret value..."
                className="mt-1 w-full rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-2 text-sm text-neutral-900"
              />
            </label>
            <label className="block text-xs text-neutral-700">
              Scope
              <select
                value={targetProjectId}
                onChange={(e) => setTargetProjectId(e.target.value)}
                className="mt-1 w-full rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-2 text-sm text-neutral-900"
              >
                <option value="">Workspace-Scoped</option>
                {projects.map((p) => (
                  <option key={p.id} value={p.id}>
                    Project: {p.name}
                  </option>
                ))}
              </select>
            </label>
            <label className="block text-xs text-neutral-700">
              Description
              <input
                type="text"
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                placeholder="Optional purpose note"
                className="mt-1 w-full rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-2 text-sm text-neutral-900"
              />
            </label>
          </div>
          <button
            type="submit"
            disabled={vaultStatus ? !vaultStatus.configured : false}
            className="inline-flex items-center gap-2 rounded-lg bg-red-700 hover:bg-red-600 disabled:opacity-40 px-4 py-2 text-xs font-semibold text-neutral-900 cursor-pointer"
          >
            <Lock className="h-3.5 w-3.5" />
            Encrypt & Store Secret
          </button>
        </form>
      ) : (
        <div className="rounded-xl border border-neutral-200 bg-white px-4 py-3 text-xs text-neutral-500">
          Read-only view: creating, revealing, updating, or revoking secrets requires{" "}
          <code>security.manage</code> permission.
        </div>
      )}

      {/* Update Secret Form */}
      {editingSecret && (
        <form
          onSubmit={handleUpdate}
          className="rounded-xl border border-red-300 bg-white p-5 space-y-3"
        >
          <div className="text-sm font-semibold text-neutral-900">
            Update Secret: <span className="font-mono text-red-600">{editingSecret.name}</span>
          </div>
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            <label className="block text-xs text-neutral-700">
              New Secret Value (leave blank to keep current)
              <input
                type="password"
                autoComplete="new-password"
                value={editValue}
                onChange={(e) => setEditValue(e.target.value)}
                placeholder="Enter new value to rotate..."
                className="mt-1 w-full rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-2 text-sm text-neutral-900"
              />
            </label>
            <label className="block text-xs text-neutral-700">
              Description
              <input
                type="text"
                value={editDescription}
                onChange={(e) => setEditDescription(e.target.value)}
                className="mt-1 w-full rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-2 text-sm text-neutral-900"
              />
            </label>
          </div>
          <div className="flex gap-2">
            <button
              type="submit"
              className="rounded-lg bg-red-700 hover:bg-red-600 px-3.5 py-1.5 text-xs font-semibold text-neutral-900 cursor-pointer"
            >
              Save Changes
            </button>
            <button
              type="button"
              onClick={() => setEditingSecret(null)}
              className="rounded-lg border border-neutral-300 bg-neutral-100 px-3.5 py-1.5 text-xs text-neutral-800 cursor-pointer"
            >
              Cancel
            </button>
          </div>
        </form>
      )}

      {/* Secrets List */}
      <div className="rounded-xl border border-neutral-200 bg-white overflow-hidden">
        <div className="px-4 py-3 border-b border-neutral-200 flex items-center justify-between">
          <div className="flex items-center gap-2 text-sm font-semibold text-neutral-900">
            <KeyRound className="h-4 w-4 text-red-600" />
            Stored Secrets ({secrets.length})
          </div>
        </div>
        {secrets.length === 0 ? (
          <div className="p-8 text-center text-sm text-neutral-500">
            No secrets stored for this scope yet.
          </div>
        ) : (
          <div className="divide-y divide-neutral-200">
            {secrets.map((s) => {
              const revealed = revealedValues[s.id];
              return (
                <div
                  key={s.id}
                  className="p-4 flex flex-col gap-3 md:flex-row md:items-center md:justify-between"
                >
                  <div className="space-y-1">
                    <div className="flex flex-wrap items-center gap-2 text-xs">
                      <span className="font-mono font-semibold text-neutral-900 text-sm">{s.name}</span>
                      <span className="rounded bg-neutral-100 px-2 py-0.5 text-red-600">
                        {s.scope}
                      </span>
                      <span className="rounded bg-neutral-100 px-2 py-0.5 text-neutral-700">
                        v{s.key_version}
                      </span>
                      <span
                        className={`rounded-full border px-2 py-0.5 ${
                          s.status === "active"
                            ? "bg-emerald-50 text-emerald-700 border-emerald-200"
                            : "bg-red-50 text-red-700 border-red-200"
                        }`}
                      >
                        {s.status}
                      </span>
                    </div>
                    {s.description && <div className="text-xs text-neutral-500">{s.description}</div>}
                    <div className="text-xs font-mono text-neutral-700">
                      Value:{" "}
                      {revealed !== undefined ? (
                        <span className="text-amber-800">{revealed}</span>
                      ) : (
                        <span>{s.masked_hint}</span>
                      )}
                    </div>
                  </div>

                  {canManage && s.status === "active" && (
                    <div className="flex flex-wrap items-center gap-2">
                      <button
                        type="button"
                        onClick={() => void handleReveal(s)}
                        className="inline-flex items-center gap-1 rounded-lg border border-neutral-300 bg-neutral-100 hover:bg-neutral-200 px-2.5 py-1.5 text-xs text-neutral-800 cursor-pointer"
                      >
                        {revealed !== undefined ? (
                          <>
                            <EyeOff className="h-3.5 w-3.5" />
                            Hide
                          </>
                        ) : (
                          <>
                            <Eye className="h-3.5 w-3.5" />
                            Reveal
                          </>
                        )}
                      </button>

                      <button
                        type="button"
                        onClick={() => {
                          setEditingSecret(s);
                          setEditValue("");
                          setEditDescription(s.description);
                        }}
                        className="rounded-lg border border-neutral-300 bg-neutral-100 hover:bg-neutral-200 px-2.5 py-1.5 text-xs text-neutral-800 cursor-pointer"
                      >
                        Update
                      </button>

                      {confirmRevokeId === s.id ? (
                        <div className="flex items-center gap-1.5">
                          <button
                            type="button"
                            onClick={() => void handleRevoke(s)}
                            className="rounded-lg bg-red-600 hover:bg-red-600 px-2.5 py-1.5 text-xs font-semibold text-white cursor-pointer"
                          >
                            Confirm Revoke
                          </button>
                          <button
                            type="button"
                            onClick={() => setConfirmRevokeId(null)}
                            className="rounded-lg border border-neutral-300 px-2 py-1.5 text-xs text-neutral-700 cursor-pointer"
                          >
                            Cancel
                          </button>
                        </div>
                      ) : (
                        <button
                          type="button"
                          onClick={() => setConfirmRevokeId(s.id)}
                          className="inline-flex items-center gap-1 rounded-lg bg-red-100 hover:bg-red-100 border border-red-200 px-2.5 py-1.5 text-xs text-red-800 cursor-pointer"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                          Revoke
                        </button>
                      )}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}
