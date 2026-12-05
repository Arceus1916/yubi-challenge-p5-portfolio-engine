"""Canonical one-command 50-client x 24-month evaluation runner and invariant verifier."""

import json
import logging
import os
import time
from datetime import date
from pathlib import Path

from scripts.initialize_database import main as init_db_main
from sqlalchemy import select
from src.accounting.reconciliation import reconcile_simulation_account
from src.analytics.service import AnalyticsService
from src.core.config import get_settings
from src.core.constants import DatasetFrequency
from src.core.logging import configure_logging
from src.persistence.base import Base
from src.persistence.models.market_data import MarketDataset
from src.persistence.models.simulation import SimulationAccount
from src.persistence.session import dispose_engine, get_engine, get_session_factory
from src.reporting.service import ReportingService
from src.simulation.runner import SimulationRunner
from src.simulation.schemas import SimulationCreateRequest
from src.simulation.service import SimulationInitService

logger = logging.getLogger(__name__)


def run_end_to_end_evaluation() -> dict:
    """Initialize DB, execute 50-client 24-month simulation, verify invariants, & export report."""
    t_start = time.perf_counter()
    settings = get_settings()
    configure_logging(settings.log_level)

    # Ensure schema exists if running against an ephemeral/local DB
    if os.environ.get("AUTO_CREATE_SCHEMA", "false").lower() == "true":
        Base.metadata.create_all(get_engine())

    init_db_main()

    session_factory = get_session_factory()
    try:
        with session_factory() as db:
            dataset = db.scalar(
                select(MarketDataset).order_by(MarketDataset.created_at.desc())
            )
            if dataset is None:
                raise RuntimeError("No validated MarketDataset available after initialization")

            sim_detail = SimulationInitService.create_and_initialize_simulation(
                db,
                SimulationCreateRequest(
                    name="Yubi Track 5 — 50-Client 24-Month Evaluation",
                    dataset_id=dataset.id,
                    start_date=date(2024, 4, 1),
                    end_date=date(2026, 3, 31),
                    evaluation_frequency=DatasetFrequency.MONTHLY,
                    base_currency=settings.simulation_base_currency,
                    random_seed=settings.simulation_default_seed,
                    benchmark_symbol="SPY",
                ),
            )
            sim_id = sim_detail.simulation.id

            run_res = SimulationRunner.run_simulation(db, sim_id)
            analytics = AnalyticsService.get_simulation_analytics(db, sim_id)

            # Verify ledger reconciliation across all 50 simulation accounts
            sim_accts = list(
                db.scalars(
                    select(SimulationAccount).where(SimulationAccount.simulation_id == sim_id)
                ).all()
            )
            reconciled_all = all(
                reconcile_simulation_account(db, sa.id).reconciled for sa in sim_accts
            )

            out_dir = Path("reports_output")
            out_dir.mkdir(parents=True, exist_ok=True)
            csv_path = out_dir / "latest_evaluation.csv"
            pdf_path = out_dir / "latest_evaluation.pdf"
            csv_path.write_text(
                ReportingService.export_simulation_csv(db, sim_id), encoding="utf-8"
            )
            pdf_path.write_bytes(ReportingService.export_simulation_pdf(db, sim_id))

            total_elapsed_s = round(time.perf_counter() - t_start, 3)
            summary = {
                "simulation_id": str(sim_id),
                "status": run_res.status.value,
                "accounts": len(sim_accts),
                "cycles_completed": run_res.cycles_completed,
                "total_cycles": run_res.total_cycles,
                "orders_executed": run_res.orders_executed,
                "compliance_summary": analytics["compliance_summary"],
                "aggregate_metrics": analytics["aggregate_metrics"],
                "all_accounts_reconciled": reconciled_all,
                "total_elapsed_seconds": total_elapsed_s,
                "csv_report": str(csv_path),
                "pdf_report": str(pdf_path),
            }
            return summary
    finally:
        dispose_engine()


def main() -> None:
    """CLI entrypoint for one-command sample simulation execution."""
    summary = run_end_to_end_evaluation()
    print(json.dumps(summary, indent=2, default=str))


if __name__ == "__main__":
    main()
