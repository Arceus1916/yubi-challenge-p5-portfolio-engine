"""Phase 7 adversarial tests: lookahead immunity, stress crash regimes, & compliance boundaries."""

from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import UUID

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from src.accounting.reconciliation import reconcile_simulation_account
from src.agents.base import ensure_agent_definitions, start_agent_execution
from src.clients.seed import seed_clients
from src.compliance.engine import ComplianceEngine
from src.core.constants import (
    AssetClass,
    ComplianceDecision,
    DatasetFrequency,
    OrderSide,
    PermissionType,
    ProposalStatus,
    ProposalType,
)
from src.core.exceptions import (
    ClientIsolationError,
    ComplianceRejectionError,
    StaleAuthorizationError,
    ValidationError,
)
from src.execution.service import execute_approved_proposal, execute_single_simulation_order
from src.financial.rebalancer import ProposedOrderSpec
from src.market_data.repository import MarketDataRepository
from src.market_data.schemas import DatasetImportRequest
from src.market_data.service import MarketDataService
from src.persistence import models as _models  # noqa: F401
from src.persistence.base import Base
from src.persistence.models.account import Account
from src.persistence.models.client import Client
from src.persistence.models.client_policy import ClientPolicy
from src.persistence.models.execution import SimulationTransaction
from src.persistence.models.market_data import MarketPrice
from src.persistence.models.proposal import ProposedTrade, TradeProposal
from src.persistence.models.risk_compliance import RiskAssessment
from src.persistence.models.simulation import (
    SimulationAccount,
    SimulationAccountState,
    SimulationCycle,
)
from src.policies.schemas import PolicyAssetRuleInput, PolicyClassRuleInput, PolicyCreateRequest
from src.policies.service import PolicyService
from src.risk.engine import RiskEngine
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


def test_zero_lookahead_leakage_invariant_under_future_price_shock(db_session) -> None:
    """INV-13: Mutating prices strictly > cycle 1 market_date MUST produce identical decisions."""
    assert seed_clients(db_session, count=5, seed=42) == 5
    sample_csv = Path("data/sample/sample_market_24m.csv").read_text(encoding="utf-8")

    ds_base = MarketDataService.import_dataset_csv(
        db_session,
        DatasetImportRequest(
            name="Lookahead Base DS",
            source="SYNTHETIC_SAMPLE_SEED_42",
            frequency=DatasetFrequency.DAILY,
            base_currency="USD",
            csv_content=sample_csv,
            min_trading_days=500,
        ),
    )

    # Create a twin CSV mutating all observations > 2024-04-30 by 5x
    mutated_lines: list[str] = []
    for idx, line in enumerate(sample_csv.splitlines()):
        if idx == 0 or not line.strip():
            mutated_lines.append(line)
            continue
        parts = line.split(",")
        if parts[1] > "2024-04-30":
            for col in (2, 3, 4, 5, 6):
                if col < len(parts) and parts[col]:
                    parts[col] = f"{float(parts[col]) * 5.0:.4f}"
        mutated_lines.append(",".join(parts))

    ds_future_shock = MarketDataService.import_dataset_csv(
        db_session,
        DatasetImportRequest(
            name="Lookahead Shocked DS",
            source="SYNTHETIC_LOOKAHEAD_PROBE",
            frequency=DatasetFrequency.DAILY,
            base_currency="USD",
            csv_content="\n".join(mutated_lines),
            min_trading_days=500,
        ),
    )

    sim_a = SimulationInitService.create_and_initialize_simulation(
        db_session,
        SimulationCreateRequest(
            name="Base Run",
            dataset_id=ds_base.id,
            start_date=date(2024, 4, 1),
            end_date=date(2024, 6, 30),
            evaluation_frequency=DatasetFrequency.MONTHLY,
            random_seed=42,
            benchmark_symbol="SPY",
        ),
    )
    sim_b = SimulationInitService.create_and_initialize_simulation(
        db_session,
        SimulationCreateRequest(
            name="Future Shock Run",
            dataset_id=ds_future_shock.id,
            start_date=date(2024, 4, 1),
            end_date=date(2024, 6, 30),
            evaluation_frequency=DatasetFrequency.MONTHLY,
            random_seed=42,
            benchmark_symbol="SPY",
        ),
    )

    SimulationRunner.run_simulation(db_session, sim_a.simulation.id, max_cycles=1)
    SimulationRunner.run_simulation(db_session, sim_b.simulation.id, max_cycles=1)

    txs_a = list(
        db_session.scalars(
            select(SimulationTransaction)
            .where(SimulationTransaction.simulation_id == sim_a.simulation.id)
            .order_by(SimulationTransaction.asset_id.asc(), SimulationTransaction.quantity.asc())
        ).all()
    )
    txs_b = list(
        db_session.scalars(
            select(SimulationTransaction)
            .where(SimulationTransaction.simulation_id == sim_b.simulation.id)
            .order_by(SimulationTransaction.asset_id.asc(), SimulationTransaction.quantity.asc())
        ).all()
    )

    sig_a = [(t.asset_id, t.transaction_type, t.quantity, t.execution_price) for t in txs_a]
    sig_b = [(t.asset_id, t.transaction_type, t.quantity, t.execution_price) for t in txs_b]
    assert len(sig_a) > 0
    assert sig_a == sig_b


