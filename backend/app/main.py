import uuid
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import configure_logging
from app.core.rate_limit import rate_limiter
from app.db.session import get_db_session, get_engine, get_session_factory, reset_db_engine
from app.modules.admin.router import router as admin_router
from app.modules.ai_agent.router import router as ai_agent_router
from app.modules.approvals.router import router as approvals_router
from app.modules.audit.router import router as audit_router
from app.modules.auth.dependencies import get_current_active_user
from app.modules.auth.router import router as auth_router
from app.modules.connectors.router import management_router as connectors_management_router
from app.modules.connectors.router import wire_router as connectors_wire_router
from app.modules.deployments.router import router as deployments_router
from app.modules.executions.router import router as executions_router
from app.modules.incidents.router import router as incidents_router
from app.modules.logs.router import management_router as logs_management_router
from app.modules.logs.router import wire_router as logs_wire_router
from app.modules.monitoring.background import MonitoringBackgroundRunner
from app.modules.monitoring.router import router as monitoring_router
from app.modules.notifications.router import router as notifications_router
from app.modules.operations.router import router as operations_router
from app.modules.projects.router import router as projects_router
from app.modules.rbac.catalog import ensure_system_rbac_seeded
from app.modules.rbac.router import router as rbac_router
from app.modules.security.router import router as security_router
from app.modules.users.models import User
from app.modules.users.router import router as users_router
from app.modules.workspaces.router import router as workspaces_router

MODULE_CATALOG = [
    {"id": "auth", "name": "Authentication & Users", "phase": 1, "status": "active"},
    {"id": "rbac", "name": "Role-Based Access Control", "phase": 2, "status": "active"},
    {"id": "workspaces", "name": "Workspaces & Dashboard", "phase": 2, "status": "active"},
    {"id": "projects", "name": "Projects & Settings", "phase": 2, "status": "active"},
    {"id": "connectors", "name": "Infrastructure Connections", "phase": 3, "status": "active"},
    {"id": "infrastructure", "name": "Kubernetes & Docker", "phase": 4, "status": "active"},
    {"id": "monitoring", "name": "Infrastructure Monitoring", "phase": 5, "status": "active"},
    {"id": "logs", "name": "Centralized Log Management", "phase": 6, "status": "active"},
    {"id": "incidents", "name": "Incident Management", "phase": 8, "status": "active"},
    {"id": "ai_agent", "name": "LangGraph AI Troubleshooting", "phase": 7, "status": "active"},
    {"id": "approvals", "name": "Approval & Execution Engine", "phase": 10, "status": "active"},
    {"id": "deployments", "name": "Deployments & Rollbacks", "phase": 18, "status": "active"},
    {"id": "operations", "name": "Scaling & Operations", "phase": 18, "status": "active"},
    {"id": "audit", "name": "Audit Logging", "phase": 11, "status": "active"},
    {"id": "security", "name": "Security & Secret Vault", "phase": 11, "status": "active"},
]


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    settings.validate_production_readiness()
    configure_logging(settings.nexus_log_level)
    get_engine()
    try:
        async with get_session_factory()() as session:
            await ensure_system_rbac_seeded(session)
    except Exception:
        # Tables may not exist yet before initial Alembic migration.
        pass
    bg_runner = MonitoringBackgroundRunner(settings)
    if settings.nexus_env != "test":
        bg_runner.start()
    yield
    await bg_runner.stop()
    await rate_limiter.close()
    await reset_db_engine()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.nexus_app_name,
        version="0.1.0",
        docs_url="/api/docs" if not settings.is_production else None,
        redoc_url=None,
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Correlation-Id"],
    )

    @app.middleware("http")
    async def correlation_and_security_headers(request: Request, call_next):
        correlation_id = request.headers.get("X-Correlation-Id") or f"req_{uuid.uuid4().hex[:16]}"
        request.state.correlation_id = correlation_id
        response = await call_next(request)
        response.headers["X-Correlation-Id"] = correlation_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        return response

    register_exception_handlers(app)

    @app.get("/health/live", tags=["Health"])
    async def health_live() -> dict:
        return {"status": "ok", "service": "nexus-ai-backend"}

    @app.get("/health/ready", tags=["Health"])
    async def health_ready(
        session: AsyncSession = Depends(get_db_session),
        cfg: Settings = Depends(get_settings),
    ) -> JSONResponse:
        db_ok = False
        try:
            await session.execute(text("SELECT 1"))
            db_ok = True
        except Exception:
            db_ok = False

        redis_configured = bool(cfg.redis_url)
        redis_ok, _redis_err = await rate_limiter.ping_health(cfg)
        redis_required = cfg.is_production and cfg.rate_limit_enabled
        overall_ok = db_ok and (redis_ok if (redis_configured and redis_required) else True)

        status_code = status.HTTP_200_OK if overall_ok else status.HTTP_503_SERVICE_UNAVAILABLE
        db_driver = cfg.database_url.split("://", 1)[0]
        return JSONResponse(
            status_code=status_code,
            content={
                "status": "ready" if overall_ok else "degraded",
                "database": {"connected": db_ok, "driver": db_driver},
                "redis": {
                    "configured": redis_configured,
                    "connected": redis_ok if redis_configured else False,
                },
                "environment": cfg.nexus_env,
            },
        )

    @app.get(f"{settings.nexus_api_prefix}/system/modules", tags=["System"])
    async def get_system_modules(
        _current_user: User = Depends(get_current_active_user),
    ) -> dict:
        return {
            "platform": settings.nexus_app_name,
            "environment": settings.nexus_env,
            "modules": MODULE_CATALOG,
        }

    app.include_router(auth_router, prefix=settings.nexus_api_prefix)
    app.include_router(users_router, prefix=settings.nexus_api_prefix)
    app.include_router(workspaces_router, prefix=settings.nexus_api_prefix)
    app.include_router(rbac_router, prefix=settings.nexus_api_prefix)
    app.include_router(projects_router, prefix=settings.nexus_api_prefix)
    app.include_router(connectors_management_router, prefix=settings.nexus_api_prefix)
    app.include_router(connectors_wire_router, prefix=settings.nexus_api_prefix)
    app.include_router(monitoring_router, prefix=settings.nexus_api_prefix)
    app.include_router(logs_management_router, prefix=settings.nexus_api_prefix)
    app.include_router(logs_wire_router, prefix=settings.nexus_api_prefix)
    app.include_router(ai_agent_router, prefix=settings.nexus_api_prefix)
    app.include_router(incidents_router, prefix=settings.nexus_api_prefix)
    app.include_router(approvals_router, prefix=settings.nexus_api_prefix)
    app.include_router(executions_router, prefix=settings.nexus_api_prefix)
    app.include_router(deployments_router, prefix=settings.nexus_api_prefix)
    app.include_router(operations_router, prefix=settings.nexus_api_prefix)
    app.include_router(audit_router, prefix=settings.nexus_api_prefix)
    app.include_router(notifications_router, prefix=settings.nexus_api_prefix)
    app.include_router(admin_router, prefix=settings.nexus_api_prefix)
    app.include_router(security_router, prefix=settings.nexus_api_prefix)

    return app


app = create_app()
