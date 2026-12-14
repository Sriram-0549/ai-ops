import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from app.core.config import get_settings
from app.db.base import Base
from app.modules.admin.models import WorkspaceConfiguration  # noqa: F401
from app.modules.ai_agent.models import (  # noqa: F401
    AIInvestigation,
    InvestigationFinding,
    InvestigationToolCall,
    ProposalAuditEvent,
    RemediationProposal,
)
from app.modules.approvals.models import (  # noqa: F401
    ApprovalDecision,
    ApprovalHistoryEvent,
    ApprovalRequest,
)
from app.modules.audit.models import AuditRecord  # noqa: F401
from app.modules.auth.models import UserSession  # noqa: F401
from app.modules.connectors.models import Connector, ConnectorEvent, ConnectorToken  # noqa: F401
from app.modules.executions.models import ExecutionAuditEvent, ExecutionJob  # noqa: F401
from app.modules.incidents.models import (  # noqa: F401
    Incident,
    IncidentEvidenceRef,
    IncidentTimelineEvent,
)
from app.modules.logs.models import (  # noqa: F401
    KubernetesEventRecord,
    LogCollectionStatus,
    LogEntry,
)
from app.modules.monitoring.models import (  # noqa: F401
    AlertInstance,
    AlertRule,
    InfrastructureResource,
    MonitoringCollectionRecord,
    MonitoringMetric,
    ResourceInventoryHistory,
)
from app.modules.notifications.models import NotificationRecord  # noqa: F401
from app.modules.projects.models import Project, ProjectMember  # noqa: F401
from app.modules.rbac.models import Permission, Role, RolePermission  # noqa: F401
from app.modules.security.models import SecretEntry  # noqa: F401
from app.modules.users.models import User  # noqa: F401
from app.modules.workspaces.models import Workspace, WorkspaceInvitation, WorkspaceMember  # noqa: F401

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def get_database_url() -> str:
    return get_settings().database_url


def run_migrations_offline() -> None:
    url = get_database_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    configuration = config.get_section(config.config_ini_section, {})
    configuration["sqlalchemy.url"] = get_database_url()
    connectable = async_engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


def run_migrations_online() -> None:
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
