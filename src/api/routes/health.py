"""Health and readiness endpoints."""

import logging

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from src.core.config import get_settings
from src.persistence.session import check_database_health, get_db

logger = logging.getLogger(__name__)
router = APIRouter(tags=["Health"])


class HealthResponse(BaseModel):
    """Service health status payload."""

    status: str
    service: str
    environment: str
    database: str


@router.get("/health", response_model=HealthResponse)
@router.get("/api/v1/health", response_model=HealthResponse)
def health_check(db: Session = Depends(get_db)) -> HealthResponse | JSONResponse:
    """Return service and database connectivity status (503 when DB is unavailable)."""
    settings = get_settings()
    db_status = "ok"
    try:
        check_database_health(db)
    except Exception as exc:
        logger.warning("Database health check failed: %s", type(exc).__name__)
        db_status = "unavailable"

    payload = HealthResponse(
        status="ok" if db_status == "ok" else "degraded",
        service=settings.app_name,
        environment=settings.app_env,
        database=db_status,
    )
    if db_status != "ok":
        return JSONResponse(status_code=503, content=payload.model_dump())
    return payload
