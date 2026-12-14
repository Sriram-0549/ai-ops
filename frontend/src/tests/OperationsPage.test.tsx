import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { OperationsPage } from "../features/operations/OperationsPage";

vi.mock("../app/WorkspaceContext", () => ({
  useWorkspace: () => ({
    activeWorkspace: { id: "ws-1", name: "Acme", role_slug: "operator" },
    hasPermission: () => true,
  }),
}));

const mockListProjects = vi.fn();
const mockGetOverview = vi.fn();
const mockProposeScale = vi.fn();
const mockProposeRestart = vi.fn();

vi.mock("../lib/api", () => ({
  projectApi: {
    list: (...args: unknown[]) => mockListProjects(...args),
  },
  operationsApi: {
    getOverview: (...args: unknown[]) => mockGetOverview(...args),
    proposeScale: (...args: unknown[]) => mockProposeScale(...args),
    proposeRestart: (...args: unknown[]) => mockProposeRestart(...args),
  },
}));

describe("OperationsPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockListProjects.mockResolvedValue([
      { id: "proj-1", name: "Velora Cluster", environment: "prod" },
    ]);
  });

  it("shows honest unavailable banner and disables scaling when connector is unavailable", async () => {
    mockGetOverview.mockResolvedValue({
      project_id: "proj-1",
      connection_state: "unavailable",
      connection_reason: "Connector 'k8s-prod' is currently 'disconnected'.",
      provider: "kubernetes",
      connector: null,
      supported_actions: [],
      workloads: [],
      history: [],
      pending_approvals: [],
    });

    render(
      <MemoryRouter>
        <OperationsPage />
      </MemoryRouter>
    );

    expect(await screen.findByText(/Infrastructure Unavailable/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Submit Scale for Approval/i })).toBeDisabled();
  });

  it("submits scale-up proposal for approval when connected", async () => {
    mockGetOverview.mockResolvedValue({
      project_id: "proj-1",
      connection_state: "ready",
      connection_reason: "Connected via 'k8s-prod' (kubernetes).",
      provider: "kubernetes",
      connector: null,
      supported_actions: ["k8s.scale_deployment", "k8s.rollout_restart"],
      workloads: [
        {
          id: "w-1",
          name: "worker",
          namespace: "app-prod",
          resource_kind: "Deployment",
          runtime: "kubernetes",
          status: "Healthy",
          is_ready: true,
          current_replicas: 2,
          desired_replicas: 2,
          ready_replicas: 2,
          restart_count: 0,
          collected_at: "2026-01-01T00:00:00Z",
          last_successful_update_at: "2026-01-01T00:00:00Z",
        },
      ],
      history: [],
      pending_approvals: [],
    });
    mockProposeScale.mockResolvedValue({
      approval_request: { id: "app-scale-1" },
      governance_note: "Scaling proposal submitted for human approval.",
    });

    render(
      <MemoryRouter>
        <OperationsPage />
      </MemoryRouter>
    );

    expect(await screen.findByText("worker")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Scale \+1/i }));

    await waitFor(() => {
      expect(mockProposeScale).toHaveBeenCalledWith("ws-1", "proj-1", {
        namespace: "app-prod",
        deployment: "worker",
        replicas: 3,
        rationale: "Scale up worker to 3 replicas",
      });
    });
    expect(
      await screen.findByText(/Scaling proposal submitted for human approval/i)
    ).toBeInTheDocument();
  });
});
