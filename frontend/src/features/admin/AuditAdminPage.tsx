import {
  Bell,
  CheckCheck,
  Download,
  Lock,
  RefreshCw,
  Server,
  Settings,
  ShieldCheck,
  Users,
} from "lucide-react";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router-dom";
import { useWorkspace } from "../../app/WorkspaceContext";
import {
  adminApi,
  auditApi,
  notificationsApi,
  workspaceApi,
  type AuditRecordItem,
  type AuditSummary,
  type NotificationItem,
  type SystemHealthStatus,
  type WorkspaceConfig,
  type WorkspaceMember,
} from "../../lib/api";

type TabId = "audit" | "notifications" | "admin";

export function AuditAdminPage() {
  const { activeWorkspace, hasPermission } = useWorkspace();
  const [searchParams] = useSearchParams();
  const workspaceId = activeWorkspace?.id ?? "";

  const paramTab = searchParams.get("tab");
  const initialTab: TabId =
    paramTab === "notifications" || paramTab === "admin" ? paramTab : "audit";
  const [tab, setTab] = useState<TabId>(initialTab);

  useEffect(() => {
    if (paramTab === "notifications" || paramTab === "admin" || paramTab === "audit") {
      setTab(paramTab);
    }
  }, [paramTab]);
  const [auditSummary, setAuditSummary] = useState<AuditSummary | null>(null);
  const [auditItems, setAuditItems] = useState<AuditRecordItem[]>([]);
  const [categoryFilter, setCategoryFilter] = useState("");
  const [searchQuery, setSearchQuery] = useState("");

  const [notifications, setNotifications] = useState<NotificationItem[]>([]);
  const [unreadCount, setUnreadCount] = useState(0);
  const [unreadOnly, setUnreadOnly] = useState(false);

  const [config, setConfig] = useState<WorkspaceConfig | null>(null);
  const [health, setHealth] = useState<SystemHealthStatus | null>(null);
  const [members, setMembers] = useState<WorkspaceMember[]>([]);

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const canReadAudit = hasPermission("audit.read");
  const canExportAudit = hasPermission("audit.export");
  const canReadSecurity = hasPermission("security.read");
  const canManageSecurity = hasPermission("security.manage");
  const canManageMembers = hasPermission("members.manage");

  const loadData = useCallback(async () => {
    if (!workspaceId) return;
    setLoading(true);
    setError(null);
    try {
      const notifRes = await notificationsApi.list(workspaceId, {
        unread_only: unreadOnly,
        limit: 50,
      });
      setNotifications(notifRes.items);
      setUnreadCount(notifRes.unread_count);

      if (canReadAudit) {
        const [sum, list] = await Promise.all([
          auditApi.getSummary(workspaceId),
          auditApi.list(workspaceId, {
            category: categoryFilter || undefined,
            q: searchQuery || undefined,
            limit: 50,
          }),
        ]);
        setAuditSummary(sum);
        setAuditItems(list.items);
      }

      if (canReadSecurity) {
        const [cfg, sys, mems] = await Promise.all([
          adminApi.getConfig(workspaceId),
          adminApi.getHealth(workspaceId),
          workspaceApi.listMembers(workspaceId),
        ]);
        setConfig(cfg);
        setHealth(sys);
        setMembers(mems);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load audit and admin data");
    } finally {
      setLoading(false);
    }
  }, [workspaceId, categoryFilter, searchQuery, unreadOnly, canReadAudit, canReadSecurity]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  async function handleExport() {
    if (!workspaceId) return;
    try {
      const exported = await auditApi.exportRecords(workspaceId, categoryFilter || undefined);
      setNotice(`Exported ${exported.length} scoped audit records.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to export audit records");
    }
  }

  async function handleMarkRead(id: string) {
    if (!workspaceId) return;
    try {
      await notificationsApi.markRead(workspaceId, id);
      await loadData();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to mark notification read");
    }
  }

  async function handleMarkAllRead() {
    if (!workspaceId) return;
    try {
      const res = await notificationsApi.markAllRead(workspaceId);
      setNotice(`Marked ${res.marked_read} notifications as read.`);
      await loadData();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to mark notifications read");
    }
  }

  async function handleSaveConfig(e: FormEvent) {
    e.preventDefault();
    if (!workspaceId || !config) return;
    setError(null);
    setNotice(null);
    try {
      const updated = await adminApi.updateConfig(workspaceId, {
        approval_ttl_minutes: config.approval_ttl_minutes,
        prevent_self_approval: config.prevent_self_approval,
        incident_auto_create: config.incident_auto_create,
        incident_auto_resolve: config.incident_auto_resolve,
        notify_on_incident: config.notify_on_incident,
        notify_on_approval: config.notify_on_approval,
        audit_retention_days: config.audit_retention_days,
      });
      setConfig(updated);
      setNotice("Workspace configuration saved and recorded in audit log.");
      await loadData();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update workspace configuration");
    }
  }

  async function handleToggleMember(member: WorkspaceMember) {
    if (!workspaceId) return;
    const nextStatus = member.status === "active" ? "suspended" : "active";
    setError(null);
    setNotice(null);
    try {
      await adminApi.updateMemberStatus(workspaceId, member.id, nextStatus);
      setNotice(`Updated ${member.email} status to '${nextStatus}'.`);
      await loadData();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update member status");
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl font-semibold text-neutral-900">Audit, Notifications & Admin</h1>
          <p className="text-sm text-neutral-500 mt-1">
            Append-only security/infrastructure audit history, operational notifications, and
            workspace governance.
          </p>
        </div>

        <button
          type="button"
          onClick={() => void loadData()}
          disabled={loading}
          className="inline-flex items-center gap-2 rounded-lg border border-neutral-300 bg-white px-3 py-2 text-xs font-medium text-neutral-800 hover:bg-neutral-100 cursor-pointer"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          Refresh
        </button>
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

      {/* Tabs */}
      <div className="flex flex-wrap gap-2 border-b border-neutral-200 pb-3">
        <button
          type="button"
          onClick={() => setTab("audit")}
          className={`inline-flex items-center gap-2 rounded-lg px-3.5 py-2 text-xs font-medium border cursor-pointer ${
            tab === "audit"
              ? "bg-red-100 text-red-600 border-red-300"
              : "bg-white text-neutral-500 border-neutral-200 hover:text-neutral-900"
          }`}
        >
          <Lock className="h-3.5 w-3.5" />
          Audit History
        </button>
        <button
          type="button"
          onClick={() => setTab("notifications")}
          className={`inline-flex items-center gap-2 rounded-lg px-3.5 py-2 text-xs font-medium border cursor-pointer ${
            tab === "notifications"
              ? "bg-red-100 text-red-600 border-red-300"
              : "bg-white text-neutral-500 border-neutral-200 hover:text-neutral-900"
          }`}
        >
          <Bell className="h-3.5 w-3.5" />
          Notifications ({unreadCount} unread)
        </button>
        <button
          type="button"
          onClick={() => setTab("admin")}
          className={`inline-flex items-center gap-2 rounded-lg px-3.5 py-2 text-xs font-medium border cursor-pointer ${
            tab === "admin"
              ? "bg-red-100 text-red-600 border-red-300"
              : "bg-white text-neutral-500 border-neutral-200 hover:text-neutral-900"
          }`}
        >
          <Settings className="h-3.5 w-3.5" />
          Administration & Health
        </button>
      </div>

      {/* Audit Tab */}
      {tab === "audit" && (
        <div className="space-y-4">
          {!canReadAudit ? (
            <div className="rounded-xl border border-neutral-200 bg-white p-6 text-sm text-neutral-500">
              You lack the <code>audit.read</code> permission required to inspect workspace audit
              logs.
            </div>
          ) : (
            <>
              <div className="grid grid-cols-2 gap-4 lg:grid-cols-5">
                <div className="rounded-xl border border-neutral-200 bg-white p-4">
                  <div className="text-xs text-neutral-500">Total Events</div>
                  <div className="mt-1 text-2xl font-semibold text-neutral-900">
                    {auditSummary?.total ?? 0}
                  </div>
                </div>
                <div className="rounded-xl border border-neutral-200 bg-white p-4">
                  <div className="text-xs text-neutral-500">Security Events</div>
                  <div className="mt-1 text-2xl font-semibold text-amber-800">
                    {auditSummary?.security_event ?? 0}
                  </div>
                </div>
                <div className="rounded-xl border border-neutral-200 bg-white p-4">
                  <div className="text-xs text-neutral-500">Infra Actions</div>
                  <div className="mt-1 text-2xl font-semibold text-red-600">
                    {auditSummary?.infrastructure_action ?? 0}
                  </div>
                </div>
                <div className="rounded-xl border border-neutral-200 bg-white p-4">
                  <div className="text-xs text-neutral-500">User Activity</div>
                  <div className="mt-1 text-2xl font-semibold text-emerald-700">
                    {auditSummary?.user_activity ?? 0}
                  </div>
                </div>
                <div className="rounded-xl border border-neutral-200 bg-white p-4">
                  <div className="text-xs text-neutral-500">Admin Config</div>
                  <div className="mt-1 text-2xl font-semibold text-neutral-800">
                    {auditSummary?.admin_config ?? 0}
                  </div>
                </div>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="flex flex-wrap items-center gap-2">
                  {[
                    "",
                    "security_event",
                    "infrastructure_action",
                    "user_activity",
                    "admin_config",
                  ].map((cat) => (
                    <button
                      key={cat || "all"}
                      type="button"
                      onClick={() => setCategoryFilter(cat)}
                      className={`rounded-lg px-3 py-1.5 text-xs font-medium border cursor-pointer ${
                        categoryFilter === cat
                          ? "bg-red-100 text-red-600 border-red-300"
                          : "bg-white text-neutral-500 border-neutral-200"
                      }`}
                    >
                      {cat ? cat.replace("_", " ") : "All"}
                    </button>
                  ))}
                </div>
                <div className="flex items-center gap-2">
                  <input
                    type="text"
                    value={searchQuery}
                    onChange={(e) => setSearchQuery(e.target.value)}
                    placeholder="Search audit events..."
                    className="rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-1.5 text-xs text-neutral-900"
                  />
                  {canExportAudit && (
                    <button
                      type="button"
                      onClick={() => void handleExport()}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-neutral-300 bg-white px-3 py-1.5 text-xs text-neutral-800 hover:bg-neutral-100 cursor-pointer"
                    >
                      <Download className="h-3.5 w-3.5" />
                      Export JSON
                    </button>
                  )}
                </div>
              </div>

              <div className="rounded-xl border border-neutral-200 bg-white overflow-hidden">
                {auditItems.length === 0 ? (
                  <div className="p-8 text-center text-sm text-neutral-500">
                    No audit records recorded yet for this workspace.
                  </div>
                ) : (
                  <div className="divide-y divide-neutral-200">
                    {auditItems.map((rec) => (
                      <div key={rec.id} className="p-4 flex items-start justify-between gap-4">
                        <div className="space-y-1">
                          <div className="flex items-center gap-2 text-xs">
                            <span className="font-mono text-red-600">{rec.event_type}</span>
                            <span className="rounded bg-neutral-100 px-2 py-0.5 text-[11px] text-neutral-700">
                              {rec.category}
                            </span>
                            <span className="text-neutral-500">{rec.outcome}</span>
                          </div>
                          <div className="text-sm text-neutral-800">{rec.summary}</div>
                        </div>
                        <span className="text-xs text-neutral-500 shrink-0">
                          {new Date(rec.created_at).toLocaleString()}
                        </span>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </>
          )}
        </div>
      )}

      {/* Notifications Tab */}
      {tab === "notifications" && (
        <div className="space-y-4">
          <div className="flex items-center justify-between">
            <label className="inline-flex items-center gap-2 text-xs text-neutral-700 cursor-pointer">
              <input
                type="checkbox"
                checked={unreadOnly}
                onChange={(e) => setUnreadOnly(e.target.checked)}
              />
              Unread only
            </label>
            <button
              type="button"
              onClick={() => void handleMarkAllRead()}
              className="inline-flex items-center gap-1.5 rounded-lg border border-neutral-300 bg-white px-3 py-1.5 text-xs text-neutral-800 hover:bg-neutral-100 cursor-pointer"
            >
              <CheckCheck className="h-3.5 w-3.5" />
              Mark All Read
            </button>
          </div>

          <div className="rounded-xl border border-neutral-200 bg-white overflow-hidden">
            {notifications.length === 0 ? (
              <div className="p-8 text-center text-sm text-neutral-500">
                No notifications available.
              </div>
            ) : (
              <div className="divide-y divide-neutral-200">
                {notifications.map((n) => (
                  <div
                    key={n.id}
                    className={`p-4 flex items-start justify-between gap-4 ${
                      n.is_read ? "opacity-65" : "bg-white"
                    }`}
                  >
                    <div className="space-y-1">
                      <div className="flex items-center gap-2 text-xs">
                        <span className="font-semibold text-neutral-900">{n.title}</span>
                        <span className="rounded bg-neutral-100 px-2 py-0.5 text-[11px] text-red-600">
                          {n.notification_type}
                        </span>
                        <span className="text-neutral-500">{n.severity}</span>
                      </div>
                      <div className="text-sm text-neutral-700">{n.message}</div>
                    </div>
                    {!n.is_read && (
                      <button
                        type="button"
                        onClick={() => void handleMarkRead(n.id)}
                        className="rounded-lg border border-neutral-300 bg-neutral-100 px-2.5 py-1 text-xs text-neutral-800 hover:bg-neutral-200 cursor-pointer shrink-0"
                      >
                        Mark Read
                      </button>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {/* Administration & Health Tab */}
      {tab === "admin" && (
        <div className="grid grid-cols-1 gap-6 xl:grid-cols-12">
          <div className="xl:col-span-6 space-y-4">
            <div className="rounded-xl border border-neutral-200 bg-white p-5 space-y-3">
              <div className="flex items-center gap-2 text-sm font-semibold text-neutral-900">
                <Server className="h-4 w-4 text-red-600" />
                System Health & Integrations
              </div>
              {!health ? (
                <p className="text-xs text-neutral-500">
                  Requires <code>security.read</code> permission.
                </p>
              ) : (
                <div className="grid grid-cols-2 gap-2 text-xs">
                  <div className="rounded bg-neutral-50 p-2.5 border border-neutral-200">
                    Environment: <strong className="text-neutral-900">{health.environment}</strong>
                  </div>
                  <div className="rounded bg-neutral-50 p-2.5 border border-neutral-200">
                    Database:{" "}
                    <strong className="text-emerald-700">
                      {health.database_connected ? health.database_dialect : "Disconnected"}
                    </strong>
                  </div>
                  <div className="rounded bg-neutral-50 p-2.5 border border-neutral-200">
                    AI Provider:{" "}
                    <strong>{health.ai_provider_configured ? "Configured" : "Unavailable"}</strong>
                  </div>
                  <div className="rounded bg-neutral-50 p-2.5 border border-neutral-200">
                    Prometheus:{" "}
                    <strong>{health.prometheus_configured ? "Configured" : "Unavailable"}</strong>
                  </div>
                  <div className="rounded bg-neutral-50 p-2.5 border border-neutral-200">
                    Loki: <strong>{health.loki_configured ? "Configured" : "Unavailable"}</strong>
                  </div>
                  <div className="rounded bg-neutral-50 p-2.5 border border-neutral-200">
                    Rate Limiting:{" "}
                    <strong>{health.rate_limiting_enabled ? "Enabled" : "Disabled"}</strong>
                  </div>
                </div>
              )}
            </div>

            {config && (
              <form
                onSubmit={handleSaveConfig}
                className="rounded-xl border border-neutral-200 bg-white p-5 space-y-4"
              >
                <div className="flex items-center gap-2 text-sm font-semibold text-neutral-900">
                  <ShieldCheck className="h-4 w-4 text-red-600" />
                  Workspace Governance Configuration
                </div>
                <div className="grid grid-cols-2 gap-4 text-xs">
                  <label className="block text-neutral-700">
                    Approval TTL (minutes)
                    <input
                      type="number"
                      min={5}
                      max={10080}
                      disabled={!canManageSecurity}
                      value={config.approval_ttl_minutes}
                      onChange={(e) =>
                        setConfig({ ...config, approval_ttl_minutes: Number(e.target.value) })
                      }
                      className="mt-1 w-full rounded border border-neutral-300 bg-neutral-50 px-2.5 py-1.5 text-neutral-900"
                    />
                  </label>
                  <label className="block text-neutral-700">
                    Audit Retention (days)
                    <input
                      type="number"
                      min={7}
                      max={3650}
                      disabled={!canManageSecurity}
                      value={config.audit_retention_days}
                      onChange={(e) =>
                        setConfig({ ...config, audit_retention_days: Number(e.target.value) })
                      }
                      className="mt-1 w-full rounded border border-neutral-300 bg-neutral-50 px-2.5 py-1.5 text-neutral-900"
                    />
                  </label>
                </div>
                <div className="space-y-2 text-xs text-neutral-700">
                  <label className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      disabled={!canManageSecurity}
                      checked={config.prevent_self_approval}
                      onChange={(e) =>
                        setConfig({ ...config, prevent_self_approval: e.target.checked })
                      }
                    />
                    Enforce Separation of Duties (prevent self-approval)
                  </label>
                  <label className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      disabled={!canManageSecurity}
                      checked={config.notify_on_incident}
                      onChange={(e) =>
                        setConfig({ ...config, notify_on_incident: e.target.checked })
                      }
                    />
                    Emit Incident Notifications
                  </label>
                  <label className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      disabled={!canManageSecurity}
                      checked={config.notify_on_approval}
                      onChange={(e) =>
                        setConfig({ ...config, notify_on_approval: e.target.checked })
                      }
                    />
                    Emit Approval Notifications
                  </label>
                </div>
                {canManageSecurity && (
                  <button
                    type="submit"
                    className="rounded-lg bg-red-700 hover:bg-red-600 px-4 py-2 text-xs font-semibold text-neutral-900 cursor-pointer"
                  >
                    Save Configuration
                  </button>
                )}
              </form>
            )}
          </div>

          <div className="xl:col-span-6 rounded-xl border border-neutral-200 bg-white p-5 space-y-3">
            <div className="flex items-center gap-2 text-sm font-semibold text-neutral-900">
              <Users className="h-4 w-4 text-red-600" />
              Workspace Member Administration ({members.length})
            </div>
            <div className="divide-y divide-neutral-200">
              {members.map((m) => (
                <div key={m.id} className="py-3 flex items-center justify-between gap-3 text-xs">
                  <div>
                    <div className="font-medium text-neutral-900">{m.full_name}</div>
                    <div className="text-neutral-500">
                      {m.email} • {m.role_slug} • status: <strong>{m.status}</strong>
                    </div>
                  </div>
                  {canManageMembers && (
                    <button
                      type="button"
                      onClick={() => void handleToggleMember(m)}
                      className="rounded-lg border border-neutral-300 bg-neutral-100 hover:bg-neutral-200 px-3 py-1.5 text-xs text-neutral-800 cursor-pointer"
                    >
                      {m.status === "active" ? "Suspend" : "Activate"}
                    </button>
                  )}
                </div>
              ))}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
