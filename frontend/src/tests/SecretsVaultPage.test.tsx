import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { SecretsVaultPage } from "../features/security/SecretsVaultPage";
import { projectApi, secretsVaultApi } from "../lib/api";

const MOCK_WORKSPACE = {
  id: "ws-1",
  name: "Platform WS",
  slug: "platform-ws",
  description: null,
  owner_id: "user-1",
  status: "active",
  role_slug: "owner",
  permissions: ["security.read", "security.manage", "projects.read"],
  created_at: "2026-12-11T00:00:00Z",
  updated_at: "2026-12-11T00:00:00Z",
};

vi.mock("../app/WorkspaceContext", () => ({
  useWorkspace: () => ({
    activeWorkspace: MOCK_WORKSPACE,
    hasPermission: (perm: string) => MOCK_WORKSPACE.permissions.includes(perm),
  }),
}));

describe("SecretsVaultPage", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    localStorage.clear();
    sessionStorage.clear();
    vi.spyOn(projectApi, "list").mockResolvedValue([]);
    vi.spyOn(secretsVaultApi, "getStatus").mockResolvedValue({
      configured: true,
      algorithm: "AES-256-GCM",
      key_version: 1,
      error: null,
    });
    vi.spyOn(secretsVaultApi, "list").mockResolvedValue({
      items: [
        {
          id: "sec-1",
          workspace_id: "ws-1",
          project_id: null,
          name: "PROM_TOKEN",
          scope: "workspace",
          description: "Prometheus bearer token",
          key_version: 1,
          masked_hint: "****9876",
          status: "active",
          created_by: "user-1",
          updated_by: null,
          revoked_by: null,
          revoked_at: null,
          last_accessed_at: null,
          created_at: "2026-12-11T00:00:00Z",
          updated_at: "2026-12-11T00:00:00Z",
        },
      ],
      total: 1,
    });
  });

  it("masks secrets by default, reveals in-memory on explicit action, and never persists to storage", async () => {
    const revealSpy = vi.spyOn(secretsVaultApi, "reveal").mockResolvedValue({
      id: "sec-1",
      workspace_id: "ws-1",
      project_id: null,
      name: "PROM_TOKEN",
      scope: "workspace",
      key_version: 1,
      value: "plaintext-token-9876",
      revealed_at: "2026-12-11T00:01:00Z",
    });

    render(
      <MemoryRouter>
        <SecretsVaultPage />
      </MemoryRouter>
    );

    expect(await screen.findByText("PROM_TOKEN")).toBeInTheDocument();
    expect(await screen.findByText("****9876")).toBeInTheDocument();
    expect(screen.queryByText("plaintext-token-9876")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Reveal/i }));
    await waitFor(() => {
      expect(revealSpy).toHaveBeenCalledWith("ws-1", "sec-1", null);
    });
    expect(await screen.findByText("plaintext-token-9876")).toBeInTheDocument();
    expect(JSON.stringify(localStorage)).not.toContain("plaintext-token-9876");
    expect(JSON.stringify(sessionStorage)).not.toContain("plaintext-token-9876");

    fireEvent.click(screen.getByRole("button", { name: /Hide/i }));
    expect(screen.queryByText("plaintext-token-9876")).not.toBeInTheDocument();
  });
});
