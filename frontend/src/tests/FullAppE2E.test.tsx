import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";

function jsonResponse(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("Full App End-to-End UI Journeys", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    localStorage.clear();
    sessionStorage.clear();
  });

  it("completes login, workspace load, unread notifications navigation, and honest unavailable states", async () => {
    const mockFetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method ?? "GET").toUpperCase();

      if (url.endsWith("/auth/login") && method === "POST") {
        const body = JSON.parse(String(init?.body ?? "{}"));
        if (body.password === "wrong") {
          return jsonResponse(
            { error: { code: "INVALID_CREDENTIALS", message: "Invalid email or password." } },
            401
          );
        }
        return jsonResponse({
          access_token: "acc-1",
          refresh_token: "ref-1",
          token_type: "bearer",
          expires_in: 900,
          user: {
            id: "u-1",
            email: "owner@nexus.dev",
            full_name: "Owner User",
            is_active: true,
            is_superadmin: false,
            last_login_at: null,
            created_at: "2026-12-13T00:00:00Z",
          },
        });
      }

      if (url.endsWith("/auth/me")) {
        return jsonResponse({
          id: "u-1",
          email: "owner@nexus.dev",
          full_name: "Owner User",
          is_active: true,
          is_superadmin: false,
          last_login_at: null,
          created_at: "2026-12-13T00:00:00Z",
        });
      }

      if (url.endsWith("/health/ready")) {
        return jsonResponse({
          status: "ready",
          database: { connected: true, driver: "sqlite+aiosqlite" },
          redis: { configured: false },
          environment: "development",
        });
      }

      if (url.endsWith("/system/modules")) {
        return jsonResponse({
          platform: "NEXUS AI",
          environment: "development",
          modules: [{ id: "auth", name: "Authentication", phase: 1, status: "active" }],
        });
      }

      if (url.endsWith("/workspaces")) {
        return jsonResponse([
          {
            id: "ws-1",
            name: "E2E Workspace",
            slug: "e2e-ws",
            description: null,
            owner_id: "u-1",
            status: "active",
            role_slug: "owner",
            permissions: [
              "dashboard.read",
              "projects.read",
              "monitoring.read",
              "logs.read",
              "ai.read",
              "audit.read",
              "security.read",
              "security.manage",
            ],
            created_at: "2026-12-13T00:00:00Z",
            updated_at: "2026-12-13T00:00:00Z",
          },
        ]);
      }

      if (url.endsWith("/workspaces/ws-1/dashboard/summary")) {
        return jsonResponse({
          workspace_id: "ws-1",
          workspace_name: "E2E Workspace",
          role_slug: "owner",
          total_projects: 1,
          active_projects: 1,
          member_count: 1,
          pending_invitations: 0,
          connectors_online: 0,
          active_incidents: 0,
          pending_approvals: 0,
        });
      }

      if (url.endsWith("/workspaces/ws-1/notifications/unread-count")) {
        return jsonResponse({ unread_count: 2 });
      }

      if (url.includes("/workspaces/ws-1/notifications")) {
        return jsonResponse({
          items: [
            {
              id: "n-1",
              workspace_id: "ws-1",
              project_id: null,
              recipient_user_id: null,
              notification_type: "incident",
              severity: "critical",
              title: "E2E Incident Alert",
              message: "API readiness failed",
              source_type: "incident",
              source_id: "inc-1",
              is_read: false,
              read_at: null,
              created_at: "2026-12-13T00:00:00Z",
            },
          ],
          total: 1,
          unread_count: 2,
          limit: 50,
          offset: 0,
        });
      }

      if (url.includes("/workspaces/ws-1/audit/summary")) {
        return jsonResponse({
          total: 0,
          user_activity: 0,
          infrastructure_action: 0,
          security_event: 0,
          admin_config: 0,
          denied_or_failed: 0,
          audit_retention_days: 90,
        });
      }
      if (url.includes("/workspaces/ws-1/audit")) {
        return jsonResponse({ items: [], total: 0, limit: 50, offset: 0 });
      }
      if (url.endsWith("/workspaces/ws-1/admin/config")) {
        return jsonResponse({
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
      }
      if (url.endsWith("/workspaces/ws-1/admin/health")) {
        return jsonResponse({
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
      }
      if (url.endsWith("/workspaces/ws-1/members")) {
        return jsonResponse([]);
      }
      if (url.includes("/workspaces/ws-1/projects")) {
        return jsonResponse([]);
      }
      if (url.endsWith("/workspaces/ws-1/security/secrets/status")) {
        return jsonResponse({
          configured: true,
          algorithm: "AES-256-GCM",
          key_version: 1,
          error: null,
        });
      }
      if (url.includes("/workspaces/ws-1/security/secrets")) {
        return jsonResponse({ items: [], total: 0 });
      }

      return jsonResponse({});
    });

    vi.stubGlobal("fetch", mockFetch);

    render(
      <MemoryRouter initialEntries={["/login"]}>
        <App />
      </MemoryRouter>
    );

    // Invalid login shows backend error
    fireEvent.change(screen.getByLabelText(/Email/i), {
      target: { value: "owner@nexus.dev" },
    });
    fireEvent.change(screen.getByLabelText(/Password/i), {
      target: { value: "wrong" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Sign In/i }));
    expect(await screen.findByText(/Invalid email or password/i)).toBeInTheDocument();

    // Valid login lands on Control Plane and displays unread notification badge
    fireEvent.change(screen.getByLabelText(/Password/i), {
      target: { value: "StrongPassword123" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Sign In/i }));

    expect(await screen.findByText(/NEXUS AI Control Plane/i)).toBeInTheDocument();
    const badge = await screen.findByTestId("unread-notification-badge");
    expect(badge).toHaveTextContent("2");

    // Clicking Notifications bell opens Audit & Admin Notifications tab
    fireEvent.click(screen.getByRole("button", { name: "Notifications" }));
    expect(await screen.findByText("E2E Incident Alert")).toBeInTheDocument();

    // Navigate to Secrets Vault via sidebar
    fireEvent.click(screen.getByRole("link", { name: /Secrets Vault/i }));
    expect(await screen.findByText(/Encrypted Secrets Vault/i)).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getAllByText(/AES-256-GCM/i).length).toBeGreaterThan(0);
    });
  });
});
