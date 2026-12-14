import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { LogsPage } from "../features/logs/LogsPage";
import { logsApi, projectApi } from "../lib/api";

const MOCK_WORKSPACE = {
  id: "ws-1",
  name: "Platform WS",
  slug: "platform-ws",
  description: null,
  owner_id: "user-1",
  status: "active",
  role_slug: "owner",
  permissions: ["logs.read", "projects.read"],
  created_at: "2026-12-11T00:00:00Z",
  updated_at: "2026-12-11T00:00:00Z",
};

vi.mock("../app/WorkspaceContext", () => ({
  useWorkspace: () => ({
    activeWorkspace: MOCK_WORKSPACE,
    hasPermission: () => true,
  }),
}));

describe("LogsPage", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(projectApi, "list").mockResolvedValue([
      {
        id: "proj-1",
        workspace_id: "ws-1",
        name: "Core Cluster",
        slug: "core-cluster",
        environment: "prod",
        runtime_type: "kubernetes",
        primary_namespace: "app-prod",
        description: null,
        settings: {
          log_retention_days: 14,
          auto_triage_enabled: false,
          max_replicas_limit: 20,
          alert_cooldown_seconds: 300,
        },
        created_by: "user-1",
        is_active: true,
        created_at: "2026-12-11T00:00:00Z",
        updated_at: "2026-12-11T00:00:00Z",
      },
    ]);
    vi.spyOn(logsApi, "getStatus").mockResolvedValue({
      project_id: "proj-1",
      total_logs: 0,
      total_events: 0,
      loki_available: false,
      loki_status_reason: "Loki endpoint is not configured.",
      latest_collection: null,
      recent_collections: [],
    });
    vi.spyOn(logsApi, "searchLogs").mockResolvedValue({
      items: [],
      total: 0,
      limit: 25,
      offset: 0,
    });
    vi.spyOn(logsApi, "searchEvents").mockResolvedValue({
      items: [],
      total: 0,
      limit: 25,
      offset: 0,
    });
  });

  it("renders honest empty states for logs and events and shows Loki unavailable status", async () => {
    render(
      <MemoryRouter>
        <LogsPage />
      </MemoryRouter>
    );

    expect(
      await screen.findByText("Loki endpoint is not configured.")
    ).toBeInTheDocument();
    expect(
      screen.getByText(/No logs have been received for this project/i)
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Kubernetes Events/i }));
    expect(
      await screen.findByText(/No Kubernetes events have been received for this project/i)
    ).toBeInTheDocument();
  });
});
