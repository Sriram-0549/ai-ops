import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { IncidentsPage } from "../features/incidents/IncidentsPage";
import { incidentsApi, projectApi, workspaceApi } from "../lib/api";

const MOCK_WORKSPACE = {
  id: "ws-1",
  name: "Platform WS",
  slug: "platform-ws",
  description: null,
  owner_id: "user-1",
  status: "active",
  role_slug: "owner",
  permissions: [
    "incidents.read",
    "incidents.write",
    "incidents.assign",
    "incidents.resolve",
    "incidents.close",
    "ai.investigate",
    "members.read",
    "projects.read",
  ],
  created_at: "2026-12-11T00:00:00Z",
  updated_at: "2026-12-11T00:00:00Z",
};

vi.mock("../app/WorkspaceContext", () => ({
  useWorkspace: () => ({
    activeWorkspace: MOCK_WORKSPACE,
    hasPermission: () => true,
  }),
}));

describe("IncidentsPage", () => {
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
    vi.spyOn(workspaceApi, "listMembers").mockResolvedValue([]);
    vi.spyOn(incidentsApi, "getOverview").mockResolvedValue({
      project_id: "proj-1",
      total: 0,
      open_count: 0,
      acknowledged_count: 0,
      investigating_count: 0,
      resolved_count: 0,
      closed_count: 0,
      critical_open: 0,
    });
    vi.spyOn(incidentsApi, "list").mockResolvedValue({ items: [], total: 0 });
  });

  it("renders incident overview, creation form, and honest empty state", async () => {
    render(
      <MemoryRouter>
        <IncidentsPage />
      </MemoryRouter>
    );

    expect(
      await screen.findByText("No incidents recorded for this project yet.")
    ).toBeInTheDocument();
    expect(screen.getByPlaceholderText("Incident title")).toBeInTheDocument();
  });
});
