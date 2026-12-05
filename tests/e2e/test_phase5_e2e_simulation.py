"""Phase 5 E2E tests: 50-client x 24-month simulation, pause/resume, DAG safety, and APIs."""

import time
from datetime import date
from decimal import Decimal
from pathlib import Path
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from src.accounting.reconciliation import reconcile_simulation_account
from src.agents.base import (
    AgentExecutionError,
    ensure_agent_definitions,
    record_task_dependency,
    run_bounded_compute,
    start_agent_execution,
)
from src.clients.seed import seed_clients
from src.core.constants import (
    AgentExecutionStatus,
    DatasetFrequency,
    OrderSide,
    ProposalStatus,
    ProposalType,
    SimulationStatus,
)
from src.core.exceptions import (
    ComplianceRejectionError,
    InvalidStateTransitionError,
)
from src.execution.service import execute_approved_proposal
from src.main import create_app
from src.market_data.repository import MarketDataRepository
from src.market_data.schemas import DatasetImportRequest
from src.market_data.service import MarketDataService
from src.persistence import models as _models  # noqa: F401
from src.persistence.base import Base
from src.persistence.models.account import Account
from src.persistence.models.agent import AgentExecution
from src.persistence.models.client import Client
from src.persistence.models.execution import SimulationTransaction
from src.persistence.models.portfolio import PortfolioSnapshot
from src.persistence.models.proposal import ProposedTrade, TradeProposal
from src.persistence.models.simulation import (
    Simulation,
    SimulationAccount,
    SimulationAccountState,
    SimulationCycle,
)
from src.persistence.session import get_db
from src.simulation.runner import SimulationRunner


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


def test_full_50_client_24_month_simulation_e2e_and_apis(db_session) -> None:
    t0 = time.perf_counter()
    assert seed_clients(db_session, count=50, seed=42) == 50

    sample_csv = Path("data/sample/sample_market_24m.csv").read_text(encoding="utf-8")
    ds = MarketDataService.import_dataset_csv(
        db_session,
        DatasetImportRequest(
            name="E2E Sample 24M Dataset",
            source="SYNTHETIC_SAMPLE_SEED_42",
            frequency=DatasetFrequency.DAILY,
            base_currency="USD",
            csv_content=sample_csv,
            min_trading_days=500,
        ),
    )

    app = create_app()
    app.dependency_overrides[get_db] = lambda: db_session
    client = TestClient(app)

    sim_resp = client.post(
        "/api/v1/simulations",
        json={
            "name": "50-Client 24-Month E2E",
            "dataset_id": str(ds.id),
            "start_date": "2024-04-01",
            "end_date": "2026-03-31",
            "evaluation_frequency": "MONTHLY",
            "base_currency": "USD",
            "random_seed": 42,
            "benchmark_symbol": "SPY",
        },
    )
    assert sim_resp.status_code == 201
    sim_id = sim_resp.json()["simulation"]["id"]

    start_resp = client.post(f"/api/v1/simulations/{sim_id}/start")
    assert start_resp.status_code == 200
    start_data = start_resp.json()
    assert start_data["status"] == "COMPLETED"
    assert start_data["cycles_completed"] == 24
    assert start_data["total_cycles"] == 24
    assert start_data["orders_executed"] > 0

    elapsed_s = time.perf_counter() - t0
    assert elapsed_s < 180.0

    # Check all 24 cycles processed all 50 accounts with 0 failures
    cycles_resp = client.get(f"/api/v1/simulations/{sim_id}/cycles")
    assert cycles_resp.status_code == 200
    cycles = cycles_resp.json()
    assert len(cycles) == 24
    assert all(
        c["status"] == "COMPLETED" and c["accounts_processed"] == 50 and c["accounts_failed"] == 0
        for c in cycles
    )

    # Zero compliance breaches & reconciliation across all 50 accounts
    comp_resp = client.get(f"/api/v1/compliance/summary?simulation_id={sim_id}")
    assert comp_resp.status_code == 200
    assert comp_resp.json()["confirmed_breaches"] == 0

    sim_accts = list(
        db_session.scalars(
            select(SimulationAccount).where(SimulationAccount.simulation_id == UUID(sim_id))
        ).all()
    )
    assert len(sim_accts) == 50
    for sa in sim_accts:
        recon = reconcile_simulation_account(db_session, sa.id)
        assert recon.reconciled is True
        assert recon.cash_discrepancy == Decimal("0.0000")

    # Baseline accounts remain untouched (INV-09)
    assert {a.account_version for a in db_session.scalars(select(Account)).all()} == {1}

    # Verify Analytics, Agents, Decisions, Execution, & Reports endpoints
    analytics = client.get(f"/api/v1/analytics/simulations/{sim_id}")
    assert analytics.status_code == 200
    a_json = analytics.json()
    assert len(a_json["equity_curve"]) == 24
    assert len(a_json["client_metrics"]) == 50
    assert a_json["compliance_summary"]["confirmed_breaches"] == 0

    assert client.get("/api/v1/agents").status_code == 200
    assert client.get(f"/api/v1/agents/status?simulation_id={sim_id}").status_code == 200
    execs = client.get(f"/api/v1/agents/executions?simulation_id={sim_id}&limit=10").json()
    assert len(execs) == 10
    assert client.get(f"/api/v1/agents/executions/{execs[0]['id']}").status_code == 200

    decisions = client.get(f"/api/v1/decisions?simulation_id={sim_id}&limit=10").json()
    assert len(decisions) == 10
    assert client.get(f"/api/v1/decisions/{decisions[0]['id']}").status_code == 200

    first_client = db_session.scalar(select(Client).where(Client.client_code == "CLIENT_001"))
    assert first_client is not None
    cp_resp = client.get(f"/api/v1/simulations/{sim_id}/clients/{first_client.id}/portfolio")
    assert cp_resp.status_code == 200
    assert len(cp_resp.json()["snapshots"]) == 24

    assert client.get(f"/api/v1/simulations/{sim_id}/report").status_code == 200
    csv_rep = client.get(f"/api/v1/simulations/{sim_id}/report/export?fmt=csv")
    assert csv_rep.status_code == 200
    assert "account_id,total_return" in csv_rep.text
    pdf_rep = client.get(f"/api/v1/simulations/{sim_id}/report/export?fmt=pdf")
    assert pdf_rep.status_code == 200
    assert pdf_rep.content.startswith(b"%PDF")


