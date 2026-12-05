"""FastAPI application entrypoint."""

from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from src.api.exception_handlers import register_exception_handlers
from src.api.routes.agents import router as agents_router
from src.api.routes.analytics_reports import router as analytics_reports_router
from src.api.routes.clients import router as clients_router
from src.api.routes.decisions_compliance import router as decisions_compliance_router
from src.api.routes.health import router as health_router
from src.api.routes.market_data import router as market_data_router
from src.api.routes.simulations import router as simulations_router
from src.core.config import get_settings
from src.core.logging import configure_logging, correlation_id_var
from src.persistence.session import dispose_engine


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize structured logging on startup and dispose DB pools on shutdown."""
    settings = get_settings()
    configure_logging(settings.log_level)
    try:
        yield
    finally:
        dispose_engine()


def create_app() -> FastAPI:
    """Construct and configure the FastAPI application."""
    settings = get_settings()

    app = FastAPI(
        title="Autonomous Multi-Agent Portfolio Management System",
        version="0.1.0",
        description="Yubi Engineering Campus Challenge — Track 5",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def correlation_middleware(request: Request, call_next):
        cid = (request.headers.get("X-Correlation-ID") or "").strip() or str(uuid4())
        token = correlation_id_var.set(cid)
        try:
            response = await call_next(request)
            response.headers["X-Correlation-ID"] = cid
            return response
        finally:
            correlation_id_var.reset(token)

    register_exception_handlers(app)
    app.include_router(health_router)
    app.include_router(clients_router)
    app.include_router(market_data_router)
    app.include_router(simulations_router)
    app.include_router(agents_router)
    app.include_router(decisions_compliance_router)
    app.include_router(analytics_reports_router)
    return app


app = create_app()
