"""Phase 3 integration tests: market data validation, temporal safety, and simulation init."""

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from src.clients.seed import seed_assets, seed_clients
from src.core.constants import DatasetFrequency, SimulationStatus
from src.core.exceptions import InvalidStateTransitionError, MarketDataValidationError
from src.main import create_app
from src.market_data.schemas import DatasetImportRequest
from src.market_data.service import MarketDataService
from src.persistence import models as _models  # noqa: F401
from src.persistence.base import Base
from src.persistence.models.account import Account
from src.persistence.models.simulation import (
    Simulation,
    SimulationAccountState,
    SimulationCashLedger,
    SimulationCycle,
)
from src.persistence.session import get_db
from src.simulation.service import SimulationInitService


@pytest.fixture()
def db_session():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _enable_fk(dbapi_conn, _conn_record):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(engine)
    session_factory = sessionmaker(
        bind=engine, autoflush=False, autocommit=False, expire_on_commit=False
    )
    with session_factory() as session:
        yield session


def test_market_data_validation_rejects_corrupt_datasets(db_session) -> None:
    seed_assets(db_session)

    bad_csvs = [
        # Missing close_price column
        "symbol,observation_date,open_price\nSPY,2025-01-02,100\n",
        # Unknown symbol
        "symbol,observation_date,close_price\nZZZZ,2025-01-02,100\n",
        # Negative price
        "symbol,observation_date,close_price\nSPY,2025-01-02,-5\n",
        # High < Low
        "symbol,observation_date,open_price,high_price,low_price,close_price\n"
        "SPY,2025-01-02,100,98,99,99\n",
        # Duplicate observation
        "symbol,observation_date,close_price\nSPY,2025-01-02,100\nSPY,2025-01-02,101\n",
        # Non-chronological sequence
        "symbol,observation_date,close_price\nSPY,2025-01-03,100\nSPY,2025-01-02,99\n",
        # Currency mismatch
        "symbol,observation_date,close_price,currency\nSPY,2025-01-02,100,EUR\n",
        # Missing date for one asset (no silent fabrication)
        "symbol,observation_date,close_price\n"
        "SPY,2025-01-02,100\nSPY,2025-01-03,101\nSPY,2025-01-06,102\n"
        "SPY,2025-01-07,103\nSPY,2025-01-08,104\n"
        "TLT,2025-01-02,90\nTLT,2025-01-03,91\nTLT,2025-01-07,92\nTLT,2025-01-08,93\n",
    ]

    for csv_text in bad_csvs:
        with pytest.raises(MarketDataValidationError):
            MarketDataService.import_dataset_csv(
                db_session,
                DatasetImportRequest(
                    name="Bad Dataset",
                    source="TEST",
                    frequency=DatasetFrequency.DAILY,
                    base_currency="USD",
                    csv_content=csv_text,
                    min_trading_days=1,
                ),
            )


def test_sample_dataset_temporal_isolation_and_50_client_sim_init(db_session) -> None:
    created = seed_clients(db_session, count=50, seed=42)
    assert created == 50

    sample_csv = Path("data/sample/sample_market_24m.csv").read_text(encoding="utf-8")
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db_session
    client = TestClient(app)

    imp_resp = client.post(
        "/api/v1/market-data/datasets/import",
        json={
            "name": "Sample 24M Dataset",
            "source": "SYNTHETIC_SAMPLE_SEED_42",
            "frequency": "DAILY",
            "base_currency": "USD",
            "csv_content": sample_csv,
            "min_trading_days": 500,
        },
    )
    assert imp_resp.status_code == 201
    ds = imp_resp.json()
    dataset_id = ds["id"]
    assert ds["status"] == "VALIDATED"
    assert len(ds["file_checksum"]) == 64

    # Temporal boundary INV-13: query up to 2024-06-28 must exclude all dates after 2024-06-28
    prices_resp = client.get(
        f"/api/v1/market-data/datasets/{dataset_id}/prices?as_of_date=2024-06-28"
    )
    assert prices_resp.status_code == 200
    obs_dates = {row["observation_date"] for row in prices_resp.json()}
    assert max(obs_dates) <= "2024-06-28"

    # Initialize 24-month monthly simulation across all 50 accounts
    sim_resp = client.post(
        "/api/v1/simulations",
        json={
            "name": "50-Client 24M Evaluation",
            "dataset_id": dataset_id,
            "start_date": "2024-04-01",
            "end_date": "2026-03-31",
            "evaluation_frequency": "MONTHLY",
            "base_currency": "USD",
            "random_seed": 42,
        },
    )
    assert sim_resp.status_code == 201
    sim_detail = sim_resp.json()
    sim = sim_detail["simulation"]
    assert sim["status"] == "READY"
    assert sim["account_count"] == 50
    assert sim["total_cycles"] == 24
    assert len(sim_detail["accounts"]) == 50

    # Verify isolated state & ledger entries match initial_cash, and baseline accounts untouched
    sim_states = db_session.scalars(select(SimulationAccountState)).all()
    assert len(sim_states) == 50
    assert all(s.state_version == 1 and s.last_completed_cycle == 0 for s in sim_states)

    sim_ledgers = db_session.scalars(select(SimulationCashLedger)).all()
    assert len(sim_ledgers) == 50
    assert all(
        ledger.amount == ledger.balance_after and ledger.amount >= Decimal("100000.0000")
        for ledger in sim_ledgers
    )

    baseline_versions = {a.account_version for a in db_session.scalars(select(Account)).all()}
    assert baseline_versions == {1}

    # Snapshot creation & immutability
    first_cycle = db_session.scalar(
        select(SimulationCycle).where(SimulationCycle.cycle_number == 1)
    )
    assert first_cycle is not None
    sim_orm = db_session.get(Simulation, first_cycle.simulation_id)
    assert sim_orm is not None
    snap1 = MarketDataService.get_or_create_snapshot(
        db_session,
        simulation_id=first_cycle.simulation_id,
        cycle_id=first_cycle.id,
        dataset_id=sim_orm.dataset_id,
        market_date=first_cycle.market_date,
    )
    snap2 = MarketDataService.get_or_create_snapshot(
        db_session,
        simulation_id=first_cycle.simulation_id,
        cycle_id=first_cycle.id,
        dataset_id=sim_orm.dataset_id,
        market_date=first_cycle.market_date,
    )
    assert snap1.id == snap2.id
    assert snap1.snapshot_hash == snap2.snapshot_hash

    # State machine INV-10: invalid transition READY -> COMPLETED must be rejected
    with pytest.raises(InvalidStateTransitionError):
        SimulationInitService.transition_status(db_session, sim_orm, SimulationStatus.COMPLETED)

    # Reject simulation outside dataset date coverage
    bad_sim = client.post(
        "/api/v1/simulations",
        json={
            "name": "Out of Coverage",
            "dataset_id": dataset_id,
            "start_date": "2020-01-01",
            "end_date": "2026-03-31",
            "evaluation_frequency": "MONTHLY",
        },
    )
    assert bad_sim.status_code == 422
    assert date.fromisoformat("2024-04-01") < date.fromisoformat("2026-03-31")