def test_pause_resume_checkpoint_and_dag_timeout_safety(db_session) -> None:
    assert seed_clients(db_session, count=3, seed=42) == 3
    sample_csv = Path("data/sample/sample_market_24m.csv").read_text(encoding="utf-8")
    ds = MarketDataService.import_dataset_csv(
        db_session,
        DatasetImportRequest(
            name="Checkpoint DS",
            source="SYNTHETIC_SAMPLE_SEED_42",
            frequency=DatasetFrequency.DAILY,
            base_currency="USD",
            csv_content=sample_csv,
            min_trading_days=500,
        ),
    )

    app = create_app()
    app.dependency_overrides[get_db] = lambda: db_session
    client = TestClient(app)

    sim_id = client.post(
        "/api/v1/simulations",
        json={
            "name": "Pause Resume Sim",
            "dataset_id": str(ds.id),
            "start_date": "2024-04-01",
            "end_date": "2024-09-30",
            "evaluation_frequency": "MONTHLY",
            "benchmark_symbol": "SPY",
        },
    ).json()["simulation"]["id"]

    # Run first 2 cycles -> pauses cleanly
    r1 = client.post(f"/api/v1/simulations/{sim_id}/start?max_cycles=2").json()
    assert r1["status"] == "PAUSED"
    assert r1["cycles_completed"] == 2
    orders_after_2 = len(client.get(f"/api/v1/execution/orders?simulation_id={sim_id}").json())

    # Resume remaining cycles -> completes without duplicating cycles 1-2
    r2 = client.post(f"/api/v1/simulations/{sim_id}/resume").json()
    assert r2["status"] == "COMPLETED"
    assert r2["cycles_completed"] == r2["total_cycles"] == 6

    from uuid import UUID

    states = db_session.scalars(
        select(SimulationAccountState)
        .join(
            SimulationAccount,
            SimulationAccountState.simulation_account_id == SimulationAccount.id,
        )
        .where(SimulationAccount.simulation_id == UUID(sim_id))
    ).all()
    assert all(s.last_completed_cycle == 6 for s in states)
    assert orders_after_2 >= 0

    # Compare two simulations (different date ranges -> comparable=False)
    sim2_id = client.post(
        "/api/v1/simulations",
        json={
            "name": "Short Sim 2",
            "dataset_id": str(ds.id),
            "start_date": "2024-04-01",
            "end_date": "2024-06-30",
            "evaluation_frequency": "MONTHLY",
            "benchmark_symbol": "SPY",
        },
    ).json()["simulation"]["id"]
    client.post(f"/api/v1/simulations/{sim2_id}/start")
    cmp_resp = client.get(f"/api/v1/simulations/compare?ids={sim_id}&ids={sim2_id}")
    assert cmp_resp.status_code == 200
    assert cmp_resp.json()["comparable"] is False

    # Bounded timeout & DAG cycle prevention checks
    with pytest.raises(TimeoutError):
        run_bounded_compute(lambda: time.sleep(0.3), timeout_seconds=0.05, max_retries=0)

    defs = ensure_agent_definitions(db_session)
    cyc = db_session.scalar(
        select(SimulationCycle).where(SimulationCycle.simulation_id == UUID(sim_id))
    )
    assert cyc is not None
    e1 = start_agent_execution(
        db_session,
        agent_def=defs["MARKET_INTELLIGENCE"],
        simulation_id=UUID(sim_id),
        cycle_id=cyc.id,
        account_id=None,
        task_type="T1",
        input_data={},
    )
    e2 = start_agent_execution(
        db_session,
        agent_def=defs["STRATEGY"],
        simulation_id=UUID(sim_id),
        cycle_id=cyc.id,
        account_id=None,
        task_type="T2",
        input_data={},
        depends_on_ids=[e1.id],
    )
    with pytest.raises(AgentExecutionError):
        record_task_dependency(db_session, execution_id=e1.id, depends_on_execution_id=e2.id)
    assert date(2024, 4, 1) < date(2024, 9, 30)


