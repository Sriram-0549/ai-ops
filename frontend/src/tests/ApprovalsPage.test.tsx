import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApprovalsPage } from "../features/approvals/ApprovalsPage";
import { approvalsApi, projectApi, workspaceApi } from "../lib/api";

const MOCK_WORKSPACE = {
  id: "ws-1",
  name: "Platform WS",
  slug: "platform-ws",
  description: null,
  owner_id: "user-reviewer",
  status: "active",
  role_slug: "owner",
  permissions: [
    "approvals.read",
    "approvals.request",
    "approvals.decide",
    "members.read",
    "projects.read",
  ],
  created_at: "2026-12-11T00:00:00Z",
  updated_at: "2026-12-11T00:00:00Z",
};

let mockUserId = "user-reviewer";

vi.mock("../app/AuthContext", () => ({
  useAuth: () => ({
    user: {
      id: mockUserId,
      email: "reviewer@nexus.dev",
      full_name: "Reviewer User",
    },
  }),
}));

vi.mock("../app/WorkspaceContext", () => ({
  useWorkspace: () => ({
    activeWorkspace: MOCK_WORKSPACE,
    hasPermission: (perm: string) => MOCK_WORKSPACE.permissions.includes(perm),
  }),
}));

const SAMPLE_APPROVAL = {
  id: "app-1",
  workspace_id: "ws-1",
  project_id: "proj-1",
  proposal_id: "prop-1",
  incident_id: "inc-1",
  requested_by: "user-requester",
  status: "pending" as const,
  request_reason: "Restart API deployment",
  proposal_snapshot_json: {
    proposed_action: "rollout_restart_deployment",
    problem_summary: "API pods crashing",
    parameters: { namespace: "app-prod", deployment: "api" },
  },
  snapshot_sha256: "a".repeat(64),
  hash_verified: true,
  is_expired: false,
  expires_at: "2026-12-12T00:00:00Z",
  decided_at: null,
  created_at: "2026-12-11T00:00:00Z",
  updated_at: "2026-12-11T00:00:00Z",
  decisions: [],
};

describe("ApprovalsPage", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    mockUserId = "user-reviewer";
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
        created_by: "user-reviewer",
        is_active: true,
        created_at: "2026-12-11T00:00:00Z",
        updated_at: "2026-12-11T00:00:00Z",
      },
    ]);
    vi.spyOn(workspaceApi, "listMembers").mockResolvedValue([]);
    vi.spyOn(approvalsApi, "getOverview").mockResolvedValue({
      total: 1,
      pending: 1,
      approved: 0,
      rejected: 0,
      expired: 0,
      cancelled: 0,
    });
    vi.spyOn(approvalsApi, "list").mockResolvedValue({
      items: [SAMPLE_APPROVAL],
      total: 1,
      limit: 50,
      offset: 0,
    });
    vi.spyOn(approvalsApi, "get").mockResolvedValue(SAMPLE_APPROVAL);
    vi.spyOn(approvalsApi, "getSnapshot").mockResolvedValue({
      approval_request_id: "app-1",
      snapshot_sha256: "a".repeat(64),
      hash_verified: true,
      verification_error: null,
      snapshot: SAMPLE_APPROVAL.proposal_snapshot_json,
    });
    vi.spyOn(approvalsApi, "getHistory").mockResolvedValue([
      {
        id: "hist-1",
        approval_request_id: "app-1",
        event_type: "approval_requested",
        actor_type: "user",
        actor_id: "user-requester",
        correlation_id: null,
        summary: "Submitted formal approval request.",
        metadata_json: {},
        created_at: "2026-12-11T00:00:00Z",
      },
    ]);
  });

  it("renders approval queue, snapshot SHA-256, and allows reviewer approval without execution", async () => {
    const approveSpy = vi.spyOn(approvalsApi, "approve").mockResolvedValue({
      ...SAMPLE_APPROVAL,
      status: "approved",
    });

    render(
      <MemoryRouter>
        <ApprovalsPage />
      </MemoryRouter>
    );

    expect(await screen.findByText("Human Approval Queue")).toBeInTheDocument();
    expect(await screen.findAllByText("rollout_restart_deployment")).not.toHaveLength(0);
    expect(await screen.findByText(/SHA-256 Verified/i)).toBeInTheDocument();

    const approveBtn = await screen.findByRole("button", { name: /^Approve$/i });
    expect(approveBtn).not.toBeDisabled();
    fireEvent.click(approveBtn);

    await waitFor(() => {
      expect(approveSpy).toHaveBeenCalledWith("ws-1", "proj-1", "app-1", "");
    });
    expect(
      await screen.findByText(/Governance authorization only — no action was executed/i)
    ).toBeInTheDocument();
  });

  it("blocks self-approval in UI when current user is the requester", async () => {
    mockUserId = "user-requester";

    render(
      <MemoryRouter>
        <ApprovalsPage />
      </MemoryRouter>
    );

    expect(
      await screen.findByText(/Separation of duties: you are the original requester/i)
    ).toBeInTheDocument();
    const approveBtn = await screen.findByRole("button", { name: /^Approve$/i });
    expect(approveBtn).toBeDisabled();
  });
});
