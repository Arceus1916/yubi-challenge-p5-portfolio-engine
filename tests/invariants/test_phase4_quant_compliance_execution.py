"""Phase 4 unit & invariant tests: quant math, risk, compliance, and atomic execution."""

from datetime import date, timedelta
from decimal import Decimal
from uuid import uuid4

import numpy as np
import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from src.accounting.reconciliation import (
    reconcile_simulation_account,
    record_cycle_portfolio_snapshot,
)
from src.clients.seed import seed_clients
from src.compliance.engine import ComplianceEngine
from src.core.constants import (
    AgentExecutionStatus,
    AgentType,
    DatasetFrequency,
    OrderSide,
    ProposalStatus,
    ProposalType,
    RiskStatus,
)
from src.core.exceptions import (
    ClientIsolationError,
    ComplianceRejectionError,
    InvalidStateTransitionError,
    StaleAuthorizationError,
)
from src.execution.service import (
    execute_approved_proposal,
    execute_single_simulation_order,
)
from src.financial.metrics import compute_asset_statistics, compute_return_series_metrics
from src.financial.optimizer import optimize_portfolio_mvo
from src.financial.rebalancer import ProposedOrderSpec, generate_rebalance_trades
from src.financial.valuation import (
    compute_drawdown,
    compute_period_return,
    compute_portfolio_valuation,
)
from src.market_data.repository import MarketDataRepository
from src.market_data.schemas import DatasetImportRequest
from src.market_data.service import MarketDataService
from src.persistence import models as _models  # noqa: F401
from src.persistence.base import Base, utc_now
from src.persistence.models.account import Account
from src.persistence.models.agent import AgentDefinition, AgentExecution
from src.persistence.models.client import Client
from src.persistence.models.client_policy import ClientPolicy
from src.persistence.models.execution import SimulationOrder, SimulationTransaction
from src.persistence.models.proposal import ProposedTrade, TradeProposal
from src.persistence.models.risk_compliance import ComplianceCheck, RiskAssessment
from src.persistence.models.simulation import (
    SimulationAccount,
    SimulationAccountState,
    SimulationCashLedger,
    SimulationCycle,
)
from src.policies.validator import resolve_effective_asset_constraints
from src.risk.engine import RiskEngine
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


def test_hand_verified_financial_formulas_and_metrics() -> None:
    a1, a2 = uuid4(), uuid4()
    val = compute_portfolio_valuation(
        Decimal("25000.0000"),
        {a1: Decimal("100"), a2: Decimal("250")},
        {a1: Decimal("500.00"), a2: Decimal("100.00")},
    )
    assert val.holdings_value == Decimal("75000.0000")
    assert val.total_value == Decimal("100000.0000")
    assert val.cash_weight == Decimal("0.2500000000")
    assert val.weights[a1] == Decimal("0.5000000000")
    assert val.weights[a2] == Decimal("0.2500000000")

    assert compute_period_return(Decimal("100000"), Decimal("105000")) == pytest.approx(0.05)
    assert compute_drawdown(Decimal("120000"), Decimal("96000")) == pytest.approx(0.20)

    # Hand-checked series: [100, 110, 99, 108.9] -> rets [+0.10, -0.10, +0.10]
    metrics = compute_return_series_metrics([100.0, 110.0, 99.0, 108.9], periods_per_year=252)
    assert metrics.observation_count == 3
    assert metrics.total_return == pytest.approx(0.089)
    assert metrics.maximum_drawdown == pytest.approx(0.10)
    assert metrics.volatility_annual is not None and metrics.volatility_annual > 0.0
    assert metrics.value_at_risk_95 is not None and metrics.value_at_risk_95 > 0.0


