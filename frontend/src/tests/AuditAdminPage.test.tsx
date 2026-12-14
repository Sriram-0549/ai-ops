import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AuditAdminPage } from "../features/admin/AuditAdminPage";
import { adminApi, auditApi, notificationsApi, workspaceApi } from "../lib/api";

const MOCK_WORKSPACE = {
  id: "ws-1",
  name: "Platform WS",
  slug: "platform-ws",
  description: null,
  owner_id: "user-1",
  status: "active",
  role_slug: "owner",
  permissions: [
    "audit.read",
    "audit.export",
    "security.read",
    "security.manage",
    "members.read",
    "members.manage",
    "dashboard.read",
  ],
  created_at: "2026-12-11T00:00:00Z",
  updated_at: "2026-12-11T00:00:00Z",
};

vi.mock("../app/WorkspaceContext", () => ({
  useWorkspace: () => ({
    activeWorkspace: MOCK_WORKSPACE,
    hasPermission: (perm: string) => MOCK_WORKSPACE.permissions.includes(perm),
  }),
}));

describe("AuditAdminPage", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(auditApi, "getSummary").mockResolvedValue({
      total: 2,
      user_activity: 1,
      infrastructure_action: 1,
      security_event: 0,
      admin_config: 0,
      denied_or_failed: 0,
    });
    vi.spyOn(auditApi, "list").mockResolvedValue({
      items: [
        {
          id: "aud-1",
          workspace_id: "ws-1",
          project_id: "proj-1",
          category: "infrastructure_action",
          event_type: "execution_succeeded",
          actor_type: "user",
          actor_id: "user-1",
          target_type: "execution_job",
          target_id: "exec-1",
          outcome: "success",
          correlation_id: null,
          summary: "Execution 'k8s.rollout_restart' finished with status 'succeeded'.",
          metadata_json: {},
          created_at: "2026-12-11T00:00:00Z",
        },
      ],
      total: 1,
      limit: 50,
      offset: 0,
    });
    vi.spyOn(notificationsApi, "list").mockResolvedValue({
      items: [
        {
          id: "notif-1",
          workspace_id: "ws-1",
          project_id: "proj-1",
          recipient_user_id: null,
          notification_type: "incident",
          severity: "critical",
          title: "Incident INC-0001 Opened",
          message: "DB pool exhausted",
          source_type: "incident",
          source_id: "inc-1",
          is_read: false,
          read_at: null,
          created_at: "2026-12-11T00:00:00Z",
        },
      ],
      total: 1,
      unread_count: 1,
      limit: 50,
      offset: 0,
    });
    vi.spyOn(adminApi, "getConfig").mockResolvedValue({
      workspace_id: "ws-1",
      approval_ttl_minutes: 60,
      prevent_self_approval: true,
      incident_auto_create: true,
      incident_auto_resolve: true,
      notify_on_incident: true,
      notify_on_approval: true,
      audit_retention_days: 90,
      updated_by: null,
      updated_at: null,
    });
    vi.spyOn(adminApi, "getHealth").mockResolvedValue({
      environment: "development",
      database_connected: true,
      database_dialect: "sqlite",
      redis_configured: false,
      ai_provider_configured: false,
      prometheus_configured: false,
      loki_configured: false,
      rate_limiting_enabled: true,
      default_approval_ttl_minutes: 60,
      prevent_self_approval: true,
    });
    vi.spyOn(workspaceApi, "listMembers").mockResolvedValue([]);
  });

  it("renders audit records, notifications tab, and admin health tab", async () => {
    render(
      <MemoryRouter>
        <AuditAdminPage />
      </MemoryRouter>
    );

    expect(await screen.findByText("Audit, Notifications & Admin")).toBeInTheDocument();
    expect(await screen.findByText(/execution_succeeded/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Notifications/i }));
    expect(await screen.findByText("Incident INC-0001 Opened")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Administration & Health/i }));
    expect(await screen.findByText(/System Health & Integrations/i)).toBeInTheDocument();
    expect(await screen.findByText(/sqlite/i)).toBeInTheDocument();
  });
});
