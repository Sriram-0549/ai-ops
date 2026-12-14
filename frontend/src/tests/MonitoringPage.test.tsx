import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { MonitoringPage } from "../features/monitoring/MonitoringPage";
import { monitoringApi, projectApi } from "../lib/api";

const MOCK_WORKSPACE = {
  id: "ws-1",
  name: "Platform WS",
  slug: "platform-ws",
  description: null,
  owner_id: "user-1",
  status: "active",
  role_slug: "owner",
  permissions: ["monitoring.read", "monitoring.manage", "infra.read", "projects.read"],
  created_at: "2026-12-11T00:00:00Z",
  updated_at: "2026-12-11T00:00:00Z",
};

const mockHasPermission = (code: string) =>
  ["monitoring.read", "monitoring.manage", "infra.read", "projects.read"].includes(code);

vi.mock("../app/WorkspaceContext", () => ({
  useWorkspace: () => ({
    activeWorkspace: MOCK_WORKSPACE,
    hasPermission: mockHasPermission,
  }),
}));

describe("MonitoringPage", () => {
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
    vi.spyOn(monitoringApi, "getOverview").mockResolvedValue({
      project_id: "proj-1",
      health_status: "warning",
      total_resources: 2,
      healthy_resources: 1,
      warning_resources: 1,
      critical_resources: 0,
      unavailable_resources: 0,
      deleted_resources: 0,
      node_count: 1,
      pod_count: 1,
      deployment_count: 0,
      service_count: 0,
      firing_alerts: 1,
      last_successful_collection_at: "2026-12-11T12:00:00Z",
      latest_collection_status: "collected",
      prometheus_available: false,
    });
    vi.spyOn(monitoringApi, "listResources").mockResolvedValue([
      {
        id: "res-1",
        workspace_id: "ws-1",
        project_id: "proj-1",
        connector_id: "conn-1",
        runtime: "kubernetes",
        resource_kind: "pod",
        namespace: "app-prod",
        name: "api-0",
        status: "warning",
        is_ready: true,
        is_deleted: false,
        restart_count: 5,
        details_json: { phase: "Running" },
        collected_at: "2026-12-11T12:00:00Z",
        last_successful_update_at: "2026-12-11T12:00:00Z",
        deleted_at: null,
      },
    ]);
    vi.spyOn(monitoringApi, "getMetrics").mockResolvedValue({
      available: false,
      source: "prometheus",
      status_reason: "Prometheus endpoint is not configured.",
      cpu_series: [],
      memory_series: [],
      latest_cpu_percent: null,
      latest_memory_percent: null,
    });
    vi.spyOn(monitoringApi, "listCollections").mockResolvedValue([]);
    vi.spyOn(monitoringApi, "listAlertRules").mockResolvedValue([]);
    vi.spyOn(monitoringApi, "listAlerts").mockResolvedValue([]);
  });

  it("displays overview counts, pod table, and Prometheus unavailable state", async () => {
    render(
      <MemoryRouter>
        <MonitoringPage />
      </MemoryRouter>
    );

    expect(await screen.findByText("api-0")).toBeInTheDocument();
    expect(screen.getByText("Prometheus Unavailable")).toBeInTheDocument();
    expect(screen.getByText("Real Metrics Unavailable")).toBeInTheDocument();
  });
});