def test_optimizer_respects_policy_constraints_and_history_fallback(db_session) -> None:
    seed_clients(db_session, count=2, seed=42)
    assets = MarketDataRepository.list_assets(db_session)
    assets_by_sym = {a.symbol: a for a in assets}
    policy = db_session.scalar(
        select(ClientPolicy)
        .join(Client, ClientPolicy.client_id == Client.id)
        .where(Client.client_code == "CLIENT_001", ClientPolicy.is_active.is_(True))
    )
    assert policy is not None
    constraints = resolve_effective_asset_constraints(policy, assets)

    # 1. Insufficient history (< 5 obs) triggers controlled equal-weight fallback
    short_prices = np.full((3, len(assets)), 100.0)
    short_stats = compute_asset_statistics([a.symbol for a in assets], short_prices)
    res_short = optimize_portfolio_mvo(
        asset_ids=[a.id for a in assets],
        constraints=constraints,
        policy=policy,
        stats=short_stats,
    )
    assert res_short.fallback_used is True
    assert res_short.solver_status == "FALLBACK_INSUFFICIENT_HISTORY"
    for aid, w in res_short.target_weights.items():
        if not constraints[aid].is_allowed:
            assert w == Decimal("0")
        assert w <= constraints[aid].max_weight
    assert sum(res_short.target_weights.values(), Decimal("0")) <= Decimal("1") - Decimal(
        str(policy.min_liquidity_weight)
    ) + Decimal("0.0001")
    # Class rules must hold in fallback too (CLIENT_001 EQUITY max_weight = 0.30)
    equity_sum = sum(
        (
            w
            for aid, w in res_short.target_weights.items()
            if constraints[aid].asset_class.value == "EQUITY"
        ),
        Decimal("0"),
    )
    assert equity_sum <= Decimal("0.3000000000")

    # 2. Sufficient 60-day history converges via SLSQP within all constraints
    rng = np.random.default_rng(7)
    rets = rng.normal(0.0004, 0.01, size=(60, len(assets)))
    price_mat = 100.0 * np.cumprod(1.0 + rets, axis=0)
    full_stats = compute_asset_statistics([a.symbol for a in assets], price_mat)
    res_opt = optimize_portfolio_mvo(
        asset_ids=[a.id for a in assets],
        constraints=constraints,
        policy=policy,
        stats=full_stats,
    )
    assert res_opt.fallback_used is False
    assert res_opt.solver_status == "OPTIMAL"
    assert res_opt.target_weights[assets_by_sym["GLD"].id] == Decimal("0")  # Restricted class
    assert sum(res_opt.target_weights.values(), Decimal("0")) <= Decimal("1") - Decimal(
        str(policy.min_liquidity_weight)
    ) + Decimal("0.0001")


