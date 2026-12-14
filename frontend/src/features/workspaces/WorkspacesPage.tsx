import {
  Check,
  KeyRound,
  Layers,
  MailPlus,
  Plus,
  Shield,
  Trash2,
  UserPlus,
  Users,
} from "lucide-react";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useAuth } from "../../app/AuthContext";
import { useWorkspace } from "../../app/WorkspaceContext";
import {
  ApiError,
  rbacApi,
  workspaceApi,
  type RoleItem,
  type WorkspaceInvitation,
  type WorkspaceMember,
} from "../../lib/api";

export function WorkspacesPage() {
  const { user } = useAuth();
  const {
    workspaces,
    activeWorkspace,
    selectWorkspace,
    refreshWorkspaces,
    hasPermission,
  } = useWorkspace();

  const [members, setMembers] = useState<WorkspaceMember[]>([]);
  const [roles, setRoles] = useState<RoleItem[]>([]);
  const [invitations, setInvitations] = useState<WorkspaceInvitation[]>([]);
  const [myInvites, setMyInvites] = useState<WorkspaceInvitation[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [generatedToken, setGeneratedToken] = useState<string | null>(null);

  // Create workspace form
  const [wsName, setWsName] = useState("");
  const [wsDesc, setWsDesc] = useState("");
  const [creatingWs, setCreatingWs] = useState(false);

  // Invite / add member form
  const [memberEmail, setMemberEmail] = useState("");
  const [memberRoleSlug, setMemberRoleSlug] = useState("operator");
  const [inviteTokenInput, setInviteTokenInput] = useState("");

  const loadWorkspaceDetails = useCallback(async () => {
    try {
      const pending = await workspaceApi.listPendingInvitations();
      setMyInvites(pending);
    } catch {
      // Ignore if endpoint fails
    }

    if (!activeWorkspace) {
      setMembers([]);
      setRoles([]);
      setInvitations([]);
      return;
    }

    try {
      const [mList, rList, iList] = await Promise.all([
        hasPermission("members.read") ? workspaceApi.listMembers(activeWorkspace.id) : Promise.resolve([]),
        hasPermission("rbac.read") ? rbacApi.listRoles(activeWorkspace.id) : Promise.resolve([]),
        hasPermission("members.read")
          ? workspaceApi.listInvitations(activeWorkspace.id)
          : Promise.resolve([]),
      ]);
      setMembers(mList);
      setRoles(rList);
      setInvitations(iList);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load workspace details.");
    }
  }, [activeWorkspace, hasPermission]);

  useEffect(() => {
    void loadWorkspaceDetails();
  }, [loadWorkspaceDetails]);

  async function handleCreateWorkspace(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setNotice(null);
    setCreatingWs(true);
    try {
      const created = await workspaceApi.create({
        name: wsName,
        description: wsDesc || undefined,
      });
      await refreshWorkspaces();
      selectWorkspace(created.id);
      setWsName("");
      setWsDesc("");
      setNotice(`Workspace "${created.name}" created with you as Owner.`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to create workspace.");
    } finally {
      setCreatingWs(false);
    }
  }

  async function handleInviteMember(e: FormEvent) {
    e.preventDefault();
    if (!activeWorkspace) return;
    setError(null);
    setNotice(null);
    setGeneratedToken(null);
    try {
      const inv = await workspaceApi.createInvitation(activeWorkspace.id, {
        email: memberEmail,
        role_slug: memberRoleSlug,
      });
      setGeneratedToken(inv.invite_token ?? null);
      setMemberEmail("");
      setNotice(`Invitation created for ${inv.email} as ${inv.role_slug}.`);
      await loadWorkspaceDetails();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to create invitation.");
    }
  }

  async function handleAddDirectMember() {
    if (!activeWorkspace || !memberEmail) return;
    setError(null);
    setNotice(null);
    try {
      const added = await workspaceApi.addMember(activeWorkspace.id, {
        email: memberEmail,
        role_slug: memberRoleSlug,
      });
      setMemberEmail("");
      setNotice(`Added ${added.email} to workspace as ${added.role_slug}.`);
      await loadWorkspaceDetails();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to add member directly.");
    }
  }

  async function handleRoleChange(memberId: string, roleId: string) {
    if (!activeWorkspace) return;
    setError(null);
    setNotice(null);
    try {
      await rbacApi.updateMemberRole(activeWorkspace.id, memberId, roleId);
      setNotice("Member role updated.");
      await loadWorkspaceDetails();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to update role.");
    }
  }

  async function handleRemoveMember(memberId: string) {
    if (!activeWorkspace) return;
    setError(null);
    setNotice(null);
    try {
      await workspaceApi.removeMember(activeWorkspace.id, memberId);
      setNotice("Member removed from workspace.");
      await loadWorkspaceDetails();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to remove member.");
    }
  }

  async function handleAcceptInvite(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setNotice(null);
    try {
      const ws = await workspaceApi.acceptInvitation(inviteTokenInput.trim());
      setInviteTokenInput("");
      await refreshWorkspaces();
      selectWorkspace(ws.id);
      setNotice(`Joined workspace "${ws.name}"!`);
      await loadWorkspaceDetails();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to accept invitation.");
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold text-neutral-900">Workspaces & RBAC</h1>
          <p className="text-sm text-neutral-500 mt-1">
            Multi-tenant workspace isolation, member invitations, and role-based access control.
          </p>
        </div>
      </div>

      {error && (
        <div className="rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">
          {error}
        </div>
      )}
      {notice && (
        <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800">
          {notice}
        </div>
      )}
      {generatedToken && (
        <div className="rounded-lg border border-red-300 bg-red-50 px-4 py-3 text-xs text-red-800 space-y-1">
          <div className="font-semibold flex items-center gap-1.5">
            <KeyRound className="h-3.5 w-3.5" />
            One-time Invitation Token (share securely with invitee):
          </div>
          <code className="block break-all font-mono text-red-600 bg-neutral-900/40 p-2 rounded border border-neutral-200">
            {generatedToken}
          </code>
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Create Workspace */}
        <form
          onSubmit={handleCreateWorkspace}
          className="rounded-xl border border-neutral-200 bg-white p-5 space-y-4"
        >
          <div className="flex items-center gap-2 text-sm font-semibold text-neutral-900">
            <Plus className="h-4 w-4 text-red-600" />
            Create New Workspace
          </div>
          <div className="space-y-3">
            <div>
              <label className="block text-xs text-neutral-500 mb-1">Workspace Name</label>
              <input
                type="text"
                required
                minLength={2}
                value={wsName}
                onChange={(e) => setWsName(e.target.value)}
                placeholder="e.g. Production Platform"
                className="w-full rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-2 text-sm text-neutral-900 focus:border-red-600 focus:outline-none"
              />
            </div>
            <div>
              <label className="block text-xs text-neutral-500 mb-1">Description (optional)</label>
              <input
                type="text"
                value={wsDesc}
                onChange={(e) => setWsDesc(e.target.value)}
                placeholder="Isolated tenant for production clusters"
                className="w-full rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-2 text-sm text-neutral-900 focus:border-red-600 focus:outline-none"
              />
            </div>
          </div>
          <button
            type="submit"
            disabled={creatingWs}
            className="inline-flex items-center gap-2 rounded-lg bg-red-600 hover:bg-red-700 disabled:opacity-50 px-4 py-2 text-xs font-semibold text-neutral-900 transition-colors cursor-pointer"
          >
            <Layers className="h-3.5 w-3.5" />
            {creatingWs ? "Creating..." : "Create Workspace"}
          </button>
        </form>

        {/* Accept Invitation */}
        <div className="rounded-xl border border-neutral-200 bg-white p-5 space-y-4">
          <div className="flex items-center gap-2 text-sm font-semibold text-neutral-900">
            <MailPlus className="h-4 w-4 text-emerald-700" />
            Join Workspace via Invitation
          </div>
          {myInvites.length > 0 && (
            <div className="space-y-2">
              <div className="text-xs text-neutral-500">
                Pending invitations for <span className="text-neutral-800">{user?.email}</span>:
              </div>
              {myInvites.map((inv) => (
                <div
                  key={inv.id}
                  className="flex items-center justify-between rounded-lg border border-neutral-200 bg-neutral-900/30 px-3 py-2 text-xs"
                >
                  <div>
                    <span className="text-neutral-900 font-medium">{inv.workspace_name ?? inv.workspace_id}</span>
                    <span className="text-neutral-500 ml-2">Role: {inv.role_slug}</span>
                  </div>
                  <span className="text-amber-800">Paste token below</span>
                </div>
              ))}
            </div>
          )}
          <form onSubmit={handleAcceptInvite} className="space-y-3">
            <div>
              <label className="block text-xs text-neutral-500 mb-1">Invitation Token</label>
              <input
                type="text"
                required
                value={inviteTokenInput}
                onChange={(e) => setInviteTokenInput(e.target.value)}
                placeholder="nx_inv_..."
                className="w-full rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-2 text-sm font-mono text-neutral-900 focus:border-emerald-600 focus:outline-none"
              />
            </div>
            <button
              type="submit"
              className="inline-flex items-center gap-2 rounded-lg bg-emerald-500 hover:bg-emerald-400 px-4 py-2 text-xs font-semibold text-white transition-colors cursor-pointer"
            >
              <Check className="h-3.5 w-3.5" />
              Accept Invitation
            </button>
          </form>
        </div>
      </div>

      {/* Active Workspace Members & Roles */}
      {activeWorkspace ? (
        <>
          <div className="rounded-xl border border-neutral-200 bg-white overflow-hidden">
            <div className="px-5 py-4 border-b border-neutral-200 flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="text-sm font-semibold text-neutral-900 flex items-center gap-2">
                  <Users className="h-4 w-4 text-red-600" />
                  Members — {activeWorkspace.name}
                </h2>
                <p className="text-xs text-neutral-500 mt-0.5">
                  Your effective role:{" "}
                  <span className="text-red-600 font-mono">{activeWorkspace.role_slug}</span> •
                  Workspaces you belong to: {workspaces.length}
                </p>
              </div>
            </div>

            {hasPermission("members.manage") && (
              <form
                onSubmit={handleInviteMember}
                className="p-5 border-b border-neutral-200 bg-neutral-50 flex flex-wrap items-end gap-3"
              >
                <div className="flex-1 min-w-[220px]">
                  <label className="block text-xs text-neutral-500 mb-1">User Email</label>
                  <input
                    type="email"
                    required
                    value={memberEmail}
                    onChange={(e) => setMemberEmail(e.target.value)}
                    placeholder="teammate@company.com"
                    className="w-full rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-2 text-sm text-neutral-900 focus:border-red-600 focus:outline-none"
                  />
                </div>
                <div className="w-44">
                  <label className="block text-xs text-neutral-500 mb-1">Role</label>
                  <select
                    value={memberRoleSlug}
                    onChange={(e) => setMemberRoleSlug(e.target.value)}
                    className="w-full rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-2 text-sm text-neutral-900 focus:border-red-600 focus:outline-none"
                  >
                    {roles.map((r) => (
                      <option key={r.id} value={r.slug}>
                        {r.name} ({r.slug})
                      </option>
                    ))}
                  </select>
                </div>
                <button
                  type="submit"
                  className="inline-flex items-center gap-1.5 rounded-lg bg-red-600 hover:bg-red-700 px-3.5 py-2 text-xs font-semibold text-neutral-900 cursor-pointer"
                >
                  <MailPlus className="h-3.5 w-3.5" />
                  Create Invite
                </button>
                <button
                  type="button"
                  onClick={handleAddDirectMember}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-neutral-300 bg-neutral-100 hover:bg-neutral-200 px-3.5 py-2 text-xs font-medium text-neutral-800 cursor-pointer"
                >
                  <UserPlus className="h-3.5 w-3.5" />
                  Add Existing User
                </button>
              </form>
            )}

            <div className="divide-y divide-neutral-200/80">
              {members.map((m) => (
                <div key={m.id} className="px-5 py-3 flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <div className="text-sm font-medium text-neutral-900">{m.full_name}</div>
                    <div className="text-xs text-neutral-500">{m.email}</div>
                  </div>
                  <div className="flex items-center gap-3">
                    {hasPermission("members.manage") ? (
                      <select
                        value={m.role_id}
                        onChange={(e) => handleRoleChange(m.id, e.target.value)}
                        aria-label={`Role for ${m.email}`}
                        className="rounded-lg border border-neutral-300 bg-neutral-50 px-2.5 py-1.5 text-xs text-neutral-800"
                      >
                        {roles.map((r) => (
                          <option key={r.id} value={r.id}>
                            {r.name}
                          </option>
                        ))}
                      </select>
                    ) : (
                      <span className="rounded-full border border-neutral-300 bg-neutral-100 px-2.5 py-0.5 text-xs text-neutral-700">
                        {m.role_name}
                      </span>
                    )}

                    {hasPermission("members.manage") && m.user_id !== user?.id && (
                      <button
                        type="button"
                        onClick={() => handleRemoveMember(m.id)}
                        className="rounded-lg p-1.5 text-neutral-500 hover:text-red-600 hover:bg-red-50 cursor-pointer"
                        title="Remove member"
                      >
                        <Trash2 className="h-4 w-4" />
                      </button>
                    )}
                  </div>
                </div>
              ))}
            </div>

            {invitations.length > 0 && (
              <div className="border-t border-neutral-200 px-5 py-3 bg-neutral-50">
                <div className="text-xs font-medium text-neutral-500 mb-2">Workspace Invitations</div>
                <div className="space-y-1.5">
                  {invitations.map((inv) => (
                    <div key={inv.id} className="flex items-center justify-between text-xs">
                      <span className="text-neutral-700">
                        {inv.email} <span className="text-neutral-500">({inv.role_slug})</span>
                      </span>
                      <span
                        className={`px-2 py-0.5 rounded-full text-[11px] border ${
                          inv.status === "accepted"
                            ? "bg-emerald-50 text-emerald-700 border-emerald-200"
                            : inv.status === "pending"
                              ? "bg-amber-50 text-amber-800 border-amber-200"
                              : "bg-neutral-100 text-neutral-500 border-neutral-300"
                        }`}
                      >
                        {inv.status}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>

          {/* Roles Matrix */}
          <div className="rounded-xl border border-neutral-200 bg-white overflow-hidden">
            <div className="px-5 py-4 border-b border-neutral-200 flex items-center gap-2">
              <Shield className="h-4 w-4 text-red-600" />
              <h2 className="text-sm font-semibold text-neutral-900">RBAC Roles & Permissions</h2>
            </div>
            <div className="divide-y divide-neutral-200/80">
              {roles.map((role) => (
                <div key={role.id} className="px-5 py-3.5 space-y-2">
                  <div className="flex items-center justify-between">
                    <div>
                      <span className="text-sm font-medium text-neutral-900">{role.name}</span>
                      <span className="ml-2 text-xs font-mono text-red-600">{role.slug}</span>
                    </div>
                    <span className="text-[11px] rounded px-2 py-0.5 bg-neutral-100 text-neutral-700 border border-neutral-300">
                      {role.is_system ? "System Role" : "Custom Role"} • {role.permissions.length} perms
                    </span>
                  </div>
                  <p className="text-xs text-neutral-500">{role.description}</p>
                  <div className="flex flex-wrap gap-1.5">
                    {role.permissions.map((p) => (
                      <span
                        key={p.id}
                        className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-neutral-50 text-neutral-700 border border-neutral-200"
                      >
                        {p.code}
                      </span>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          </div>
        </>
      ) : (
        <div className="rounded-xl border border-neutral-200 bg-white p-8 text-center text-sm text-neutral-500">
          Create your first workspace above or accept an invitation to manage members, RBAC, and projects.
        </div>
      )}
    </div>
  );
}