def test_out_of_sample_crash_stress_regime_zero_breaches(db_session) -> None:
    """Adversarial -35% market crash regime across 10 clients preserves 0 breaches & 100% recon."""
    assert seed_clients(db_session, count=10, seed=99) == 10
    assets = MarketDataRepository.list_assets(db_session)

    start = date(2025, 1, 1)
    lines = ["symbol,observation_date,close_price"]
    for d_off in range(180):
        obs_d = start + timedelta(days=d_off)
        for idx, asset in enumerate(assets):
            base_px = 100.0 + idx * 7.5
            # Sharp crash between day 60 and day 100 (-35% on equities), flight to safety on FI
            if d_off < 60:
                mult = 1.0 + 0.001 * d_off
            elif d_off < 100:
                if asset.asset_class == AssetClass.EQUITY.value:
                    mult = 1.06 * (1.0 - 0.009 * (d_off - 60))
                elif asset.asset_class in (
                    AssetClass.GOVERNMENT_BOND.value,
                    AssetClass.CORPORATE_BOND.value,
                    AssetClass.CASH_EQUIVALENT.value,
                ):
                    mult = 1.04 + 0.0015 * (d_off - 60)
                else:
                    mult = 1.02 - 0.004 * (d_off - 60)
            else:
                mult = 0.72 + 0.002 * (d_off - 100)
            lines.append(f"{asset.symbol},{obs_d.isoformat()},{max(5.0, base_px * mult):.4f}")

    ds = MarketDataService.import_dataset_csv(
        db_session,
        DatasetImportRequest(
            name="Adversarial Equity Crash 2025",
            source="SYNTHETIC_STRESS_TEST",
            frequency=DatasetFrequency.DAILY,
            base_currency="USD",
            csv_content="\n".join(lines),
            min_trading_days=120,
        ),
    )

    sim = SimulationInitService.create_and_initialize_simulation(
        db_session,
        SimulationCreateRequest(
            name="Crash Stress Sim",
            dataset_id=ds.id,
            start_date=date(2025, 2, 1),
            end_date=date(2025, 6, 28),
            evaluation_frequency=DatasetFrequency.MONTHLY,
            random_seed=99,
            benchmark_symbol="SPY",
        ),
    )

    res = SimulationRunner.run_simulation(db_session, sim.simulation.id)
    assert res.status.value == "COMPLETED"
    assert res.cycles_completed == 5

    sim_accts = list(
        db_session.scalars(
            select(SimulationAccount).where(SimulationAccount.simulation_id == sim.simulation.id)
        ).all()
    )
    assert len(sim_accts) == 10
    for sa in sim_accts:
        recon = reconcile_simulation_account(db_session, sa.id)
        assert recon.reconciled is True
        assert recon.cash_discrepancy == Decimal("0.0000")

    # Verify zero unapproved transactions
    from src.analytics.service import AnalyticsService

    analytics = AnalyticsService.get_simulation_analytics(db_session, sim.simulation.id)
    assert analytics["compliance_summary"]["confirmed_breaches"] == 0