def test_compliance_non_bypassable_idempotency_stale_auth_and_reconciliation(db_session) -> None:
    seed_clients(db_session, count=1, seed=42)
    assets = MarketDataRepository.list_assets(db_session)
    assets_by_id = {a.id: a for a in assets}
    assets_by_sym = {a.symbol: a for a in assets}

    # Import small valid 30-day dataset for all 15 assets
    start = date(2025, 1, 2)
    lines = ["symbol,observation_date,close_price"]
    for d_off in range(30):
        obs_d = start + timedelta(days=d_off)
        for idx, a in enumerate(assets):
            lines.append(f"{a.symbol},{obs_d.isoformat()},{100.0 + idx + d_off * 0.25:.4f}")
    ds = MarketDataService.import_dataset_csv(
        db_session,
        DatasetImportRequest(
            name="Phase4 Test Dataset",
            source="TEST",
            frequency=DatasetFrequency.DAILY,
            base_currency="USD",
            csv_content="\n".join(lines),
            min_trading_days=20,
        ),
    )

    sim_detail = SimulationInitService.create_and_initialize_simulation(
        db_session,
        SimulationCreateRequest(
            name="Phase4 Safety Test",
            dataset_id=ds.id,
            start_date=date(2025, 1, 15),
            end_date=date(2025, 1, 31),
            evaluation_frequency=DatasetFrequency.DAILY,
            benchmark_symbol="SPY",
        ),
    )
    sim_id = sim_detail.simulation.id
    sim_acct = db_session.scalar(
        select(SimulationAccount).where(SimulationAccount.simulation_id == sim_id)
    )
    cycle = db_session.scalar(
        select(SimulationCycle)
        .where(SimulationCycle.simulation_id == sim_id, SimulationCycle.cycle_number == 1)
    )
    assert sim_acct is not None and cycle is not None

    snap = MarketDataService.get_or_create_snapshot(
        db_session,
        simulation_id=sim_id,
        cycle_id=cycle.id,
        dataset_id=ds.id,
        market_date=cycle.market_date,
    )
    price_rows = MarketDataRepository.get_prices_on_date(db_session, ds.id, cycle.market_date)
    prices = {asset.id: price.close_price for price, asset in price_rows}

    agent_def = AgentDefinition(
        agent_code="STRATEGY_TEST",
        name="Strategy Test Agent",
        responsibility="Test",
        agent_type=AgentType.DETERMINISTIC.value,
        version="1.0",
        is_enabled=True,
    )
    db_session.add(agent_def)
    db_session.flush()
    agent_exec = AgentExecution(
        agent_id=agent_def.id,
        simulation_id=sim_id,
        cycle_id=cycle.id,
        account_id=sim_acct.account_id,
        task_type="STRATEGY",
        status=AgentExecutionStatus.SUCCESS.value,
        input_data={},
        output_data={},
    )
    db_session.add(agent_exec)
    db_session.flush()

    acct = db_session.get(Account, sim_acct.account_id)
    owner = db_session.get(Client, acct.client_id)
    policy = db_session.get(ClientPolicy, sim_acct.initial_policy_id)
    state = db_session.scalar(
        select(SimulationAccountState).where(
            SimulationAccountState.simulation_account_id == sim_acct.id
        )
    )
    assert acct is not None and owner is not None and policy is not None and state is not None

    # Build AssetStatistics from historical prices <= cycle.market_date
    hist_rows = MarketDataRepository.get_historical_prices_up_to(
        db_session, ds.id, cycle.market_date
    )
    by_date: dict[date, dict[str, float]] = {}
    for p, sym in hist_rows:
        by_date.setdefault(p.observation_date, {})[sym] = float(p.close_price)
    ordered_syms = [a.symbol for a in assets]
    mat = np.array(
        [[by_date[d][s] for s in ordered_syms] for d in sorted(by_date)], dtype=float
    )
    stats = compute_asset_statistics(ordered_syms, mat)

    # --- INV-03/04: Proposal buying restricted asset (GLD) MUST be rejected and NOT executable ---
    gld = assets_by_sym["GLD"]
    bad_prop = TradeProposal(
        account_id=acct.id,
        simulation_id=sim_id,
        cycle_id=cycle.id,
        strategy_execution_id=agent_exec.id,
        policy_id=policy.id,
        market_snapshot_id=snap.id,
        proposal_type=ProposalType.INITIAL.value,
        status=ProposalStatus.GENERATED.value,
        rationale={"note": "Adversarial buy GLD"},
    )
    db_session.add(bad_prop)
    db_session.flush()
    bad_trade_spec = ProposedOrderSpec(
        asset_id=gld.id,
        side=OrderSide.BUY,
        quantity=Decimal("10"),
        reference_price=prices[gld.id],
        estimated_value=Decimal("10") * prices[gld.id],
        estimated_fees=Decimal("1"),
    )
    db_session.add(
        ProposedTrade(
            proposal_id=bad_prop.id,
            asset_id=gld.id,
            side=OrderSide.BUY.value,
            quantity=bad_trade_spec.quantity,
            reference_price=bad_trade_spec.reference_price,
            estimated_value=bad_trade_spec.estimated_value,
            estimated_fees=bad_trade_spec.estimated_fees,
        )
    )
    risk_bad, _ = RiskEngine.evaluate_proposal(
        proposal_id=bad_prop.id,
        agent_execution_id=agent_exec.id,
        policy=policy,
        cash_balance=state.cash_balance,
        holdings_qty={},
        prices=prices,
        trades=[bad_trade_spec],
        asset_symbols_ordered=[(a.id, a.symbol) for a in assets],
        stats=stats,
    )
    db_session.add(risk_bad)
    db_session.flush()

    bad_outcome = ComplianceEngine.validate_proposal(
        db_session,
        proposal=bad_prop,
        account=acct,
        owner_client=owner,
        policy=policy,
        risk_assessment=risk_bad,
        account_version=state.state_version,
        cash_balance=state.cash_balance,
        holdings_qty={},
        prices=prices,
        assets_by_id=assets_by_id,
        trades=[bad_trade_spec],
    )
    assert bad_outcome.approved is False
    assert bad_prop.status == ProposalStatus.COMPLIANCE_REJECTED.value

    with pytest.raises(ComplianceRejectionError):
        execute_approved_proposal(
            db_session,
            simulation_account=sim_acct,
            proposal=bad_prop,
            market_date=cycle.market_date,
            prices=prices,
            assets_by_id=assets_by_id,
        )

    # --- INV-02/07/08/09: Valid compliant rebalance executes, reconciles, & prevents duplicates ---
    constraints = resolve_effective_asset_constraints(policy, assets)
    opt = optimize_portfolio_mvo(
        asset_ids=[a.id for a in assets],
        constraints=constraints,
        policy=policy,
        stats=stats,
    )
    trades = generate_rebalance_trades(
        cash_balance=state.cash_balance,
        holdings_qty={},
        prices=prices,
        target_weights=opt.target_weights,
        constraints=constraints,
        min_liquidity_weight=policy.min_liquidity_weight,
        max_turnover=policy.max_portfolio_turnover,
    )
    assert len(trades) > 0

    good_prop = TradeProposal(
        account_id=acct.id,
        simulation_id=sim_id,
        cycle_id=cycle.id,
        strategy_execution_id=agent_exec.id,
        policy_id=policy.id,
        market_snapshot_id=snap.id,
        proposal_type=ProposalType.INITIAL.value,
        status=ProposalStatus.GENERATED.value,
        rationale={"note": "Compliant MVO rebalance"},
        target_allocation={str(k): str(v) for k, v in opt.target_weights.items()},
    )
    db_session.add(good_prop)
    db_session.flush()
    for t in trades:
        db_session.add(
            ProposedTrade(
                proposal_id=good_prop.id,
                asset_id=t.asset_id,
                side=t.side.value,
                quantity=t.quantity,
                reference_price=t.reference_price,
                estimated_value=t.estimated_value,
                estimated_fees=t.estimated_fees,
            )
        )
    risk_good, _ = RiskEngine.evaluate_proposal(
        proposal_id=good_prop.id,
        agent_execution_id=agent_exec.id,
        policy=policy,
        cash_balance=state.cash_balance,
        holdings_qty={},
        prices=prices,
        trades=trades,
        asset_symbols_ordered=[(a.id, a.symbol) for a in assets],
        stats=stats,
    )
    db_session.add(risk_good)
    db_session.flush()
    assert risk_good.risk_status == RiskStatus.PASS.value

    good_outcome = ComplianceEngine.validate_proposal(
        db_session,
        proposal=good_prop,
        account=acct,
        owner_client=owner,
        policy=policy,
        risk_assessment=risk_good,
        account_version=state.state_version,
        cash_balance=state.cash_balance,
        holdings_qty={},
        prices=prices,
        assets_by_id=assets_by_id,
        trades=trades,
    )
    assert good_outcome.approved is True
    assert good_prop.status == ProposalStatus.APPROVED.value

    batch = execute_approved_proposal(
        db_session,
        simulation_account=sim_acct,
        proposal=good_prop,
        market_date=cycle.market_date,
        prices=prices,
        assets_by_id=assets_by_id,
    )
    assert good_prop.status == ProposalStatus.EXECUTED.value
    assert len(batch.executed_transactions) == len(trades)

    # Idempotency INV-07: re-executing first order with same key returns existing tx
    first_tx = batch.executed_transactions[0]
    first_order = db_session.get(SimulationOrder, first_tx.simulation_order_id)
    assert first_order is not None
    dup_tx = execute_single_simulation_order(
        db_session,
        simulation_account=sim_acct,
        proposal=good_prop,
        proposed_trade_id=first_order.proposed_trade_id,
        asset_id=first_order.asset_id,
        side=OrderSide(first_order.side),
        quantity=first_order.quantity,
        execution_price=prices[first_order.asset_id],
        market_date=cycle.market_date,
        prices=prices,
        assets_by_id=assets_by_id,
        idempotency_key=first_order.idempotency_key,
    )
    assert dup_tx.id == batch.executed_transactions[0].id
    assert db_session.query(SimulationTransaction).count() == len(trades)

    # Reconciliation INV-08 & Snapshot integrity
    recon = reconcile_simulation_account(db_session, sim_acct.id)
    assert recon.reconciled is True
    assert recon.cash_discrepancy == Decimal("0.0000")
    assert db_session.query(SimulationCashLedger).count() == 1 + len(trades)

    snap_row = record_cycle_portfolio_snapshot(
        db_session,
        sim_account=sim_acct,
        cycle_id=cycle.id,
        snapshot_date=cycle.market_date,
        prices=prices,
    )
    assert snap_row.total_value == snap_row.cash_balance + snap_row.holdings_value

    # Baseline Account INV-09 completely untouched
    db_session.refresh(acct)
    assert acct.account_version == 1
    assert acct.cash_balance == acct.initial_capital

    # --- INV-11: Stale authorization rejected when state_version changes after approval ---
    ief = assets_by_sym["IEF"]
    stale_prop = TradeProposal(
        account_id=acct.id,
        simulation_id=sim_id,
        cycle_id=cycle.id,
        strategy_execution_id=agent_exec.id,
        policy_id=policy.id,
        market_snapshot_id=snap.id,
        proposal_type=ProposalType.REBALANCE.value,
        status=ProposalStatus.GENERATED.value,
        rationale={"note": "Stale test"},
    )
    db_session.add(stale_prop)
    db_session.flush()
    stale_spec = ProposedOrderSpec(
        asset_id=ief.id,
        side=OrderSide.BUY,
        quantity=Decimal("10"),
        reference_price=prices[ief.id],
        estimated_value=Decimal("10") * prices[ief.id],
        estimated_fees=Decimal("1"),
    )
    db_session.add(
        ProposedTrade(
            proposal_id=stale_prop.id,
            asset_id=ief.id,
            side=OrderSide.BUY.value,
            quantity=stale_spec.quantity,
            reference_price=stale_spec.reference_price,
            estimated_value=stale_spec.estimated_value,
            estimated_fees=stale_spec.estimated_fees,
        )
    )
    risk_stale = RiskAssessment(
        proposal_id=stale_prop.id,
        risk_status=RiskStatus.PASS.value,
        risk_details={},
        created_at=utc_now(),
    )
    db_session.add(risk_stale)
    db_session.flush()
    db_session.refresh(state)
    stale_outcome = ComplianceEngine.validate_proposal(
        db_session,
        proposal=stale_prop,
        account=acct,
        owner_client=owner,
        policy=policy,
        risk_assessment=risk_stale,
        account_version=state.state_version,
        cash_balance=state.cash_balance,
        holdings_qty={t.asset_id: t.quantity for t in batch.executed_transactions},
        prices=prices,
        assets_by_id=assets_by_id,
        trades=[stale_spec],
    )
    assert stale_outcome.approved is True

    # External state mutation bumps state_version without revalidating
    state.state_version += 1
    db_session.commit()

    with pytest.raises(StaleAuthorizationError):
        execute_single_simulation_order(
            db_session,
            simulation_account=sim_acct,
            proposal=stale_prop,
            proposed_trade_id=None,
            asset_id=ief.id,
            side=OrderSide.BUY,
            quantity=Decimal("10"),
            execution_price=prices[ief.id],
            market_date=cycle.market_date,
            prices=prices,
            assets_by_id=assets_by_id,
            idempotency_key=f"stale-key-{uuid4()}",
        )

    # Verify REJECTED order and ComplianceCheck WERE persisted cleanly despite raising
    assert (
        db_session.query(SimulationOrder)
        .filter(SimulationOrder.status == "REJECTED")
        .count()
        == 1
    )
    assert (
        db_session.query(ComplianceCheck)
        .filter(ComplianceCheck.decision == "REJECTED")
        .count()
        >= 2
    )


