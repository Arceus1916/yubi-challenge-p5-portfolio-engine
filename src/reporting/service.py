"""Structured JSON, CSV, and PDF report generator referencing actual simulation metrics."""

import csv
import io
from uuid import UUID

from fpdf import FPDF
from fpdf.enums import XPos, YPos
from sqlalchemy.orm import Session

from src.analytics.service import AnalyticsService
from src.core.exceptions import EntityNotFoundError
from src.market_data.repository import MarketDataRepository
from src.persistence.models.simulation import Simulation


def _pdf_safe(value: object) -> str:
    """Normalize text cleanly to latin-1 for built-in PDF Helvetica fonts."""
    text = str(value).replace("\u2014", "-").replace("\u2013", "-")
    return text.encode("latin-1", "replace").decode("latin-1")


class ReportingService:
    """Compiles auditable evaluation reports referencing dataset & simulation provenance."""

    @staticmethod
    def build_simulation_report(db: Session, simulation_id: UUID) -> dict:
        sim = db.get(Simulation, simulation_id)
        if sim is None:
            raise EntityNotFoundError(f"Simulation {simulation_id} not found")
        ds = MarketDataRepository.get_dataset(db, sim.dataset_id)
        analytics = AnalyticsService.get_simulation_analytics(db, simulation_id)

        return {
            "report_title": f"Simulation Evaluation Report - {sim.name}",
            "simulation_id": str(sim.id),
            "status": sim.status,
            "period": {
                "start_date": sim.start_date.isoformat(),
                "end_date": sim.end_date.isoformat(),
                "frequency": sim.evaluation_frequency,
                "base_currency": sim.base_currency,
            },
            "dataset_provenance": {
                "dataset_id": str(sim.dataset_id),
                "name": ds.name if ds else "UNKNOWN",
                "source": ds.source if ds else "UNKNOWN",
                "file_checksum": ds.file_checksum if ds else "UNKNOWN",
            },
            "aggregate_metrics": analytics["aggregate_metrics"],
            "benchmark": analytics["benchmark"],
            "compliance_summary": analytics["compliance_summary"],
            "agent_effectiveness": analytics["agent_effectiveness"],
            "client_metrics": analytics["client_metrics"],
        }

    @staticmethod
    def export_simulation_csv(db: Session, simulation_id: UUID) -> str:
        report = ReportingService.build_simulation_report(db, simulation_id)
        buf = io.StringIO()
        writer = csv.writer(buf, lineterminator="\n")
        writer.writerow(
            [
                "account_id",
                "total_return",
                "annualized_return",
                "volatility",
                "sharpe_ratio",
                "maximum_drawdown",
            ]
        )
        for cm in report["client_metrics"]:
            writer.writerow(
                [
                    cm["account_id"],
                    cm["total_return"],
                    cm["annualized_return"],
                    cm["volatility"],
                    cm["sharpe_ratio"],
                    cm["maximum_drawdown"],
                ]
            )
        return buf.getvalue()

    @staticmethod
    def export_simulation_pdf(db: Session, simulation_id: UUID) -> bytes:
        report = ReportingService.build_simulation_report(db, simulation_id)
        pdf = FPDF()
        pdf.add_page()
        pdf.set_font("Helvetica", "B", 14)
        pdf.cell(
            0,
            10,
            _pdf_safe(report["report_title"]),
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )
        pdf.set_font("Helvetica", "", 10)
        pdf.cell(
            0,
            7,
            _pdf_safe(f"Simulation ID: {report['simulation_id']}"),
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )
        pdf.cell(
            0,
            7,
            _pdf_safe(f"Status: {report['status']}"),
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )
        p = report["period"]
        period_line = (
            f"Period: {p['start_date']} to {p['end_date']} "
            f"({p['frequency']}, {p['base_currency']})"
        )
        pdf.cell(0, 7, _pdf_safe(period_line), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        ds = report["dataset_provenance"]
        pdf.cell(
            0,
            7,
            _pdf_safe(f"Dataset: {ds['name']} | Source: {ds['source']}"),
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )
        pdf.cell(
            0,
            7,
            _pdf_safe(f"Checksum: {ds['file_checksum']}"),
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )
        pdf.ln(4)

        comp = report["compliance_summary"]
        pdf.set_font("Helvetica", "B", 12)
        pdf.cell(
            0,
            8,
            "Compliance & Safety Summary",
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )
        pdf.set_font("Helvetica", "", 10)
        comp_line = (
            f"Proposals: {comp['total_proposals']} | Prevented Rejections: "
            f"{comp['prevented_rejections']} | Executed Orders: {comp['executed_orders']} | "
            f"Confirmed Breaches: {comp['confirmed_breaches']}"
        )
        pdf.cell(0, 7, _pdf_safe(comp_line), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.ln(4)

        agg = report["aggregate_metrics"] or {}
        pdf.set_font("Helvetica", "B", 12)
        pdf.cell(0, 8, "Aggregate Performance", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.set_font("Helvetica", "", 10)
        for key in (
            "total_return",
            "annualized_return",
            "volatility",
            "sharpe_ratio",
            "maximum_drawdown",
            "benchmark_return",
        ):
            pdf.cell(0, 6, _pdf_safe(f"{key}: {agg.get(key)}"), new_x=XPos.LMARGIN, new_y=YPos.NEXT)

        return bytes(pdf.output())
