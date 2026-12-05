"""Phase 7 concurrency & reliability tests: parallel idempotency, RUNNING locks, & pool recovery."""

import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker
from src.accounting.reconciliation import reconcile_simulation_account
from src.agents.base import (
    ensure_agent_definitions,
    run_bounded_compute,
    start_agent_execution,
)
from src.clients.seed import seed_clients
from src.compliance.engine import ComplianceEngine
from src.core.constants import (
    DatasetFrequency,
    OrderSide,
    ProposalStatus,
    ProposalType,
    RiskStatus,
    SimulationStatus,
)
from src.core.exceptions import InvalidStateTransitionError, OptimisticLockError
from src.execution.service import execute_single_simulation_order
from src.financial.rebalancer import ProposedOrderSpec
from src.market_data.repository import MarketDataRepository
from src.market_data.schemas import DatasetImportRequest
from src.market_data.service import MarketDataService
from src.persistence import models as _models  # noqa: F401
from src.persistence.base import Base
from src.persistence.models.account import Account
from src.persistence.models.client import Client
from src.persistence.models.client_policy import ClientPolicy
from src.persistence.models.execution import SimulationOrder, SimulationTransaction
from src.persistence.models.market_data import MarketPrice
from src.persistence.models.proposal import ProposedTrade, TradeProposal
from src.persistence.models.risk_compliance import RiskAssessment
from src.persistence.models.simulation import (
    Simulation,
    SimulationAccount,
    SimulationAccountState,
    SimulationCycle,
)
from src.simulation.runner import SimulationRunner
from src.simulation.schemas import SimulationCreateRequest
from src.simulation.service import SimulationInitService


def test_compute_pool_recovers_after_five_consecutive_timeouts() -> None:
    """Pool rotation prevents >=4 hung tasks from deadlocking future agents."""
    for _ in range(5):
        with pytest.raises(TimeoutError):
            run_bounded_compute(lambda: time.sleep(0.25), timeout_seconds=0.04, max_retries=0)

    # Fresh compute must succeed immediately despite 5 background sleeps exceeding max_workers=4
    res = run_bounded_compute(lambda: 42, timeout_seconds=0.5, max_retries=0)
    assert res == 42