def test_phase4_adversarial_regressions_substitution_cross_account_and_terminal_retry(
    db_session,
) -> None:
    # Reject NaN/non-positive price matrices in metrics
    with pytest.raises(ValueError):
        compute_asset_statistics(["SPY"], np.array([[100.0], [float("nan")]]))
    with pytest.raises(ValueError):
        compute_asset_statistics(["SPY"], np.array([[100.0], [0.0]]))

    seed_clients(db_session, count=2, seed=42)
    assets = MarketDataRepository.list_assets(db_session)
    assets_by_id = {a.id: a for a in assets}
    assets_by_sym = {a.symbol: a for a in assets}

    start = date(2025, 2, 1)
    lines = ["symbol,observation_date,close_price"]
    for d_off in range(25):
        obs_d = start + timedelta(days=d_off)
        for idx, a in enumerate(assets):
            lines.append(f"{a.symbol},{obs_d.isoformat()},{100.0 + idx + d_off * 0.2:.4f}")
    ds = MarketDataService.import_dataset_csv(
        db_session,
        DatasetImportRequest(
            name="Phase4 Adversarial DS",
            source="TEST",
            frequency=DatasetFrequency.DAILY,
            base_currency="USD",
            csv_content="\n".join(lines),
            min_trading_days=20,
        ),
    )

    sim_detail = SimulationInitService.create_and_initialize_simulation(
        db_session,
        SimulationCreateRequest(
            name="Phase4 Adversarial Sim",
            dataset_id=ds.id,
            start_date=date(2025, 2, 10),
            end_date=date(2025, 2, 20),
            evaluation_frequency=DatasetFrequency.DAILY,
            benchmark_symbol="SPY",
        ),
    )
    sim_id = sim_detail.simulation.id
    sim_accts = list(
        db_session.scalars(
            select(SimulationAccount).where(SimulationAccount.simulation_id == sim_id)
        ).all()
    )
    sim_a, sim_b = sim_accts[0], sim_accts[1]
    cycle = db_session.scalar(
        select(SimulationCycle).where(
            SimulationCycle.simulation_id == sim_id, SimulationCycle.cycle_number == 1
        )
    )
    assert cycle is not None
    snap = MarketDataService.get_or_create_snapshot(
        db_session,
        simulation_id=sim_id,
        cycle_id=cycle.id,
        dataset_id=ds.id,
        market_date=cycle.market_date,
    )
    prices = {
        asset.id: price.close_price
        for price, asset in MarketDataRepository.get_prices_on_date(
            db_session, ds.id, cycle.market_date
        )
    }

    agent_def = AgentDefinition(
        agent_code="ADV_TEST",
        name="Adversarial Test Agent",
        responsibility="Test",
        agent_type=AgentType.DETERMINISTIC.value,
        version="1.0",
        is_enabled=True,
    )
    db_session.add(agent_def)
    db_session.flush()
    agent_exec = AgentExecution(
        agent_id=agent_def.id,
        simulation_id=sim_id,
        cycle_id=cycle.id,
        account_id=sim_a.account_id,
        task_type="STRATEGY",
        status=AgentExecutionStatus.SUCCESS.value,
        input_data={},
        output_data={},
    )
    db_session.add(agent_exec)
    db_session.flush()

    acct_a = db_session.get(Account, sim_a.account_id)
    owner_a = db_session.get(Client, acct_a.client_id)
    policy_a = db_session.get(ClientPolicy, sim_a.initial_policy_id)
    state_a = db_session.scalar(
        select(SimulationAccountState).where(
            SimulationAccountState.simulation_account_id == sim_a.id
        )
    )
    assert acct_a and owner_a and policy_a and state_a

    # Helper to create an APPROVED proposal for buying 10 IEF
    ief = assets_by_sym["IEF"]
    spy = assets_by_sym["SPY"]
    prop = TradeProposal(
        account_id=acct_a.id,
        simulation_id=sim_id,
        cycle_id=cycle.id,
        strategy_execution_id=agent_exec.id,
        policy_id=policy_a.id,
        market_snapshot_id=snap.id,
        proposal_type=ProposalType.INITIAL.value,
        status=ProposalStatus.GENERATED.value,
        rationale={"note": "Approved IEF only"},
    )
    db_session.add(prop)
    db_session.flush()
    ief_spec = ProposedOrderSpec(
        asset_id=ief.id,
        side=OrderSide.BUY,
        quantity=Decimal("10"),
        reference_price=prices[ief.id],
        estimated_value=Decimal("10") * prices[ief.id],
        estimated_fees=Decimal("1"),
    )
    db_session.add(
        ProposedTrade(
            proposal_id=prop.id,
            asset_id=ief.id,
            side=OrderSide.BUY.value,
            quantity=ief_spec.quantity,
            reference_price=ief_spec.reference_price,
            estimated_value=ief_spec.estimated_value,
            estimated_fees=ief_spec.estimated_fees,
        )
    )
    risk = RiskAssessment(
        proposal_id=prop.id,
        risk_status=RiskStatus.PASS.value,
        risk_details={},
        created_at=utc_now(),
    )
    db_session.add(risk)
    db_session.flush()
    assert (
        ComplianceEngine.validate_proposal(
            db_session,
            proposal=prop,
            account=acct_a,
            owner_client=owner_a,
            policy=policy_a,
            risk_assessment=risk,
            account_version=state_a.state_version,
            cash_balance=state_a.cash_balance,
            holdings_qty={},
            prices=prices,
            assets_by_id=assets_by_id,
            trades=[ief_spec],
        ).approved
        is True
    )
    db_session.commit()

    # 1. Cross-account execution attempt MUST fail with ClientIsolationError
    with pytest.raises(ClientIsolationError):
        execute_single_simulation_order(
            db_session,
            simulation_account=sim_b,
            proposal=prop,
            proposed_trade_id=None,
            asset_id=ief.id,
            side=OrderSide.BUY,
            quantity=Decimal("10"),
            execution_price=prices[ief.id],
            market_date=cycle.market_date,
            prices=prices,
            assets_by_id=assets_by_id,
            idempotency_key=f"cross-{uuid4()}",
        )

    # 2. Substituting unapproved asset (SPY instead of IEF) fails & transitions prop to REJECTED
    idem_sub = f"sub-{uuid4()}"
    with pytest.raises(ComplianceRejectionError):
        execute_single_simulation_order(
            db_session,
            simulation_account=sim_a,
            proposal=prop,
            proposed_trade_id=None,
            asset_id=spy.id,
            side=OrderSide.BUY,
            quantity=Decimal("10"),
            execution_price=prices[spy.id],
            market_date=cycle.market_date,
            prices=prices,
            assets_by_id=assets_by_id,
            idempotency_key=idem_sub,
        )
    db_session.refresh(prop)
    assert prop.status == ProposalStatus.COMPLIANCE_REJECTED.value

    # 3. Retrying terminal REJECTED order's idempotency_key raises InvalidStateTransitionError
    with pytest.raises(InvalidStateTransitionError):
        execute_single_simulation_order(
            db_session,
            simulation_account=sim_a,
            proposal=prop,
            proposed_trade_id=None,
            asset_id=ief.id,
            side=OrderSide.BUY,
            quantity=Decimal("10"),
            execution_price=prices[ief.id],
            market_date=cycle.market_date,
            prices=prices,
            assets_by_id=assets_by_id,
            idempotency_key=idem_sub,
        )

    # 4. HOLD proposal cannot authorize trade execution even if marked APPROVED
    hold_prop = TradeProposal(
        account_id=acct_a.id,
        simulation_id=sim_id,
        cycle_id=cycle.id,
        strategy_execution_id=agent_exec.id,
        policy_id=policy_a.id,
        market_snapshot_id=snap.id,
        proposal_type=ProposalType.HOLD.value,
        status=ProposalStatus.APPROVED.value,
        rationale={"note": "HOLD"},
    )
    db_session.add(hold_prop)
    db_session.commit()
    with pytest.raises(ComplianceRejectionError):
        execute_single_simulation_order(
            db_session,
            simulation_account=sim_a,
            proposal=hold_prop,
            proposed_trade_id=None,
            asset_id=ief.id,
            side=OrderSide.BUY,
            quantity=Decimal("10"),
            execution_price=prices[ief.id],
            market_date=cycle.market_date,
            prices=prices,
            assets_by_id=assets_by_id,
            idempotency_key=f"hold-{uuid4()}",
        )
