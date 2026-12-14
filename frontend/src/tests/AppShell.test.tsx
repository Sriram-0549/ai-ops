import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AppShell } from "../components/AppShell";
import { notificationsApi, systemApi } from "../lib/api";

const MOCK_WORKSPACE = {
  id: "ws-1",
  name: "Platform WS",
  slug: "platform-ws",
  description: null,
  owner_id: "user-1",
  status: "active",
  role_slug: "owner",
  permissions: ["dashboard.read"],
  created_at: "2026-12-11T00:00:00Z",
  updated_at: "2026-12-11T00:00:00Z",
};

vi.mock("../app/AuthContext", () => ({
  useAuth: () => ({
    user: { id: "user-1", email: "owner@nexus.dev", full_name: "Owner User" },
    logout: vi.fn(),
  }),
}));

vi.mock("../app/WorkspaceContext", () => ({
  useWorkspace: () => ({
    workspaces: [MOCK_WORKSPACE],
    activeWorkspace: MOCK_WORKSPACE,
    selectWorkspace: vi.fn(),
  }),
}));

describe("AppShell Notification Indicator", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(systemApi, "getHealthReady").mockResolvedValue({
      status: "ready",
      database: { connected: true, driver: "sqlite+aiosqlite" },
      redis: { configured: false },
      environment: "development",
    });
  });

  it("displays unread badge and navigates to notifications tab on click", async () => {
    vi.spyOn(notificationsApi, "getUnreadCount").mockResolvedValue({ unread_count: 5 });

    render(
      <MemoryRouter initialEntries={["/"]}>
        <AppShell>
          <Routes>
            <Route path="/" element={<div>Home Content</div>} />
            <Route path="/audit-admin" element={<div>Audit Admin Target</div>} />
          </Routes>
        </AppShell>
      </MemoryRouter>
    );

    const badge = await screen.findByTestId("unread-notification-badge");
    expect(badge).toHaveTextContent("5");

    fireEvent.click(screen.getByRole("button", { name: "Notifications" }));
    expect(await screen.findByText("Audit Admin Target")).toBeInTheDocument();
  });

  it("hides unread badge when unread count is zero", async () => {
    vi.spyOn(notificationsApi, "getUnreadCount").mockResolvedValue({ unread_count: 0 });

    render(
      <MemoryRouter>
        <AppShell>
          <div>Home Content</div>
        </AppShell>
      </MemoryRouter>
    );

    expect(await screen.findByRole("button", { name: "Notifications" })).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.queryByTestId("unread-notification-badge")).not.toBeInTheDocument();
    });
  });

  it("handles notification API failure gracefully without breaking navigation", async () => {
    vi.spyOn(notificationsApi, "getUnreadCount").mockRejectedValue(new Error("Network error"));

    render(
      <MemoryRouter>
        <AppShell>
          <div>Home Content</div>
        </AppShell>
      </MemoryRouter>
    );

    expect(await screen.findByText("Home Content")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Notifications" })).toBeInTheDocument();
  });
});