def test_concurrent_order_idempotency_and_optimistic_lock_safety(tmp_path: Path) -> None:
    """INV-07 & DB-08/11: Parallel threads reusing the same idempotency_key execute at most once."""
    db_file = tmp_path / "concurrency_test.db"
    engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False, "timeout": 15},
    )

    @event.listens_for(engine, "connect")
    def _fk_on(dbapi_conn, _rec):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.execute("PRAGMA journal_mode=WAL")
        cur.close()

    Base.metadata.create_all(engine)
    session_cls = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    with session_cls() as setup_db:
        assert seed_clients(setup_db, count=1, seed=42) == 1
        assets = MarketDataRepository.list_assets(setup_db)
        start = date(2025, 1, 2)
        lines = ["symbol,observation_date,close_price"]
        for d_off in range(25):
            obs_d = start + timedelta(days=d_off)
            for idx, a in enumerate(assets):
                lines.append(f"{a.symbol},{obs_d.isoformat()},{100.0 + idx:.4f}")
        ds = MarketDataService.import_dataset_csv(
            setup_db,
            DatasetImportRequest(
                name="Concurrency DS",
                source="CONCURRENCY_TEST",
                frequency=DatasetFrequency.DAILY,
                base_currency="USD",
                csv_content="\n".join(lines),
                min_trading_days=20,
            ),
        )
        sim = SimulationInitService.create_and_initialize_simulation(
            setup_db,
            SimulationCreateRequest(
                name="Concurrent Idempotency Sim",
                dataset_id=ds.id,
                start_date=date(2025, 1, 20),
                end_date=date(2025, 1, 26),
                evaluation_frequency=DatasetFrequency.MONTHLY,
                benchmark_symbol="SPY",
            ),
        )
        cyc = setup_db.scalar(
            select(SimulationCycle).where(SimulationCycle.simulation_id == sim.simulation.id)
        )
        acct = setup_db.scalar(select(Account))
        client = setup_db.get(Client, acct.client_id)
        sa = setup_db.scalar(
            select(SimulationAccount).where(SimulationAccount.simulation_id == sim.simulation.id)
        )
        state = setup_db.scalar(
            select(SimulationAccountState).where(
                SimulationAccountState.simulation_account_id == sa.id
            )
        )
        policy = setup_db.get(ClientPolicy, sa.initial_policy_id)
        snap = MarketDataService.get_or_create_snapshot(
            setup_db,
            simulation_id=sim.simulation.id,
            cycle_id=cyc.id,
            dataset_id=ds.id,
            market_date=cyc.market_date,
        )
        defs = ensure_agent_definitions(setup_db)
        st_ex = start_agent_execution(
            setup_db,
            agent_def=defs["STRATEGY"],
            simulation_id=sim.simulation.id,
            cycle_id=cyc.id,
            account_id=acct.id,
            task_type="STRATEGY",
            input_data={},
        )
        spy = next(a for a in assets if a.symbol == "SPY")
        px = Decimal("100.0000")
        prices = {
            p.asset_id: p.close_price
            for p in setup_db.scalars(
                select(MarketPrice).where(
                    MarketPrice.dataset_id == ds.id, MarketPrice.observation_date == cyc.market_date
                )
            ).all()
        }
        prop = TradeProposal(
            account_id=acct.id,
            simulation_id=sim.simulation.id,
            cycle_id=cyc.id,
            strategy_execution_id=st_ex.id,
            policy_id=policy.id,
            market_snapshot_id=snap.id,
            proposal_type=ProposalType.INITIAL.value,
            status=ProposalStatus.GENERATED.value,
            rationale={},
        )
        setup_db.add(prop)
        setup_db.flush()
        spec = ProposedOrderSpec(
            asset_id=spy.id,
            side=OrderSide.BUY,
            quantity=Decimal("10"),
            reference_price=px,
            estimated_value=Decimal("1000"),
            estimated_fees=Decimal("1"),
        )
        pt = ProposedTrade(
            proposal_id=prop.id,
            asset_id=spy.id,
            side=OrderSide.BUY.value,
            quantity=spec.quantity,
            reference_price=spec.reference_price,
            estimated_value=spec.estimated_value,
            estimated_fees=spec.estimated_fees,
        )
        setup_db.add(pt)
        setup_db.flush()
        rk = RiskAssessment(
            proposal_id=prop.id,
            agent_execution_id=st_ex.id,
            portfolio_volatility=0.08,
            maximum_drawdown=0.03,
            value_at_risk=0.02,
            expected_shortfall=0.03,
            concentration_score=0.1,
            liquidity_score=0.9,
            risk_status=RiskStatus.PASS.value,
            risk_details={},
        )
        setup_db.add(rk)
        setup_db.flush()
        outcome = ComplianceEngine.validate_proposal(
            setup_db,
            proposal=prop,
            account=acct,
            owner_client=client,
            policy=policy,
            risk_assessment=rk,
            account_version=state.state_version,
            cash_balance=state.cash_balance,
            holdings_qty={},
            prices=prices,
            assets_by_id={a.id: a for a in assets},
            trades=[spec],
        )
        assert outcome.approved is True
        setup_db.commit()

        sim_id = sim.simulation.id
        sa_id = sa.id
        prop_id = prop.id
        pt_id = pt.id
        mkt_date = cyc.market_date
        asset_id = spy.id

    def _worker_exec(worker_idx: int) -> str:
        with session_cls() as worker_db:
            sa_row = worker_db.get(SimulationAccount, sa_id)
            prop_row = worker_db.get(TradeProposal, prop_id)
            all_assets = {a.id: a for a in MarketDataRepository.list_assets(worker_db)}
            px_map = {
                p.asset_id: p.close_price
                for p in worker_db.scalars(
                    select(MarketPrice).where(
                        MarketPrice.dataset_id == ds.id,
                        MarketPrice.observation_date == mkt_date,
                    )
                ).all()
            }
            try:
                tx = execute_single_simulation_order(
                    worker_db,
                    simulation_account=sa_row,
                    proposal=prop_row,
                    proposed_trade_id=pt_id,
                    asset_id=asset_id,
                    side=OrderSide.BUY,
                    quantity=Decimal("10"),
                    execution_price=Decimal("100.0000"),
                    market_date=mkt_date,
                    prices=px_map,
                    assets_by_id=all_assets,
                    idempotency_key=f"concurrent-idem:{prop_id}",
                )
                return f"TX:{tx.id}"
            except OptimisticLockError:
                return f"LOCK_RETRY:{worker_idx}"
            except Exception as exc:
                return f"ERR:{type(exc).__name__}"

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(_worker_exec, range(6)))

    with session_cls() as verify_db:
        txs = list(
            verify_db.scalars(
                select(SimulationTransaction).where(SimulationTransaction.simulation_id == sim_id)
            ).all()
        )
        orders = list(
            verify_db.scalars(
                select(SimulationOrder).where(SimulationOrder.simulation_id == sim_id)
            ).all()
        )
        assert len(txs) == 1
        assert len(orders) == 1
        assert reconcile_simulation_account(verify_db, sa_id).reconciled is True
        assert any(r.startswith("TX:") for r in results)

        # Verify concurrent RUNNING lock rejection too
        sim_row = verify_db.get(Simulation, sim_id)
        assert sim_row is not None
        sim_row.status = SimulationStatus.RUNNING.value
        verify_db.commit()
        with pytest.raises(InvalidStateTransitionError):
            SimulationRunner.run_simulation(verify_db, sim_id)

    engine.dispose()
