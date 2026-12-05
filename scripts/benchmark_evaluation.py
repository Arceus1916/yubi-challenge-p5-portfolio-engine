"""Empirical benchmark script measuring 50-client x 24-month runtime, API latency, & scale."""

import json
import os
import platform
import statistics
import time
from datetime import date
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from src.accounting.reconciliation import reconcile_simulation_account
from src.clients.seed import seed_clients
from src.core.config import get_settings
from src.core.constants import DatasetFrequency
from src.core.logging import configure_logging
from src.main import create_app
from src.market_data.schemas import DatasetImportRequest
from src.market_data.service import MarketDataService
from src.persistence import models as _models  # noqa: F401
from src.persistence.base import Base
from src.persistence.models.account import Account
from src.persistence.models.client import Client
from src.persistence.models.simulation import SimulationAccount, SimulationCycle
from src.persistence.session import dispose_engine, get_engine, get_session_factory
from src.simulation.runner import SimulationRunner
from src.simulation.schemas import SimulationCreateRequest
from src.simulation.service import SimulationInitService


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round((pct / 100.0) * (len(ordered) - 1)))))
    return round(ordered[idx], 3)


def run_benchmarks() -> dict:
    """Execute real 50-client x 24-month benchmark + scale curve + API latency measurements."""
    configure_logging("WARNING")
    db_path = Path("tmp_benchmark.db")
    if db_path.exists():
        db_path.unlink()

    os.environ["DATABASE_URL"] = f"sqlite:///{db_path}"
    get_settings.cache_clear()
    dispose_engine()
    engine = get_engine()
    Base.metadata.create_all(engine)
    session_factory = get_session_factory()

    sample_csv = Path("data/sample/sample_market_24m.csv").read_text(encoding="utf-8")

    # 1. Seed 50 clients + ingest dataset + run full 50x24m workload
    with session_factory() as db:
        t_seed0 = time.perf_counter()
        seed_clients(db, count=50, seed=42)
        ds = MarketDataService.import_dataset_csv(
            db,
            DatasetImportRequest(
                name="Benchmark 24M Dataset",
                source="SYNTHETIC_SAMPLE_SEED_42",
                frequency=DatasetFrequency.DAILY,
                base_currency="USD",
                csv_content=sample_csv,
                min_trading_days=500,
            ),
        )
        t_init_s = round(time.perf_counter() - t_seed0, 3)

        all_accts = list(
            db.scalars(select(Account).join(Client).order_by(Client.client_code.asc())).all()
        )
        scaling_results: list[dict] = []

        # Scaling baseline: 10 accounts & 25 accounts across 24 cycles
        for subset_n in (10, 25):
            subset_ids = [a.id for a in all_accts[:subset_n]]
            sim_sub = SimulationInitService.create_and_initialize_simulation(
                db,
                SimulationCreateRequest(
                    name=f"Scale Baseline {subset_n}",
                    dataset_id=ds.id,
                    start_date=date(2024, 4, 1),
                    end_date=date(2026, 3, 31),
                    evaluation_frequency=DatasetFrequency.MONTHLY,
                    random_seed=42,
                    benchmark_symbol="SPY",
                    account_ids=subset_ids,
                ),
            )
            t0_sub = time.perf_counter()
            res_sub = SimulationRunner.run_simulation(db, sim_sub.simulation.id)
            el_sub = round(time.perf_counter() - t0_sub, 3)
            scaling_results.append(
                {
                    "accounts": subset_n,
                    "cycles": res_sub.cycles_completed,
                    "elapsed_seconds": el_sub,
                    "orders_executed": res_sub.orders_executed,
                    "ms_per_account_cycle": round(
                        (el_sub * 1000.0) / max(1, subset_n * res_sub.cycles_completed), 2
                    ),
                }
            )

        # Full 50-account x 24-month target workload
        sim_full = SimulationInitService.create_and_initialize_simulation(
            db,
            SimulationCreateRequest(
                name="Primary Benchmark 50x24M",
                dataset_id=ds.id,
                start_date=date(2024, 4, 1),
                end_date=date(2026, 3, 31),
                evaluation_frequency=DatasetFrequency.MONTHLY,
                random_seed=42,
                benchmark_symbol="SPY",
            ),
        )
        t0_full = time.perf_counter()
        res_full = SimulationRunner.run_simulation(db, sim_full.simulation.id)
        el_full = round(time.perf_counter() - t0_full, 3)

        scaling_results.append(
            {
                "accounts": 50,
                "cycles": res_full.cycles_completed,
                "elapsed_seconds": el_full,
                "orders_executed": res_full.orders_executed,
                "ms_per_account_cycle": round(
                    (el_full * 1000.0) / max(1, 50 * res_full.cycles_completed), 2
                ),
            }
        )

        # Reconcile all 50 accounts
        sa_ids = list(
            db.scalars(
                select(SimulationAccount.id).where(
                    SimulationAccount.simulation_id == sim_full.simulation.id
                )
            ).all()
        )
        reconciled_all = all(reconcile_simulation_account(db, sid).reconciled for sid in sa_ids)
        sim_id_str = str(sim_full.simulation.id)

        first_client = db.scalar(select(Client).where(Client.client_code == "CLIENT_001"))
        first_client_id = str(first_client.id) if first_client else ""
        cycles_count = int(
            db.scalar(
                select(func.count())
                .select_from(SimulationCycle)
                .where(SimulationCycle.simulation_id == sim_full.simulation.id)
            )
            or 0
        )

    # 2. Measure API Latencies across 15 repeated requests per key endpoint
    app = create_app()
    client = TestClient(app)
    endpoints = {
        "GET /api/v1/health": "/api/v1/health",
        "GET /api/v1/clients": "/api/v1/clients?limit=50",
        "GET /api/v1/analytics/simulations/{id}": f"/api/v1/analytics/simulations/{sim_id_str}",
        "GET /api/v1/compliance/summary": f"/api/v1/compliance/summary?simulation_id={sim_id_str}",
        "GET /api/v1/simulations/{id}/clients/{cid}/portfolio": (
            f"/api/v1/simulations/{sim_id_str}/clients/{first_client_id}/portfolio"
        ),
        "GET /api/v1/decisions": f"/api/v1/decisions?simulation_id={sim_id_str}&limit=50",
    }

    api_latencies: dict[str, dict] = {}
    for label, url in endpoints.items():
        samples_ms: list[float] = []
        # Warm-up 1 call
        r0 = client.get(url)
        assert r0.status_code == 200, f"{label} returned {r0.status_code}"
        for _ in range(15):
            ts = time.perf_counter()
            r = client.get(url)
            assert r.status_code == 200
            samples_ms.append((time.perf_counter() - ts) * 1000.0)
        api_latencies[label] = {
            "p50_ms": _percentile(samples_ms, 50),
            "p95_ms": _percentile(samples_ms, 95),
            "mean_ms": round(statistics.mean(samples_ms), 3),
        }

    analytics_payload = client.get(f"/api/v1/analytics/simulations/{sim_id_str}").json()

    dispose_engine()
    if db_path.exists():
        db_path.unlink()

    out = {
        "environment": {
            "python_version": platform.python_version(),
            "platform": platform.platform(),
            "cpu_count": os.cpu_count(),
            "database_backend": "SQLite (file-backed WAL)",
        },
        "initialization_seconds": t_init_s,
        "primary_50x24m": {
            "simulation_id": sim_id_str,
            "accounts": 50,
            "cycles": cycles_count,
            "elapsed_seconds": el_full,
            "under_180s_budget": el_full < 180.0,
            "orders_executed": res_full.orders_executed,
            "all_accounts_reconciled": reconciled_all,
            "confirmed_breaches": analytics_payload["compliance_summary"]["confirmed_breaches"],
            "prevented_rejections": analytics_payload["compliance_summary"]["prevented_rejections"],
            "aggregate_metrics": analytics_payload["aggregate_metrics"],
        },
        "scaling_curve": scaling_results,
        "api_latencies_ms": api_latencies,
    }

    Path("reports_output").mkdir(exist_ok=True)
    Path("reports_output/benchmark_results.json").write_text(
        json.dumps(out, indent=2), encoding="utf-8"
    )
    print(json.dumps(out, indent=2))
    return out


if __name__ == "__main__":
    run_benchmarks()
