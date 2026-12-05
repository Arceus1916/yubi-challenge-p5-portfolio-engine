"""Phase 7 performance & throughput budget test."""

import time
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from src.clients.seed import seed_clients
from src.core.constants import DatasetFrequency
from src.market_data.schemas import DatasetImportRequest
from src.market_data.service import MarketDataService
from src.persistence import models as _models  # noqa: F401
from src.persistence.base import Base
from src.simulation.runner import SimulationRunner
from src.simulation.schemas import SimulationCreateRequest
from src.simulation.service import SimulationInitService


@pytest.fixture()
def db_session():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _fk_on(dbapi_conn, _rec):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(engine)
    session_cls = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    session = session_cls()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def test_multi_client_cycle_throughput_within_budget(db_session) -> None:
    """10 clients x 6 monthly cycles completes with bounded per-account-cycle latency."""
    assert seed_clients(db_session, count=10, seed=42) == 10
    sample_csv = Path("data/sample/sample_market_24m.csv").read_text(encoding="utf-8")
    ds = MarketDataService.import_dataset_csv(
        db_session,
        DatasetImportRequest(
            name="Perf Budget DS",
            source="SYNTHETIC_SAMPLE_SEED_42",
            frequency=DatasetFrequency.DAILY,
            base_currency="USD",
            csv_content=sample_csv,
            min_trading_days=500,
        ),
    )
    sim = SimulationInitService.create_and_initialize_simulation(
        db_session,
        SimulationCreateRequest(
            name="Perf 10x6 Sim",
            dataset_id=ds.id,
            start_date=date(2024, 4, 1),
            end_date=date(2024, 9, 30),
            evaluation_frequency=DatasetFrequency.MONTHLY,
            random_seed=42,
            benchmark_symbol="SPY",
        ),
    )
    t0 = time.perf_counter()
    res = SimulationRunner.run_simulation(db_session, sim.simulation.id)
    elapsed_s = time.perf_counter() - t0
    assert res.status.value == "COMPLETED"
    assert res.cycles_completed == 6
    # 60 account-cycles budget well under 30s (translates to <150s for 1200 account-cycles)
    assert elapsed_s < 30.0
