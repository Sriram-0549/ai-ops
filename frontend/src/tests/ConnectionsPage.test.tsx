import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ConnectionsPage } from "../features/connections/ConnectionsPage";
import { connectorApi, projectApi } from "../lib/api";

const MOCK_WORKSPACE = {
  id: "ws-1",
  name: "Platform WS",
  slug: "platform-ws",
  description: null,
  owner_id: "user-1",
  status: "active",
  role_slug: "owner",
  permissions: ["connectors.read", "connectors.manage", "projects.read"],
  created_at: "2026-12-11T00:00:00Z",
  updated_at: "2026-12-11T00:00:00Z",
};

const mockHasPermission = (code: string) =>
  ["connectors.read", "connectors.manage", "projects.read"].includes(code);

vi.mock("../app/WorkspaceContext", () => ({
  useWorkspace: () => ({
    activeWorkspace: MOCK_WORKSPACE,
    hasPermission: mockHasPermission,
  }),
}));

describe("ConnectionsPage", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("renders connectors, registers a new connection, and shows one-time bootstrap token", async () => {
    const mockProject = {
      id: "proj-1",
      workspace_id: "ws-1",
      name: "Core Cluster",
      slug: "core-cluster",
      environment: "prod" as const,
      runtime_type: "kubernetes" as const,
      primary_namespace: "core-prod",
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
    };

    const existingConnector = {
      id: "conn-1",
      workspace_id: "ws-1",
      project_id: "proj-1",
      name: "existing-k8s",
      connector_type: "kubernetes" as const,
      allowed_namespaces: ["core-prod"],
      capabilities: [],
      status: "pending" as const,
      is_active: true,
      agent_version: null,
      last_heartbeat_at: null,
      last_ip: null,
      last_error: null,
      last_error_at: null,
      revoked_at: null,
      created_by: "user-1",
      created_at: "2026-12-11T00:00:00Z",
      updated_at: "2026-12-11T00:00:00Z",
    };

    vi.spyOn(projectApi, "list").mockResolvedValue([mockProject]);
    const listSpy = vi
      .spyOn(connectorApi, "list")
      .mockResolvedValueOnce([existingConnector])
      .mockResolvedValueOnce([
        existingConnector,
        { ...existingConnector, id: "conn-2", name: "new-docker-agent", connector_type: "docker" },
      ]);

    const registerSpy = vi.spyOn(connectorApi, "register").mockResolvedValue({
      connector: {
        ...existingConnector,
        id: "conn-2",
        name: "new-docker-agent",
        connector_type: "docker",
      },
      bootstrap_token: "nx_boot_test_one_time_secret_123456",
      token_prefix: "nx_boot_test_one",
      bootstrap_expires_at: "2026-12-11T19:00:00Z",
    });

    render(
      <MemoryRouter>
        <ConnectionsPage />
      </MemoryRouter>
    );

    expect(await screen.findByText("existing-k8s")).toBeInTheDocument();
    expect(screen.getByText("Pending (Not Enrolled)")).toBeInTheDocument();

    fireEvent.change(screen.getByPlaceholderText("e.g. prod-k8s-agent"), {
      target: { value: "new-docker-agent" },
    });
    fireEvent.change(screen.getByLabelText("Infrastructure type"), {
      target: { value: "docker" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Register & Generate Bootstrap Token/i }));

    await waitFor(() => expect(registerSpy).toHaveBeenCalledTimes(1));
    expect(
      await screen.findByText("nx_boot_test_one_time_secret_123456")
    ).toBeInTheDocument();
    expect(listSpy).toHaveBeenCalledTimes(2);
  });
});
