import {
  Activity,
  Bell,
  Bot,
  CheckCircle2,
  FileText,
  FolderKanban,
  Layers,
  LayoutDashboard,
  Link2,
  Lock,
  LogOut,
  Menu,
  Rocket,
  Scaling,
  ShieldAlert,
  ShieldCheck,
  User as UserIcon,
  X,
} from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { NavLink, useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "../app/AuthContext";
import { useWorkspace } from "../app/WorkspaceContext";
import { notificationsApi, systemApi, type HealthReadyResponse } from "../lib/api";

interface NavItem {
  to: string;
  label: string;
  icon: ReactNode;
  badge?: string;
}

const NAV_ITEMS: NavItem[] = [
  { to: "/", label: "Control Plane", icon: <LayoutDashboard className="h-4 w-4" />, badge: "Live" },
  { to: "/workspaces", label: "Workspaces & RBAC", icon: <Layers className="h-4 w-4" />, badge: "Live" },
  { to: "/projects", label: "Projects", icon: <FolderKanban className="h-4 w-4" />, badge: "Live" },
  { to: "/connections", label: "Connections", icon: <Link2 className="h-4 w-4" />, badge: "Live" },
  { to: "/deployments", label: "Deployments & Rollbacks", icon: <Rocket className="h-4 w-4" />, badge: "Live" },
  { to: "/operations", label: "Scaling & Operations", icon: <Scaling className="h-4 w-4" />, badge: "Live" },
  { to: "/monitoring", label: "Monitoring & Alerts", icon: <Activity className="h-4 w-4" />, badge: "Live" },
  { to: "/logs", label: "Centralized Logs", icon: <FileText className="h-4 w-4" />, badge: "Live" },
  { to: "/ai-agent", label: "LangGraph AI Agent", icon: <Bot className="h-4 w-4" />, badge: "Live" },
  { to: "/incidents", label: "Incidents", icon: <ShieldAlert className="h-4 w-4" />, badge: "Live" },
  { to: "/approvals", label: "Approvals", icon: <CheckCircle2 className="h-4 w-4" />, badge: "Live" },
  { to: "/executions", label: "Executions", icon: <Activity className="h-4 w-4" />, badge: "Live" },
  { to: "/audit-admin", label: "Audit & Admin", icon: <Lock className="h-4 w-4" />, badge: "Live" },
  { to: "/secrets", label: "Secrets Vault", icon: <ShieldCheck className="h-4 w-4" />, badge: "Live" },
  { to: "/profile", label: "Identity & Session", icon: <UserIcon className="h-4 w-4" />, badge: "Live" },
];

export function AppShell({ children }: { children: ReactNode }) {
  const { user, logout } = useAuth();
  const { workspaces, activeWorkspace, selectWorkspace } = useWorkspace();
  const navigate = useNavigate();
  const location = useLocation();
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [health, setHealth] = useState<HealthReadyResponse | null>(null);
  const [healthError, setHealthError] = useState(false);
  const [unreadCount, setUnreadCount] = useState<number>(0);
  const activeWorkspaceId = activeWorkspace?.id ?? "";

  useEffect(() => {
    let active = true;
    async function pollHealth() {
      try {
        const res = await systemApi.getHealthReady();
        if (active) {
          setHealth(res);
          setHealthError(false);
        }
      } catch {
        if (active) setHealthError(true);
      }
    }
    void pollHealth();
    const timer = window.setInterval(pollHealth, 15000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, []);

  useEffect(() => {
    let active = true;
    async function loadUnread() {
      if (!activeWorkspaceId) {
        if (active) setUnreadCount(0);
        return;
      }
      try {
        const res = await notificationsApi.getUnreadCount(activeWorkspaceId);
        if (active) setUnreadCount(res.unread_count);
      } catch {
        // Keep navigation resilient when notification endpoint is unavailable
      }
    }
    void loadUnread();
    const timer = window.setInterval(loadUnread, 30000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [activeWorkspaceId, location.pathname]);

  async function handleLogout() {
    await logout();
    navigate("/login");
  }

  return (
    <div className="min-h-screen bg-neutral-50 text-neutral-900 flex">
      {sidebarOpen && (
        <div
          className="fixed inset-0 z-30 bg-neutral-900/30 backdrop-blur-xs lg:hidden"
          onClick={() => setSidebarOpen(false)}
        />
      )}

      <aside
        className={`fixed inset-y-0 left-0 z-40 w-72 border-r border-neutral-200 bg-white flex flex-col transition-transform duration-200 lg:static lg:translate-x-0 ${
          sidebarOpen ? "translate-x-0" : "-translate-x-full"
        }`}
      >
        <div className="h-16 px-5 border-b border-neutral-200 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="h-9 w-9 rounded-lg bg-red-50 border border-red-200 flex items-center justify-center text-red-600">
              <ShieldCheck className="h-5 w-5" />
            </div>
            <div>
              <div className="text-sm font-semibold tracking-wide text-neutral-900">NEXUS AI</div>
              <div className="text-[11px] text-neutral-500">DevOps Control Plane</div>
            </div>
          </div>
          <button
            type="button"
            onClick={() => setSidebarOpen(false)}
            className="lg:hidden text-neutral-500 hover:text-neutral-900"
            aria-label="Close navigation"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <div className="px-3 pt-3 pb-2 border-b border-neutral-200">
          <label className="block text-[10px] uppercase tracking-wider text-neutral-500 px-1 mb-1">
            Active Workspace
          </label>
          {workspaces.length > 0 ? (
            <select
              aria-label="Active workspace"
              value={activeWorkspace?.id ?? ""}
              onChange={(e) => selectWorkspace(e.target.value)}
              className="w-full rounded-lg border border-neutral-300 bg-neutral-50 px-2.5 py-1.5 text-xs text-neutral-800 focus:border-red-600 focus:outline-none"
            >
              {workspaces.map((ws) => (
                <option key={ws.id} value={ws.id}>
                  {ws.name} ({ws.role_slug})
                </option>
              ))}
            </select>
          ) : (
            <button
              type="button"
              onClick={() => navigate("/workspaces")}
              className="w-full rounded-lg border border-dashed border-neutral-300 px-2.5 py-1.5 text-xs text-red-600 hover:bg-neutral-100 text-left cursor-pointer"
            >
              + Create Workspace
            </button>
          )}
        </div>

        <nav className="flex-1 overflow-y-auto px-3 py-4 space-y-1">
          {NAV_ITEMS.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.to === "/"}
              onClick={() => setSidebarOpen(false)}
              className={({ isActive }) =>
                `flex items-center justify-between px-3 py-2 rounded-lg text-sm transition-colors ${
                  isActive
                    ? "bg-red-50 text-red-600 border border-red-200"
                    : "text-neutral-700 hover:bg-neutral-100 hover:text-neutral-900 border border-transparent"
                }`
              }
            >
              <span className="flex items-center gap-2.5 truncate">
                {item.icon}
                <span className="truncate">{item.label}</span>
              </span>
              {item.badge && (
                <span
                  className={`text-[10px] font-medium px-1.5 py-0.5 rounded ${
                    item.badge === "Live"
                      ? "bg-emerald-50 text-emerald-700 border border-emerald-200"
                      : "bg-neutral-100 text-neutral-500 border border-neutral-300"
                  }`}
                >
                  {item.badge}
                </span>
              )}
            </NavLink>
          ))}
        </nav>

        <div className="p-4 border-t border-neutral-200 space-y-3">
          <div className="rounded-lg bg-neutral-900/30 border border-neutral-200 px-3 py-2.5">
            <div className="text-xs font-medium text-neutral-800 truncate">{user?.full_name}</div>
            <div className="text-[11px] text-neutral-500 truncate">{user?.email}</div>
          </div>
          <button
            type="button"
            onClick={handleLogout}
            className="w-full flex items-center justify-center gap-2 rounded-lg border border-neutral-300 bg-neutral-100 hover:bg-neutral-100 px-3 py-2 text-xs font-medium text-neutral-800 transition-colors cursor-pointer"
          >
            <LogOut className="h-3.5 w-3.5" />
            Sign Out
          </button>
        </div>
      </aside>

      <div className="flex-1 flex flex-col min-w-0">
        <header className="h-16 border-b border-neutral-200 bg-white backdrop-blur-xs px-4 lg:px-8 flex items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={() => setSidebarOpen(true)}
              className="lg:hidden rounded-lg p-2 text-neutral-700 hover:bg-neutral-100"
              aria-label="Open navigation"
            >
              <Menu className="h-5 w-5" />
            </button>
            <span className="text-xs font-mono uppercase tracking-wider text-neutral-500">
              Modular Monolith • Phase 15 Active
            </span>
          </div>

          <div className="flex items-center gap-3">
            {activeWorkspaceId && (
              <button
                type="button"
                aria-label="Notifications"
                onClick={() => navigate("/audit-admin?tab=notifications")}
                className="relative inline-flex items-center gap-1.5 rounded-lg border border-neutral-300 bg-white hover:bg-neutral-100 px-2.5 py-1.5 text-xs text-neutral-800 transition-colors cursor-pointer"
              >
                <Bell className="h-4 w-4 text-red-600" />
                {unreadCount > 0 && (
                  <span
                    data-testid="unread-notification-badge"
                    className="inline-flex items-center justify-center rounded-full bg-red-600 text-neutral-900 font-semibold text-[10px] min-w-[18px] h-[18px] px-1"
                  >
                    {unreadCount > 99 ? "99+" : unreadCount}
                  </span>
                )}
              </button>
            )}
            <div
              className={`inline-flex items-center gap-2 rounded-full px-3 py-1 text-xs font-medium border ${
                healthError || !health?.database.connected
                  ? "bg-red-50 text-red-700 border-red-200"
                  : "bg-emerald-50 text-emerald-700 border-emerald-200"
              }`}
            >
              <span
                className={`h-2 w-2 rounded-full ${
                  healthError || !health?.database.connected ? "bg-red-600" : "bg-emerald-400"
                }`}
              />
              {healthError
                ? "Backend Unreachable"
                : health?.database.connected
                  ? `API Ready (${health.database.driver.split("+")[0]})`
                  : "Database Degraded"}
            </div>
          </div>
        </header>

        <main className="flex-1 p-4 lg:p-8 max-w-7xl w-full mx-auto">{children}</main>
      </div>
    </div>
  );
}
