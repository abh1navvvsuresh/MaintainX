import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import api_router
from app.core.config import get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import RequestLoggingMiddleware, configure_logging
from app.core.middleware import Metrics, SecurityAndLimitsMiddleware, build_limiter
from app.database.session import SessionLocal
from app.telemetry.bus import create_bus
from app.telemetry.runtime import TelemetryRuntime


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    runtime: TelemetryRuntime | None = None
    if settings.telemetry_runtime_enabled:
        try:
            runtime = TelemetryRuntime(SessionLocal, create_bus(settings.redis_url), tick_seconds=settings.simulator_tick_seconds)
            await runtime.start()
            app.state.telemetry = runtime
        except Exception:  # noqa: BLE001 - the API must still serve if telemetry cannot start
            logging.getLogger("maintainx.telemetry").exception("telemetry runtime failed to start")
            runtime = None
    agents = None
    if settings.telemetry_runtime_enabled:
        try:
            from app.agents.service import get_agent_service

            agents = get_agent_service()
            if runtime is not None:
                runtime.on_alerts = agents.trigger_for_alerts
        except Exception:  # noqa: BLE001 - investigations unavailable, everything else still works
            logging.getLogger("maintainx.agents").exception("agent service failed to start")
    yield
    if runtime is not None:
        await runtime.stop()
    if agents is not None:
        agents.shutdown()


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging()
    app = FastAPI(
        title=f"{settings.app_name} API",
        version="0.1.0",
        description="Predictive maintenance platform API. Interactive docs at /docs.",
        lifespan=lifespan,
    )
    app.state.metrics = Metrics()
    app.state.api_limiter = build_limiter(settings.redis_url, settings.api_rate_limit_per_minute, 60, "ratelimit:api")
    app.add_middleware(SecurityAndLimitsMiddleware, limiter=app.state.api_limiter, metrics=app.state.metrics)
    app.add_middleware(RequestLoggingMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    register_exception_handlers(app)
    app.include_router(api_router, prefix=settings.api_prefix)
    from app.api.system import metrics_router

    app.include_router(metrics_router)
    return app


app = create_app()