def test_phase3_adversarial_regressions_empty_accounts_benchmark_checksum_ohlc(db_session) -> None:
    from uuid import uuid4

    from src.core.constants import ClientStatus
    from src.persistence.models.client import Client

    seed_clients(db_session, count=3, seed=42)
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db_session
    client = TestClient(app)

    # Extra bad CSVs: open_price > high_price, close_price = 0, NaN, Numeric(20,8) overflow
    for csv_text in [
        "symbol,observation_date,open_price,high_price,low_price,close_price\n"
        "SPY,2025-01-02,110,105,99,102\n",
        "symbol,observation_date,close_price\nSPY,2025-01-02,0\n",
        "symbol,observation_date,close_price\nSPY,2025-01-02,NaN\n",
        "symbol,observation_date,close_price\nSPY,2025-01-02,1000000000000000\n",
    ]:
        resp = client.post(
            "/api/v1/market-data/datasets/import",
            json={
                "name": "Bad OHLC/Precision",
                "source": "TEST",
                "frequency": "DAILY",
                "base_currency": "USD",
                "csv_content": csv_text,
                "min_trading_days": 1,
            },
        )
        assert resp.status_code == 422

    # Valid BOM-prefixed CSV import succeeds once, duplicate checksum returns 422
    bom_csv = (
        "\ufeffsymbol,observation_date,close_price\n"
        "SPY,2025-01-02,100\nSPY,2025-01-03,101\nSPY,2025-01-06,102\n"
        "SPY,2025-01-07,103\nSPY,2025-01-08,104\n"
    )
    imp1 = client.post(
        "/api/v1/market-data/datasets/import",
        json={
            "name": "BOM Valid Dataset",
            "source": "TEST",
            "frequency": "DAILY",
            "base_currency": "USD",
            "csv_content": bom_csv,
            "min_trading_days": 5,
        },
    )
    assert imp1.status_code == 201
    ds_id = imp1.json()["id"]

    imp_dup = client.post(
        "/api/v1/market-data/datasets/import",
        json={
            "name": "Duplicate Checksum Dataset",
            "source": "TEST",
            "frequency": "DAILY",
            "base_currency": "USD",
            "csv_content": bom_csv,
            "min_trading_days": 5,
        },
    )
    assert imp_dup.status_code == 422

    # account_ids: [] returns 422 (does NOT silently enroll all accounts)
    empty_accts = client.post(
        "/api/v1/simulations",
        json={
            "name": "Empty Account List",
            "dataset_id": ds_id,
            "start_date": "2025-01-02",
            "end_date": "2025-01-08",
            "evaluation_frequency": "DAILY",
            "account_ids": [],
        },
    )
    assert empty_accts.status_code == 422

    # Missing explicit account_id returns 404
    missing_acct = client.post(
        "/api/v1/simulations",
        json={
            "name": "Missing Account",
            "dataset_id": ds_id,
            "start_date": "2025-01-02",
            "end_date": "2025-01-08",
            "evaluation_frequency": "DAILY",
            "account_ids": [str(uuid4())],
        },
    )
    assert missing_acct.status_code == 404

    # Invalid / blank / uncovered benchmark_symbol returns 422
    for bad_bm in ["   ", "NONEXISTENT", "TLT"]:  # TLT exists as Asset but not in ds_id
        bm_resp = client.post(
            "/api/v1/simulations",
            json={
                "name": "Bad Benchmark",
                "dataset_id": ds_id,
                "start_date": "2025-01-02",
                "end_date": "2025-01-08",
                "evaluation_frequency": "DAILY",
                "benchmark_symbol": bad_bm,
            },
        )
        assert bm_resp.status_code == 422

    # Inactive Client.status excluded from default all-active selection
    c1 = db_session.scalar(select(Client).where(Client.client_code == "CLIENT_001"))
    assert c1 is not None
    c1.status = ClientStatus.INACTIVE.value
    db_session.commit()

    subset_sim = client.post(
        "/api/v1/simulations",
        json={
            "name": "Active Clients Only",
            "dataset_id": ds_id,
            "start_date": "2025-01-02",
            "end_date": "2025-01-08",
            "evaluation_frequency": "DAILY",
            "benchmark_symbol": "SPY",
        },
    )
    assert subset_sim.status_code == 201
    assert subset_sim.json()["simulation"]["account_count"] == 2
    assert len(client.get("/api/v1/simulations").json()) == 1
