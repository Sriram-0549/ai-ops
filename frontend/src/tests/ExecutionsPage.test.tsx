import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ExecutionsPage } from "../features/executions/ExecutionsPage";
import { approvalsApi, executionsApi, projectApi } from "../lib/api";

const MOCK_WORKSPACE = {
  id: "ws-1",
  name: "Platform WS",
  slug: "platform-ws",
  description: null,
  owner_id: "user-1",
  status: "active",
  role_slug: "owner",
  permissions: [
    "executions.read",
    "executions.run",
    "approvals.read",
    "projects.read",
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

describe("ExecutionsPage", () => {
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
    vi.spyOn(executionsApi, "listActions").mockResolvedValue([
      {
        action_id: "k8s.rollout_restart",
        description: "Trigger rollout restart",
        resource_type: "Deployment",
        required_permission: "executions.run",
        risk_level: "medium",
        expected_outcome: "Pods ready",
        verification_procedure: "Read-only deployment readiness check",
        timeout_seconds: 120,
      },
    ]);
  });

  it("renders honest empty state and triggers allowlisted execution from approved request", async () => {
    vi.spyOn(executionsApi, "getOverview").mockResolvedValue({
      total: 0,
      pending: 0,
      running: 0,
      succeeded: 0,
      failed: 0,
      verification_failed: 0,
      timed_out: 0,
      cancelled: 0,
    });
    vi.spyOn(executionsApi, "list").mockResolvedValue({
      items: [],
      total: 0,
      limit: 50,
      offset: 0,
    });
    vi.spyOn(approvalsApi, "list").mockResolvedValue({
      items: [
        {
          id: "app-1",
          workspace_id: "ws-1",
          project_id: "proj-1",
          proposal_id: "prop-1",
          incident_id: null,
          requested_by: "user-2",
          status: "approved",
          request_reason: "Restart API",
          proposal_snapshot_json: { proposed_action: "k8s.rollout_restart" },
          snapshot_sha256: "b".repeat(64),
          hash_verified: true,
          is_expired: false,
          expires_at: "2026-12-12T00:00:00Z",
          decided_at: "2026-12-11T00:00:00Z",
          created_at: "2026-12-11T00:00:00Z",
          updated_at: "2026-12-11T00:00:00Z",
          decisions: [],
        },
      ],
      total: 1,
      limit: 25,
      offset: 0,
    });
    const triggerSpy = vi.spyOn(executionsApi, "trigger").mockResolvedValue({
      id: "exec-1",
      workspace_id: "ws-1",
      project_id: "proj-1",
      approval_request_id: "app-1",
      decision_id: "dec-1",
      proposal_id: "prop-1",
      incident_id: null,
      initiated_by: "user-1",
      idempotency_key: "exec-app-1",
      action_name: "k8s.rollout_restart",
      resource_type: "Deployment",
      validated_parameters_json: { namespace: "app-prod", deployment: "api" },
      snapshot_sha256: "b".repeat(64),
      adapter_mode: "mock",
      status: "succeeded",
      result_summary: "[mock-adapter] Executed",
      verification_status: "verified",
      verification_details_json: { verified: true },
      error_message: null,
      started_at: "2026-12-11T00:00:00Z",
      completed_at: "2026-12-11T00:00:01Z",
      created_at: "2026-12-11T00:00:00Z",
      updated_at: "2026-12-11T00:00:01Z",
    });

    render(
      <MemoryRouter>
        <ExecutionsPage />
      </MemoryRouter>
    );

    expect(await screen.findByText("Secure Execution Engine")).toBeInTheDocument();
    expect(await screen.findByText(/No execution records yet/i)).toBeInTheDocument();

    const execBtn = await screen.findByRole("button", { name: /Execute Approved Action/i });
    fireEvent.click(execBtn);

    await waitFor(() => {
      expect(triggerSpy).toHaveBeenCalledWith("ws-1", "proj-1", {
        approval_request_id: "app-1",
      });
    });
    expect(await screen.findByText(/finished with status 'succeeded'/i)).toBeInTheDocument();
  });

  it("displays verification_failed distinctly from verified succeeded", async () => {
    vi.spyOn(executionsApi, "getOverview").mockResolvedValue({
      total: 1,
      pending: 0,
      running: 0,
      succeeded: 0,
      failed: 0,
      verification_failed: 1,
      timed_out: 0,
      cancelled: 0,
    });
    vi.spyOn(approvalsApi, "list").mockResolvedValue({
      items: [],
      total: 0,
      limit: 25,
      offset: 0,
    });
    vi.spyOn(executionsApi, "list").mockResolvedValue({
      items: [
        {
          id: "exec-vf",
          workspace_id: "ws-1",
          project_id: "proj-1",
          approval_request_id: "app-2",
          decision_id: "dec-2",
          proposal_id: "prop-2",
          incident_id: null,
          initiated_by: "user-1",
          idempotency_key: "exec-app-2",
          action_name: "k8s.scale_deployment",
          resource_type: "Deployment",
          validated_parameters_json: { namespace: "app-prod", deployment: "api", replicas: 3 },
          snapshot_sha256: "c".repeat(64),
          adapter_mode: "mock",
          status: "verification_failed",
          result_summary: "Scale sent",
          verification_status: "failed",
          verification_details_json: { ready: 0 },
          error_message: "Deployment readyReplicas=0 != 3",
          started_at: "2026-12-11T00:00:00Z",
          completed_at: "2026-12-11T00:00:01Z",
          created_at: "2026-12-11T00:00:00Z",
          updated_at: "2026-12-11T00:00:01Z",
        },
      ],
      total: 1,
      limit: 50,
      offset: 0,
    });
    vi.spyOn(executionsApi, "get").mockResolvedValue({
      id: "exec-vf",
      workspace_id: "ws-1",
      project_id: "proj-1",
      approval_request_id: "app-2",
      decision_id: "dec-2",
      proposal_id: "prop-2",
      incident_id: null,
      initiated_by: "user-1",
      idempotency_key: "exec-app-2",
      action_name: "k8s.scale_deployment",
      resource_type: "Deployment",
      validated_parameters_json: { namespace: "app-prod", deployment: "api", replicas: 3 },
      snapshot_sha256: "c".repeat(64),
      adapter_mode: "mock",
      status: "verification_failed",
      result_summary: "Scale sent",
      verification_status: "failed",
      verification_details_json: { ready: 0 },
      error_message: "Deployment readyReplicas=0 != 3",
      started_at: "2026-12-11T00:00:00Z",
      completed_at: "2026-12-11T00:00:01Z",
      created_at: "2026-12-11T00:00:00Z",
      updated_at: "2026-12-11T00:00:01Z",
    });
    vi.spyOn(executionsApi, "getAudit").mockResolvedValue([]);

    render(
      <MemoryRouter>
        <ExecutionsPage />
      </MemoryRouter>
    );

    expect(await screen.findByText(/Outcome Verification Failed/i)).toBeInTheDocument();
    expect(await screen.findByText(/Deployment readyReplicas=0 != 3/i)).toBeInTheDocument();
  });
});
