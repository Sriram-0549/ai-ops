from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.rbac.models import Permission, Role, RolePermission

PERMISSIONS_CATALOG: list[tuple[str, str, str]] = [
    ("dashboard.read", "workspaces", "View workspace dashboard summary"),
    ("workspaces.manage", "workspaces", "Update or archive workspace settings"),
    ("members.read", "workspaces", "View workspace members and invitations"),
    ("members.manage", "workspaces", "Invite, update roles, and remove workspace members"),
    ("rbac.read", "rbac", "View roles and permission catalog"),
    ("rbac.manage", "rbac", "Create and manage custom workspace roles"),
    ("projects.read", "projects", "View projects and project settings"),
    ("projects.write", "projects", "Create and update projects and settings"),
    ("projects.delete", "projects", "Archive or delete projects"),
    ("connectors.read", "connectors", "View infrastructure connectors and status"),
    ("connectors.manage", "connectors", "Register, rotate, and revoke connectors"),
    ("infra.read", "infrastructure", "View Kubernetes and Docker inventory"),
    ("monitoring.read", "monitoring", "View infrastructure metrics and alerts"),
    ("monitoring.manage", "monitoring", "Create and update alert rules"),
    ("logs.read", "logs", "Query centralized logs and events"),
    ("incidents.read", "incidents", "View incidents and timelines"),
    ("incidents.write", "incidents", "Create, update, acknowledge, and reopen incidents"),
    ("incidents.assign", "incidents", "Assign and reassign incidents to workspace members"),
    ("incidents.resolve", "incidents", "Resolve incidents with resolution summary"),
    ("incidents.close", "incidents", "Close resolved or active incidents"),
    ("ai.read", "ai_agent", "View AI investigations and proposals"),
    ("ai.investigate", "ai_agent", "Trigger AI troubleshooting investigations"),
    ("approvals.read", "approvals", "View approval requests and decisions"),
    ("approvals.request", "approvals", "Submit operational approval requests"),
    ("approvals.decide", "approvals", "Approve or reject operational requests"),
    ("executions.read", "executions", "View execution jobs and results"),
    ("executions.run", "executions", "Execute allowlisted actions from verified approvals"),
    ("deployments.read", "deployments", "View deployment and rollback history"),
    ("deployments.operate", "deployments", "Propose deployment restarts or rollbacks"),
    ("operations.operate", "operations", "Propose scaling or container operations"),
    ("audit.read", "audit", "View workspace audit logs"),
    ("audit.export", "audit", "Export workspace audit logs"),
    ("security.read", "security", "View workspace security policies"),
    ("security.manage", "security", "Manage security policies and encrypted secrets"),
]

ALL_PERMISSION_CODES = {code for code, _, _ in PERMISSIONS_CATALOG}

SYSTEM_ROLE_DEFINITIONS: dict[str, dict[str, object]] = {
    "owner": {
        "name": "Owner",
        "description": "Full workspace ownership, billing/lifecycle, RBAC, security, and operations.",
        "permissions": ALL_PERMISSION_CODES,
    },
    "admin": {
        "name": "Administrator",
        "description": "Manage members, roles, connectors, security policies, and operations.",
        "permissions": ALL_PERMISSION_CODES - {"workspaces.manage"},
    },
    "operator": {
        "name": "Operator",
        "description": "Investigate incidents, approve/reject actions, and manage alerts.",
        "permissions": {
            "dashboard.read",
            "members.read",
            "rbac.read",
            "projects.read",
            "connectors.read",
            "infra.read",
            "monitoring.read",
            "monitoring.manage",
            "logs.read",
            "incidents.read",
            "incidents.write",
            "incidents.assign",
            "incidents.resolve",
            "incidents.close",
            "ai.read",
            "ai.investigate",
            "approvals.read",
            "approvals.request",
            "approvals.decide",
            "executions.read",
            "executions.run",
            "deployments.read",
            "deployments.operate",
            "operations.operate",
            "audit.read",
        },
    },
    "developer": {
        "name": "Developer",
        "description": "Manage projects, run AI investigations, and request operational approvals.",
        "permissions": {
            "dashboard.read",
            "members.read",
            "rbac.read",
            "projects.read",
            "projects.write",
            "connectors.read",
            "infra.read",
            "monitoring.read",
            "logs.read",
            "incidents.read",
            "incidents.write",
            "incidents.assign",
            "incidents.resolve",
            "incidents.close",
            "ai.read",
            "ai.investigate",
            "approvals.read",
            "approvals.request",
            "executions.read",
            "deployments.read",
            "deployments.operate",
            "operations.operate",
        },
    },
    "viewer": {
        "name": "Viewer",
        "description": "Read-only access to workspace dashboards, projects, metrics, logs, and incidents.",
        "permissions": {
            "dashboard.read",
            "members.read",
            "rbac.read",
            "projects.read",
            "connectors.read",
            "infra.read",
            "monitoring.read",
            "logs.read",
            "incidents.read",
            "ai.read",
            "approvals.read",
            "executions.read",
            "deployments.read",
        },
    },
}


async def ensure_system_rbac_seeded(session: AsyncSession) -> None:
    """Idempotently seed canonical permissions and system roles."""
    existing_perms = {
        perm.code: perm
        for perm in (await session.execute(select(Permission))).scalars().all()
    }
    for code, module, description in PERMISSIONS_CATALOG:
        if code not in existing_perms:
            perm = Permission(code=code, module=module, description=description)
            session.add(perm)
            existing_perms[code] = perm
    await session.flush()

    existing_roles = {
        role.slug: role
        for role in (
            await session.execute(
                select(Role).where(Role.workspace_id.is_(None), Role.is_system.is_(True))
            )
        )
        .scalars()
        .all()
    }

    for slug, meta in SYSTEM_ROLE_DEFINITIONS.items():
        role = existing_roles.get(slug)
        if role is None:
            role = Role(
                workspace_id=None,
                name=str(meta["name"]),
                slug=slug,
                is_system=True,
                description=str(meta["description"]),
            )
            session.add(role)
            await session.flush()
            existing_roles[slug] = role

        current_links = set(
            (
                await session.execute(
                    select(RolePermission.permission_id).where(RolePermission.role_id == role.id)
                )
            )
            .scalars()
            .all()
        )
        target_codes: set[str] = meta["permissions"]  # type: ignore[assignment]
        for code in target_codes:
            perm = existing_perms[code]
            if perm.id not in current_links:
                session.add(RolePermission(role_id=role.id, permission_id=perm.id))

    await session.commit()
