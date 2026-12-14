import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { DeploymentsPage } from "../features/deployments/DeploymentsPage";

vi.mock("../app/WorkspaceContext", () => ({
  useWorkspace: () => ({
    activeWorkspace: { id: "ws-1", name: "Acme", role_slug: "operator" },
    hasPermission: () => true,
  }),
}));

const mockListProjects = vi.fn();
const mockGetOverview = vi.fn();
const mockProposeDeploy = vi.fn();
const mockProposeRollback = vi.fn();

vi.mock("../lib/api", () => ({
  projectApi: {
    list: (...args: unknown[]) => mockListProjects(...args),
  },
  deploymentsApi: {
    getOverview: (...args: unknown[]) => mockGetOverview(...args),
    proposeDeploy: (...args: unknown[]) => mockProposeDeploy(...args),
    proposeRollback: (...args: unknown[]) => mockProposeRollback(...args),
  },
}));

describe("DeploymentsPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockListProjects.mockResolvedValue([
      { id: "proj-1", name: "Velora Cluster", environment: "prod" },
    ]);
  });

  it("shows Connect Application empty state when no connection exists", async () => {
    mockGetOverview.mockResolvedValue({
      project_id: "proj-1",
      connection_state: "no_connection",
      connection_reason: "No infrastructure connector is registered for this project.",
      provider: "none",
      connector: null,
      supported_actions: [],
      workloads: [],
      history: [],
      pending_approvals: [],
    });

    render(
      <MemoryRouter>
        <DeploymentsPage />
      </MemoryRouter>
    );

    expect(await screen.findByText(/No Application Connected/i)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Connect Application/i })).toHaveAttribute(
      "href",
      "/connections"
    );
  });

  it("submits deployment proposal for approval when connected and shows mock adapter label", async () => {
    mockGetOverview.mockResolvedValue({
      project_id: "proj-1",
      connection_state: "ready",
      connection_reason: "Connected via 'k8s-prod' (kubernetes).",
      provider: "kubernetes",
      connector: {
        id: "conn-1",
        name: "k8s-prod",
        connector_type: "kubernetes",
        status: "connected",
        is_active: true,
      },
      supported_actions: ["k8s.deploy_version", "k8s.rollback_deployment"],
      workloads: [
        {
          id: "w-1",
          name: "web-api",
          namespace: "app-prod",
          runtime: "kubernetes",
          status: "Healthy",
          is_ready: true,
          image: "ghcr.io/nexus/web-api",
          tag: "v1.1.0",
          desired_replicas: 2,
          ready_replicas: 2,
          available_replicas: 2,
          revision: 4,
          strategy: "RollingUpdate",
          collected_at: "2026-01-01T00:00:00Z",
          last_successful_update_at: "2026-01-01T00:00:00Z",
        },
      ],
      history: [
        {
          execution_job_id: "job-1",
          approval_request_id: "app-1",
          proposal_id: "prop-1",
          action_name: "k8s.deploy_version",
          resource_type: "Deployment",
          parameters: { namespace: "app-prod", deployment: "web-api" },
          adapter_mode: "mock",
          status: "succeeded",
          verification_status: "verified",
          result_summary: "[mock-adapter] Executed",
          error_message: null,
          requested_by: "user-1",
          approved_by: "user-2",
          executed_by: "user-1",
          created_at: "2026-01-01T00:00:00Z",
        },
      ],
      pending_approvals: [],
    });
    mockProposeDeploy.mockResolvedValue({
      approval_request: { id: "app-new-1234" },
      governance_note: "Deployment proposal submitted for human approval.",
    });

    render(
      <MemoryRouter>
        <DeploymentsPage />
      </MemoryRouter>
    );

    expect(await screen.findByText("web-api")).toBeInTheDocument();
    expect(screen.getByText(/Mock Adapter/i)).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText(/Version tag/i), { target: { value: "v1.2.0" } });
    fireEvent.click(screen.getByRole("button", { name: /Submit Deployment for Approval/i }));

    await waitFor(() => {
      expect(mockProposeDeploy).toHaveBeenCalledWith("ws-1", "proj-1", {
        namespace: "app-prod",
        deployment: "web-api",
        image: "ghcr.io/nexus/web-api",
        tag: "v1.2.0",
        rationale: "Roll out updated application version via Nexus AI",
      });
    });
    expect(await screen.findByText(/Deployment proposal submitted for human approval/i)).toBeInTheDocument();
  });
});