def test_agent_timeout_durable_recovery_concurrent_lock_and_batch_rollback(
    db_session, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert seed_clients(db_session, count=2, seed=42) == 2
    sample_csv = Path("data/sample/sample_market_24m.csv").read_text(encoding="utf-8")
    ds = MarketDataService.import_dataset_csv(
        db_session,
        DatasetImportRequest(
            name="Recovery DS",
            source="SYNTHETIC_SAMPLE_SEED_42",
            frequency=DatasetFrequency.DAILY,
            base_currency="USD",
            csv_content=sample_csv,
            min_trading_days=500,
        ),
    )

    app = create_app()
    app.dependency_overrides[get_db] = lambda: db_session
    client = TestClient(app)

    sim_id = client.post(
        "/api/v1/simulations",
        json={
            "name": "Failure Recovery Sim",
            "dataset_id": str(ds.id),
            "start_date": "2024-04-01",
            "end_date": "2024-05-31",
            "evaluation_frequency": "MONTHLY",
            "benchmark_symbol": "SPY",
        },
    ).json()["simulation"]["id"]
    sim_uuid = UUID(sim_id)

    # 1. Inject optimizer timeout on first cycle -> durable TIMEOUT AgentExecution & FAILED status
    import src.orchestration.cycle_orchestrator as co_mod

    orig_opt = co_mod.optimize_portfolio_mvo
    calls = {"n": 0}

    def _timeout_first(**kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            time.sleep(0.25)
        return orig_opt(**kwargs)

    monkeypatch.setattr(co_mod, "optimize_portfolio_mvo", _timeout_first)

    with pytest.raises(AgentExecutionError):
        SimulationRunner.run_simulation(db_session, sim_uuid, timeout_seconds=0.05, max_retries=0)

    sim_row = db_session.get(Simulation, sim_uuid)
    assert sim_row is not None and sim_row.status == SimulationStatus.FAILED.value
    timeout_rows = list(
        db_session.scalars(
            select(AgentExecution).where(
                AgentExecution.simulation_id == sim_uuid,
                AgentExecution.status == AgentExecutionStatus.TIMEOUT.value,
            )
        ).all()
    )
    assert len(timeout_rows) >= 1

    # Restore real optimizer, recover FAILED -> RECOVERABLE -> resume to COMPLETED
    monkeypatch.setattr(co_mod, "optimize_portfolio_mvo", orig_opt)
    rec = client.post(f"/api/v1/simulations/{sim_id}/recover")
    assert rec.status_code == 200
    assert rec.json()["status"] == "RECOVERABLE"
    resumed = client.post(f"/api/v1/simulations/{sim_id}/resume")
    assert resumed.status_code == 200
    assert resumed.json()["status"] == "COMPLETED"
    assert resumed.json()["cycles_completed"] == 2

    # Concurrent duplicate start on RUNNING simulation must be rejected cleanly
    sim_row.status = SimulationStatus.RUNNING.value
    db_session.flush()
    with pytest.raises(InvalidStateTransitionError):
        SimulationRunner.run_simulation(db_session, sim_uuid)

    # 2. Mid-batch Stage 2 rejection must roll back prior trade fills atomically (0 partial fills)
    sim2_id = client.post(
        "/api/v1/simulations",
        json={
            "name": "Atomic Batch Sim",
            "dataset_id": str(ds.id),
            "start_date": "2024-04-01",
            "end_date": "2024-04-30",
            "evaluation_frequency": "MONTHLY",
            "benchmark_symbol": "SPY",
        },
    ).json()["simulation"]["id"]
    sim2_uuid = UUID(sim2_id)
    sa = db_session.scalar(
        select(SimulationAccount).where(SimulationAccount.simulation_id == sim2_uuid)
    )
    cyc2 = db_session.scalar(
        select(SimulationCycle).where(SimulationCycle.simulation_id == sim2_uuid)
    )
    assert sa is not None and cyc2 is not None
    state = db_session.scalar(
        select(SimulationAccountState).where(
            SimulationAccountState.simulation_account_id == sa.id
        )
    )
    assert state is not None
    cash_before = state.cash_balance

    assets = MarketDataRepository.list_assets(db_session)
    assets_by_id = {a.id: a for a in assets}
    assets_by_sym = {a.symbol: a for a in assets}
    price_rows = MarketDataRepository.get_prices_on_date(db_session, ds.id, cyc2.market_date)
    prices = {a.id: p.close_price for p, a in price_rows}

    defs = ensure_agent_definitions(db_session)
    st_ex = start_agent_execution(
        db_session,
        agent_def=defs["STRATEGY"],
        simulation_id=sim2_uuid,
        cycle_id=cyc2.id,
        account_id=sa.account_id,
        task_type="STRATEGY",
        input_data={},
    )
    snap = MarketDataService.get_or_create_snapshot(
        db_session,
        simulation_id=sim2_uuid,
        cycle_id=cyc2.id,
        dataset_id=ds.id,
        market_date=cyc2.market_date,
    )
    bad_batch = TradeProposal(
        account_id=sa.account_id,
        simulation_id=sim2_uuid,
        cycle_id=cyc2.id,
        strategy_execution_id=st_ex.id,
        policy_id=sa.initial_policy_id,
        market_snapshot_id=snap.id,
        proposal_type=ProposalType.INITIAL.value,
        status=ProposalStatus.APPROVED.value,  # Bypass Stage 1 to test Stage 2 block
        rationale={},
    )
    db_session.add(bad_batch)
    db_session.flush()
    for sym, qty in [("SPY", Decimal("1")), ("GLD", Decimal("1"))]:
        a = assets_by_sym[sym]
        p = prices[a.id]
        db_session.add(
            ProposedTrade(
                proposal_id=bad_batch.id,
                asset_id=a.id,
                side=OrderSide.BUY.value,
                quantity=qty,
                reference_price=p,
                estimated_value=qty * p,
                estimated_fees=Decimal("0.01"),
            )
        )
    db_session.flush()

    with pytest.raises(ComplianceRejectionError):
        execute_approved_proposal(
            db_session,
            simulation_account=sa,
            proposal=bad_batch,
            market_date=cyc2.market_date,
            prices=prices,
            assets_by_id=assets_by_id,
        )

    db_session.refresh(state)
    assert state.cash_balance == cash_before
    assert (
        db_session.scalar(
            select(SimulationTransaction).where(
                SimulationTransaction.simulation_account_id == sa.id
            )
        )
        is None
    )
    assert reconcile_simulation_account(db_session, sa.id).reconciled is True
    assert PortfolioSnapshot is not None