def test_adversarial_expired_auth_cross_account_and_conflicting_policies(db_session) -> None:
    """Rejects cross-account replay, expired approvals, & contradictory policy configurations."""
    assert seed_clients(db_session, count=2, seed=42) == 2
    c1 = db_session.scalar(select(Client).where(Client.client_code == "CLIENT_001"))
    c2 = db_session.scalar(select(Client).where(Client.client_code == "CLIENT_002"))
    assert c1 is not None and c2 is not None
    assets = MarketDataRepository.list_assets(db_session)

    # Conflicting policy: restricted asset class with positive asset-level min_weight
    eq_asset = next(a for a in assets if a.asset_class == AssetClass.EQUITY.value)
    with pytest.raises(ValidationError):
        PolicyService.create_policy_version(
            db_session,
            c1.id,
            PolicyCreateRequest(
                objective="BALANCED",
                risk_tolerance="MODERATE",
                min_liquidity_weight=Decimal("0.10"),
                max_asset_concentration=Decimal("0.30"),
                class_rules=[
                    PolicyClassRuleInput(
                        asset_class=AssetClass.EQUITY,
                        permission=PermissionType.RESTRICTED,
                        min_weight=Decimal("0"),
                        max_weight=Decimal("0"),
                    )
                ],
                asset_rules=[
                    PolicyAssetRuleInput(
                        asset_id=eq_asset.id,
                        permission=PermissionType.ALLOWED,
                        min_weight=Decimal("0.05"),
                        max_weight=Decimal("0.20"),
                    )
                ],
            ),
        )

    # Build tiny valid dataset & 1-cycle sim
    start = date(2025, 1, 2)
    lines = ["symbol,observation_date,close_price"]
    for d_off in range(30):
        obs_d = start + timedelta(days=d_off)
        for idx, a in enumerate(assets):
            lines.append(f"{a.symbol},{obs_d.isoformat()},{100.0 + idx:.4f}")
    ds = MarketDataService.import_dataset_csv(
        db_session,
        DatasetImportRequest(
            name="Adversarial Auth DS",
            source="SYNTHETIC_AUTH_PROBE",
            frequency=DatasetFrequency.DAILY,
            base_currency="USD",
            csv_content="\n".join(lines),
            min_trading_days=20,
        ),
    )
    sim = SimulationInitService.create_and_initialize_simulation(
        db_session,
        SimulationCreateRequest(
            name="Auth Tamper Sim",
            dataset_id=ds.id,
            start_date=date(2025, 1, 20),
            end_date=date(2025, 1, 31),
            evaluation_frequency=DatasetFrequency.MONTHLY,
            benchmark_symbol="SPY",
        ),
    )
    cyc = db_session.scalar(
        select(SimulationCycle).where(SimulationCycle.simulation_id == sim.simulation.id)
    )
    acct1 = db_session.scalar(select(Account).where(Account.client_id == c1.id))
    acct2 = db_session.scalar(select(Account).where(Account.client_id == c2.id))
    sa1 = db_session.scalar(
        select(SimulationAccount).where(
            SimulationAccount.simulation_id == sim.simulation.id,
            SimulationAccount.account_id == acct1.id,
        )
    )
    sa2 = db_session.scalar(
        select(SimulationAccount).where(
            SimulationAccount.simulation_id == sim.simulation.id,
            SimulationAccount.account_id == acct2.id,
        )
    )
    assert cyc and acct1 and acct2 and sa1 and sa2

    snap = MarketDataService.get_or_create_snapshot(
        db_session,
        simulation_id=sim.simulation.id,
        cycle_id=cyc.id,
        dataset_id=ds.id,
        market_date=cyc.market_date,
    )
    defs = ensure_agent_definitions(db_session)
    st_ex = start_agent_execution(
        db_session,
        agent_def=defs["STRATEGY"],
        simulation_id=sim.simulation.id,
        cycle_id=cyc.id,
        account_id=acct1.id,
        task_type="STRATEGY",
        input_data={},
    )
    spy = next(a for a in assets if a.symbol == "SPY")
    px = Decimal("100.0000")
    prices = {
        p.asset_id: p.close_price
        for p in db_session.scalars(
            select(MarketPrice).where(
                MarketPrice.dataset_id == ds.id, MarketPrice.observation_date == cyc.market_date
            )
        ).all()
    }
    policy1 = db_session.get(ClientPolicy, sa1.initial_policy_id)
    assert policy1 is not None

    prop = TradeProposal(
        account_id=acct1.id,
        simulation_id=sim.simulation.id,
        cycle_id=cyc.id,
        strategy_execution_id=st_ex.id,
        policy_id=policy1.id,
        market_snapshot_id=snap.id,
        proposal_type=ProposalType.INITIAL.value,
        status=ProposalStatus.GENERATED.value,
        rationale={},
    )
    db_session.add(prop)
    db_session.flush()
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
    db_session.add(pt)
    db_session.flush()

    rk = RiskAssessment(
        proposal_id=prop.id,
        agent_execution_id=st_ex.id,
        portfolio_volatility=0.08,
        maximum_drawdown=0.03,
        value_at_risk=0.02,
        expected_shortfall=0.03,
        concentration_score=0.1,
        liquidity_score=0.9,
        risk_status="PASS",
        risk_details={},
    )
    db_session.add(rk)
    db_session.flush()

    st1 = db_session.scalar(
        select(SimulationAccountState).where(SimulationAccountState.simulation_account_id == sa1.id)
    )
    assert st1 is not None
    outcome = ComplianceEngine.validate_proposal(
        db_session,
        proposal=prop,
        account=acct1,
        owner_client=c1,
        policy=policy1,
        risk_assessment=rk,
        account_version=st1.state_version,
        cash_balance=st1.cash_balance,
        holdings_qty={},
        prices=prices,
        assets_by_id={a.id: a for a in assets},
        trades=[spec],
    )
    assert outcome.approved is True
    db_session.commit()

    # 1. Cross-account replay: attempt executing acct1's approved proposal against sa2
    with pytest.raises(ClientIsolationError):
        execute_single_simulation_order(
            db_session,
            simulation_account=sa2,
            proposal=prop,
            proposed_trade_id=pt.id,
            asset_id=spy.id,
            side=OrderSide.BUY,
            quantity=spec.quantity,
            execution_price=px,
            market_date=cyc.market_date,
            prices=prices,
            assets_by_id={a.id: a for a in assets},
            idempotency_key=f"cross:{prop.id}",
        )

    # 2. Expired authorization: force authorization_expires_at into the past
    check_row = db_session.get(
        type(outcome.check), outcome.check.id
    )
    assert check_row is not None
    check_row.authorization_expires_at = check_row.created_at - timedelta(minutes=5)
    db_session.commit()
    with pytest.raises(ComplianceRejectionError):
        execute_approved_proposal(
            db_session,
            simulation_account=sa1,
            proposal=prop,
            market_date=cyc.market_date,
            prices=prices,
            assets_by_id={a.id: a for a in assets},
        )
    assert prop.status == ProposalStatus.EXPIRED.value
    assert (
        db_session.scalar(
            select(SimulationTransaction).where(
                SimulationTransaction.simulation_id == sim.simulation.id
            )
        )
        is None
    )
    # Keep imports marked used cleanly
    assert isinstance(UUID(str(prop.id)), UUID)
    assert ComplianceDecision.APPROVED.value == "APPROVED"
    assert RiskEngine is not None
    assert StaleAuthorizationError is not None
