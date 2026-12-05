"""Portfolio analytics and evaluation report export routes."""

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from src.analytics.service import AnalyticsService
from src.persistence.session import get_db
from src.reporting.service import ReportingService

router = APIRouter(prefix="/api/v1", tags=["Analytics & Reports"])


@router.get("/analytics/simulations/{simulation_id}")
def get_simulation_analytics(simulation_id: UUID, db: Session = Depends(get_db)) -> dict:
    """Return full quantitative analytics, equity curve, compliance, and agent metrics."""
    return AnalyticsService.get_simulation_analytics(db, simulation_id)


@router.get("/simulations/{simulation_id}/report")
def get_simulation_report(simulation_id: UUID, db: Session = Depends(get_db)) -> dict:
    """Return structured JSON evaluation report for a simulation."""
    return ReportingService.build_simulation_report(db, simulation_id)


@router.get("/simulations/{simulation_id}/report/export")
def export_simulation_report(
    simulation_id: UUID,
    fmt: str = Query(default="csv", pattern="^(csv|pdf|json)$"),
    db: Session = Depends(get_db),
) -> Response:
    """Export evaluation report as CSV, PDF, or JSON."""
    if fmt == "csv":
        csv_text = ReportingService.export_simulation_csv(db, simulation_id)
        return Response(
            content=csv_text,
            media_type="text/csv",
            headers={
                "Content-Disposition": f'attachment; filename="simulation_{simulation_id}.csv"'
            },
        )
    if fmt == "pdf":
        pdf_bytes = ReportingService.export_simulation_pdf(db, simulation_id)
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={
                "Content-Disposition": f'attachment; filename="simulation_{simulation_id}.pdf"'
            },
        )
    import json

    report = ReportingService.build_simulation_report(db, simulation_id)
    return Response(content=json.dumps(report, default=str), media_type="application/json")
