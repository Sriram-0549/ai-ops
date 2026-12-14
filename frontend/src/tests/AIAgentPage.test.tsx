import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AIAgentPage } from "../features/ai-troubleshooting/AIAgentPage";
import { aiAgentApi, projectApi } from "../lib/api";

const MOCK_WORKSPACE = {
  id: "ws-1",
  name: "Platform WS",
  slug: "platform-ws",
  description: null,
  owner_id: "user-1",
  status: "active",
  role_slug: "owner",
  permissions: ["ai.read", "ai.investigate", "approvals.read", "approvals.decide", "projects.read"],
  created_at: "2026-12-11T00:00:00Z",
  updated_at: "2026-12-11T00:00:00Z",
};

vi.mock("../app/WorkspaceContext", () => ({
  useWorkspace: () => ({
    activeWorkspace: MOCK_WORKSPACE,
    hasPermission: () => true,
  }),
}));

describe("AIAgentPage", () => {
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
    vi.spyOn(aiAgentApi, "getStatus").mockResolvedValue({
      configured: false,
      available: false,
      provider: null,
      model: null,
      status_reason: "No AI provider is configured.",
    });
    vi.spyOn(aiAgentApi, "listInvestigations").mockResolvedValue({ items: [], total: 0 });
    vi.spyOn(aiAgentApi, "listProposals").mockResolvedValue({ items: [], total: 0 });
  });

  it("displays honest AI provider unavailable state and investigation form", async () => {
    render(
      <MemoryRouter>
        <AIAgentPage />
      </MemoryRouter>
    );

    expect(await screen.findByText(/No AI provider is configured\.$/i)).toBeInTheDocument();
    expect(screen.getByText(/AI Provider Unavailable:/i)).toBeInTheDocument();
    expect(
      screen.getByPlaceholderText("e.g. Why is my application unavailable?")
    ).toBeInTheDocument();
  });
});
