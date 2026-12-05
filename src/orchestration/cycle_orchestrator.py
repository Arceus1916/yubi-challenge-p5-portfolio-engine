"""Multi-agent DAG orchestrator for a single simulation cycle (TRD Sec. 4.2.1 & 6.2)."""

import logging
import time
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from src.accounting.reconciliation import record_cycle_portfolio_snapshot
from src.agents.base import (
    ComplianceAgentOutput,
    ExecutionAgentOutput,
    OptimizerOutput,
    PerformanceAuditOutput,
    RiskAgentOutput,
    complete_agent_execution,
    ensure_agent_definitions,
    fail_agent_execution,
    record_failed_agent_execution,
    run_bounded_compute,
    start_agent_execution,
)
from src.agents.specialists import (
    analyze_client_profile,
    analyze_portfolio_state,
    compute_market_intelligence,
    formulate_strategy_decision,
)
from src.compliance.engine import ComplianceEngine
from src.core.constants import (
    ActorType,
    ProposalStatus,
    ProposalType,
    RiskStatus,
    SimulationAccountStatus,
)
from src.core.decimal_math import quantize_money, quantize_quantity, to_decimal
from src.core.exceptions import ComplianceRejectionError, StaleAuthorizationError
from src.execution.service import execute_approved_proposal
from src.financial.metrics import AssetStatistics
from src.financial.optimizer import optimize_portfolio_mvo, snapshot_policy_for_optimization
from src.financial.rebalancer import generate_rebalance_trades
from src.market_data.service import MarketDataService
from src.persistence.base import utc_now
from src.persistence.models.account import Account
from src.persistence.models.agent import AgentDefinition
from src.persistence.models.audit_performance import AuditEvent
from src.persistence.models.client import Client
from src.persistence.models.client_policy import ClientPolicy
from src.persistence.models.market_data import Asset
from src.persistence.models.portfolio import PortfolioSnapshot
from src.persistence.models.proposal import ProposedTrade, TradeProposal
from src.persistence.models.simulation import (
    Simulation,
    SimulationAccount,
    SimulationAccountState,
    SimulationCycle,
    SimulationHolding,
)
from src.persistence.session import transaction_scope
from src.risk.engine import RiskEngine

logger = logging.getLogger(__name__)


def _attach_failure_meta(
    exc: Exception,
    *,
    agent_id: UUID,
    task_type: str,
    input_data: dict,
    t0_perf: float,
) -> Exception:
    """Attach agent metadata so recovery persists FAILED/TIMEOUT rows after rollback."""
    exc._agent_failure_meta = {  # type: ignore[attr-defined]
        "agent_id": agent_id,
        "task_type": task_type,
        "input_data": input_data,
        "execution_time_ms": max(0, int((time.perf_counter() - t0_perf) * 1000)),
    }
    return exc


@dataclass(frozen=True)
class CycleSummary:
    """Summary of one completed simulation cycle."""

    cycle_id: UUID
    cycle_number: int
    market_date: date
    accounts_processed: int
    accounts_failed: int
    proposals_created: int
    compliance_rejections: int
    orders_executed: int


def _load_account_history(
    db: Session, sim_account: SimulationAccount, current_cycle_number: int
) -> tuple[Decimal | None, Decimal, dict[UUID, Decimal] | None]:
    """Load previous snapshot total, running peak value, and last target allocation."""
    snaps = list(
        db.scalars(
            select(PortfolioSnapshot)
            .where(
                PortfolioSnapshot.simulation_id == sim_account.simulation_id,
                PortfolioSnapshot.account_id == sim_account.account_id,
            )
            .order_by(PortfolioSnapshot.snapshot_date.asc())
        ).all()
    )
    prev_total = quantize_money(snaps[-1].total_value) if snaps else None
    peak = max(
        [quantize_money(sim_account.initial_cash)] + [quantize_money(s.total_value) for s in snaps]
    )

    last_prop = db.scalar(
        select(TradeProposal)
        .where(
            TradeProposal.simulation_id == sim_account.simulation_id,
            TradeProposal.account_id == sim_account.account_id,
            TradeProposal.target_allocation.is_not(None),
        )
        .order_by(TradeProposal.created_at.desc())
    )
    ref_weights: dict[UUID, Decimal] | None = None
    if last_prop and isinstance(last_prop.target_allocation, dict):
        ref_weights = {UUID(k): to_decimal(v) for k, v in last_prop.target_allocation.items()}
    return prev_total, peak, ref_weights


def run_simulation_cycle(
    db: Session,
    *,
    sim: Simulation,
    cycle: SimulationCycle,
    ordered_assets: list[Asset],
    historical_dates: list[date],
    historical_price_matrix: np.ndarray,
    timeout_seconds: float = 10.0,
    max_retries: int = 1,
    correlation_id: UUID | None = None,
) -> CycleSummary:
    """Execute one chronological simulation cycle across all participating accounts."""
    corr_id = correlation_id or uuid4()
    agent_defs: dict[str, AgentDefinition] = ensure_agent_definitions(db)
    assets_by_id = {a.id: a for a in ordered_assets}
    ordered_syms = [a.symbol for a in ordered_assets]
    asset_pairs = [(a.id, a.symbol) for a in ordered_assets]

    cfg = sim.configuration or {}
    lookback_days = int(cfg.get("lookback_days", 60))
    commission_bps = int(cfg.get("commission_bps", 5))
    slippage_bps = int(cfg.get("slippage_bps", 5))
    rebalance_threshold = float(cfg.get("rebalance_threshold", 0.03))

    # 1. Orchestrator start + immutable MarketSnapshot (strictly <= cycle.market_date)
    orch_t0 = time.perf_counter()
    orch_exec = start_agent_execution(
        db,
        agent_def=agent_defs["ORCHESTRATOR"],
        simulation_id=sim.id,
        cycle_id=cycle.id,
        account_id=None,
        task_type="CYCLE_ORCHESTRATION",
        input_data={
            "cycle_number": cycle.cycle_number,
            "market_date": cycle.market_date.isoformat(),
        },
    )
    snap = MarketDataService.get_or_create_snapshot(
        db,
        simulation_id=sim.id,
        cycle_id=cycle.id,
        dataset_id=sim.dataset_id,
        market_date=cycle.market_date,
    )

    # Strict temporal boundary INV-13: slice ONLY observations <= cycle.market_date
    eligible_indices = [i for i, d in enumerate(historical_dates) if d <= cycle.market_date]
    if not eligible_indices:
        raise ValueError(f"No historical price observations <= {cycle.market_date.isoformat()}")
    end_idx = eligible_indices[-1] + 1
    start_idx = max(0, end_idx - (lookback_days + 1))
    sliced_matrix = historical_price_matrix[start_idx:end_idx]
    current_price_row = historical_price_matrix[end_idx - 1]
    prices = {
        ordered_assets[i].id: to_decimal(round(float(current_price_row[i]), 8))
        for i in range(len(ordered_assets))
    }

    # 2. Shared Market Intelligence Agent (once per cycle)
    mi_t0 = time.perf_counter()
    mi_exec = start_agent_execution(
        db,
        agent_def=agent_defs["MARKET_INTELLIGENCE"],
        simulation_id=sim.id,
        cycle_id=cycle.id,
        account_id=None,
        task_type="MARKET_ANALYSIS",
        input_data={"snapshot_id": str(snap.id), "lookback_rows": int(sliced_matrix.shape[0])},
        depends_on_ids=[orch_exec.id],
    )
    try:
        stats, market_intel = run_bounded_compute(
            lambda: compute_market_intelligence(
                symbols=ordered_syms,
                price_matrix=sliced_matrix,
                market_date_iso=cycle.market_date.isoformat(),
            ),
            timeout_seconds=timeout_seconds,
            max_retries=max_retries,
        )
        complete_agent_execution(db, mi_exec, output_model=market_intel, t0_perf=mi_t0)
    except Exception as exc:
        fail_agent_execution(db, mi_exec, exc=exc, t0_perf=mi_t0)
        fail_agent_execution(db, orch_exec, exc=exc, t0_perf=orch_t0)
        _attach_failure_meta(
            exc,
            agent_id=agent_defs["MARKET_INTELLIGENCE"].id,
            task_type="MARKET_ANALYSIS",
            input_data={"snapshot_id": str(snap.id), "lookback_rows": int(sliced_matrix.shape[0])},
            t0_perf=mi_t0,
        )
        raise

    # 3. Process every participating SimulationAccount independently
    sim_accounts = list(
        db.scalars(
            select(SimulationAccount)
            .where(
                SimulationAccount.simulation_id == sim.id,
                SimulationAccount.status == SimulationAccountStatus.ACTIVE.value,
            )
            .order_by(SimulationAccount.created_at.asc())
        ).all()
    )

    accounts_processed = 0
    accounts_failed = 0
    proposals_created = 0
    compliance_rejections = 0
    orders_executed = 0

    # Commit shared cycle setup (ORCHESTRATOR, MarketSnapshot, MARKET_INTELLIGENCE)
    db.commit()

    for sim_acct in sim_accounts:
        state = db.scalar(
            select(SimulationAccountState).where(
                SimulationAccountState.simulation_account_id == sim_acct.id
            )
        )
        if state is None or state.last_completed_cycle >= cycle.cycle_number:
            continue

        acct = db.get(Account, sim_acct.account_id)
        if acct is None:
            accounts_failed += 1
            continue
        owner = db.get(Client, acct.client_id)
        policy = db.scalar(
            select(ClientPolicy)
            .where(ClientPolicy.id == sim_acct.initial_policy_id)
            .options(
                selectinload(ClientPolicy.asset_rules),
                selectinload(ClientPolicy.class_rules),
            )
        )
        if policy is None:
            accounts_failed += 1
            continue

        try:
            with transaction_scope(db):
                acct_summary = _process_single_account_cycle(
                    db,
                    sim=sim,
                    cycle=cycle,
                    snap_id=snap.id,
                    sim_acct=sim_acct,
                    state=state,
                    acct=acct,
                    owner=owner,
                    policy=policy,
                    ordered_assets=ordered_assets,
                    assets_by_id=assets_by_id,
                    asset_pairs=asset_pairs,
                    prices=prices,
                    stats=stats,
                    market_intel=market_intel,
                    mi_exec_id=mi_exec.id,
                    agent_defs=agent_defs,
                    commission_bps=commission_bps,
                    slippage_bps=slippage_bps,
                    rebalance_threshold=rebalance_threshold,
                    timeout_seconds=timeout_seconds,
                    max_retries=max_retries,
                    corr_id=corr_id,
                )
            accounts_processed += 1
            proposals_created += acct_summary[0]
            compliance_rejections += acct_summary[1]
            orders_executed += acct_summary[2]
        except Exception as exc:
            accounts_failed += 1
            logger.warning(
                "Account cycle processing failed safely",
                extra={
                    "extra_data": {
                        "simulation_id": str(sim.id),
                        "cycle_number": cycle.cycle_number,
                        "account_id": str(acct.id),
                        "error_type": type(exc).__name__,
                    }
                },
            )
            failure_meta = getattr(exc, "_agent_failure_meta", None)
            with transaction_scope(db):
                if failure_meta is not None:
                    record_failed_agent_execution(
                        db,
                        agent_id=failure_meta["agent_id"],
                        simulation_id=sim.id,
                        cycle_id=cycle.id,
                        account_id=acct.id,
                        task_type=failure_meta["task_type"],
                        input_data=failure_meta["input_data"],
                        exc=exc,
                        execution_time_ms=failure_meta["execution_time_ms"],
                    )
                db.add(
                    AuditEvent(
                        simulation_id=sim.id,
                        cycle_id=cycle.id,
                        account_id=acct.id,
                        actor_type=ActorType.SYSTEM.value,
                        event_type="ACCOUNT_CYCLE_FAILED",
                        entity_type="simulation_account",
                        entity_id=sim_acct.id,
                        event_data={"error_type": type(exc).__name__, "message": str(exc)},
                        correlation_id=corr_id,
                        occurred_at=utc_now(),
                    )
                )

    from pydantic import BaseModel

    class _OrchSummary(BaseModel):
        accounts_processed: int
        accounts_failed: int
        proposals_created: int
        compliance_rejections: int
        orders_executed: int

    complete_agent_execution(
        db,
        orch_exec,
        output_model=_OrchSummary(
            accounts_processed=accounts_processed,
            accounts_failed=accounts_failed,
            proposals_created=proposals_created,
            compliance_rejections=compliance_rejections,
            orders_executed=orders_executed,
        ),
        t0_perf=orch_t0,
    )
    db.commit()
    return CycleSummary(
        cycle_id=cycle.id,
        cycle_number=cycle.cycle_number,
        market_date=cycle.market_date,
        accounts_processed=accounts_processed,
        accounts_failed=accounts_failed,
        proposals_created=proposals_created,
        compliance_rejections=compliance_rejections,
        orders_executed=orders_executed,
    )


def _process_single_account_cycle(
    db: Session,
    *,
    sim: Simulation,
    cycle: SimulationCycle,
    snap_id: UUID,
    sim_acct: SimulationAccount,
    state: SimulationAccountState,
    acct: Account,
    owner: Client | None,
    policy: ClientPolicy,
    ordered_assets: list[Asset],
    assets_by_id: dict[UUID, Asset],
    asset_pairs: list[tuple[UUID, str]],
    prices: dict[UUID, Decimal],
    stats: AssetStatistics,
    market_intel,
    mi_exec_id: UUID,
    agent_defs: dict[str, AgentDefinition],
    commission_bps: int,
    slippage_bps: int,
    rebalance_threshold: float,
    timeout_seconds: float,
    max_retries: int,
    corr_id: UUID,
) -> tuple[int, int, int]:
    """Run the 8-step per-account agent DAG; returns (proposals, rejections, orders_executed)."""
    holdings_rows = db.scalars(
        select(SimulationHolding).where(SimulationHolding.simulation_account_id == sim_acct.id)
    ).all()
    holdings_qty = {
        h.asset_id: quantize_quantity(h.quantity)
        for h in holdings_rows
        if h.quantity > Decimal("0")
    }
    cash_bal = quantize_money(state.cash_balance)
    prev_total, peak_val, ref_weights = _load_account_history(db, sim_acct, cycle.cycle_number)

    # A. Client Profile Agent
    cp_t0 = time.perf_counter()
    cp_exec = start_agent_execution(
        db,
        agent_def=agent_defs["CLIENT_PROFILE"],
        simulation_id=sim.id,
        cycle_id=cycle.id,
        account_id=acct.id,
        task_type="CLIENT_PROFILE",
        input_data={"policy_id": str(policy.id), "policy_version": policy.version},
        depends_on_ids=[mi_exec_id],
    )
    try:
        constraints, cp_out = analyze_client_profile(
            account=acct, policy=policy, assets=ordered_assets
        )
        complete_agent_execution(db, cp_exec, output_model=cp_out, t0_perf=cp_t0)
    except Exception as exc:
        fail_agent_execution(db, cp_exec, exc=exc, t0_perf=cp_t0)
        _attach_failure_meta(
            exc,
            agent_id=cp_exec.agent_id,
            task_type=cp_exec.task_type,
            input_data=cp_exec.input_data,
            t0_perf=cp_t0,
        )
        raise

    # B. Portfolio Analyst Agent
    pa_t0 = time.perf_counter()
    pa_exec = start_agent_execution(
        db,
        agent_def=agent_defs["PORTFOLIO_ANALYST"],
        simulation_id=sim.id,
        cycle_id=cycle.id,
        account_id=acct.id,
        task_type="PORTFOLIO_ANALYSIS",
        input_data={"snapshot_id": str(snap_id), "cash_balance": str(cash_bal)},
        depends_on_ids=[cp_exec.id],
    )
    try:
        current_weights, curr_drawdown, _tot_val, pa_out = analyze_portfolio_state(
            cash_balance=cash_bal,
            holdings_qty=holdings_qty,
            prices=prices,
            peak_value=peak_val,
            reference_weights=ref_weights,
        )
        complete_agent_execution(db, pa_exec, output_model=pa_out, t0_perf=pa_t0)
    except Exception as exc:
        fail_agent_execution(db, pa_exec, exc=exc, t0_perf=pa_t0)
        _attach_failure_meta(
            exc,
            agent_id=pa_exec.agent_id,
            task_type=pa_exec.task_type,
            input_data=pa_exec.input_data,
            t0_perf=pa_t0,
        )
        raise

    # C. Strategy Agent
    st_t0 = time.perf_counter()
    st_exec = start_agent_execution(
        db,
        agent_def=agent_defs["STRATEGY"],
        simulation_id=sim.id,
        cycle_id=cycle.id,
        account_id=acct.id,
        task_type="STRATEGY_RECOMMENDATION",
        input_data={"snapshot_id": str(snap_id), "policy_id": str(policy.id)},
        depends_on_ids=[mi_exec_id, cp_exec.id, pa_exec.id],
    )
    try:
        strat_out = formulate_strategy_decision(
            policy=policy,
            market_intel=market_intel,
            portfolio_analysis=pa_out,
            holdings_qty=holdings_qty,
            constraints=constraints,
            rebalance_threshold=rebalance_threshold,
            cycle_number=cycle.cycle_number,
        )
        complete_agent_execution(db, st_exec, output_model=strat_out, t0_perf=st_t0)
    except Exception as exc:
        fail_agent_execution(db, st_exec, exc=exc, t0_perf=st_t0)
        _attach_failure_meta(
            exc,
            agent_id=st_exec.agent_id,
            task_type=st_exec.task_type,
            input_data=st_exec.input_data,
            t0_perf=st_t0,
        )
        raise

    proposals_created = 0
    compliance_rejections = 0
    orders_executed = 0
    last_dep_id = st_exec.id

    if strat_out.decision == ProposalType.HOLD.value:
        # Record HOLD proposal cleanly (no executable trades)
        hold_prop = TradeProposal(
            account_id=acct.id,
            simulation_id=sim.id,
            cycle_id=cycle.id,
            strategy_execution_id=st_exec.id,
            policy_id=policy.id,
            market_snapshot_id=snap_id,
            proposal_type=ProposalType.HOLD.value,
            status=ProposalStatus.GENERATED.value,
            rationale=strat_out.rationale,
            target_allocation=None,
            created_at=utc_now(),
        )
        db.add(hold_prop)
        proposals_created += 1
        db.flush()
    else:
        # D. Optimizer Agent
        opt_t0 = time.perf_counter()
        opt_exec = start_agent_execution(
            db,
            agent_def=agent_defs["OPTIMIZER"],
            simulation_id=sim.id,
            cycle_id=cycle.id,
            account_id=acct.id,
            task_type="PORTFOLIO_OPTIMIZATION",
            input_data={"decision": strat_out.decision, "policy_version": policy.version},
            depends_on_ids=[st_exec.id],
        )
        try:
            policy_snap = snapshot_policy_for_optimization(policy)
            opt_res = run_bounded_compute(
                lambda: optimize_portfolio_mvo(
                    asset_ids=[a.id for a in ordered_assets],
                    constraints=constraints,
                    policy=policy_snap,
                    stats=stats,
                    current_weights=current_weights,
                ),
                timeout_seconds=timeout_seconds,
                max_retries=max_retries,
            )
            trades = generate_rebalance_trades(
                cash_balance=cash_bal,
                holdings_qty=holdings_qty,
                prices=prices,
                target_weights=opt_res.target_weights,
                constraints=constraints,
                min_liquidity_weight=policy.min_liquidity_weight,
                max_turnover=policy.max_portfolio_turnover,
                rebalance_threshold=rebalance_threshold,
                commission_bps=commission_bps,
                slippage_bps=slippage_bps,
            )
            prop = TradeProposal(
                account_id=acct.id,
                simulation_id=sim.id,
                cycle_id=cycle.id,
                strategy_execution_id=st_exec.id,
                policy_id=policy.id,
                market_snapshot_id=snap_id,
                proposal_type=(
                    strat_out.decision if trades else ProposalType.HOLD.value
                ),
                status=ProposalStatus.GENERATED.value,
                rationale={**strat_out.rationale, "optimizer_status": opt_res.solver_status},
                target_allocation={str(k): str(v) for k, v in opt_res.target_weights.items()},
                created_at=utc_now(),
            )
            db.add(prop)
            db.flush()
            proposals_created += 1

            for t in trades:
                db.add(
                    ProposedTrade(
                        proposal_id=prop.id,
                        asset_id=t.asset_id,
                        side=t.side.value,
                        quantity=t.quantity,
                        reference_price=t.reference_price,
                        estimated_value=t.estimated_value,
                        estimated_fees=t.estimated_fees,
                        created_at=utc_now(),
                    )
                )
            db.flush()
            complete_agent_execution(
                db,
                opt_exec,
                output_model=OptimizerOutput(
                    solver_status=opt_res.solver_status,
                    fallback_used=opt_res.fallback_used,
                    expected_return=opt_res.expected_return,
                    expected_volatility=opt_res.expected_volatility,
                    proposed_trades_count=len(trades),
                    proposal_id=str(prop.id),
                ),
                t0_perf=opt_t0,
            )
            last_dep_id = opt_exec.id
        except Exception as exc:
            fail_agent_execution(db, opt_exec, exc=exc, t0_perf=opt_t0)
            _attach_failure_meta(
                exc,
                agent_id=opt_exec.agent_id,
                task_type=opt_exec.task_type,
                input_data=opt_exec.input_data,
                t0_perf=opt_t0,
            )
            raise

        if trades:
            # E. Risk Assessment Agent
            rk_t0 = time.perf_counter()
            rk_exec = start_agent_execution(
                db,
                agent_def=agent_defs["RISK_ASSESSMENT"],
                simulation_id=sim.id,
                cycle_id=cycle.id,
                account_id=acct.id,
                task_type="RISK_ASSESSMENT",
                input_data={"proposal_id": str(prop.id), "trades_count": len(trades)},
                depends_on_ids=[opt_exec.id],
            )
            try:
                risk_row, _proj = RiskEngine.evaluate_proposal(
                    proposal_id=prop.id,
                    agent_execution_id=rk_exec.id,
                    policy=policy,
                    cash_balance=cash_bal,
                    holdings_qty=holdings_qty,
                    prices=prices,
                    trades=trades,
                    asset_symbols_ordered=asset_pairs,
                    stats=stats,
                    current_drawdown=curr_drawdown,
                )
                db.add(risk_row)
                if risk_row.risk_status != RiskStatus.PASS.value:
                    prop.status = ProposalStatus.RISK_REJECTED.value
                db.flush()
                complete_agent_execution(
                    db,
                    rk_exec,
                    output_model=RiskAgentOutput(
                        proposal_id=str(prop.id),
                        risk_status=risk_row.risk_status,
                        portfolio_volatility=risk_row.portfolio_volatility,
                        value_at_risk=risk_row.value_at_risk,
                        expected_shortfall=risk_row.expected_shortfall,
                        concentration_score=risk_row.concentration_score,
                    ),
                    t0_perf=rk_t0,
                )
                last_dep_id = rk_exec.id
            except Exception as exc:
                fail_agent_execution(db, rk_exec, exc=exc, t0_perf=rk_t0)
                _attach_failure_meta(
                    exc,
                    agent_id=rk_exec.agent_id,
                    task_type=rk_exec.task_type,
                    input_data=rk_exec.input_data,
                    t0_perf=rk_t0,
                )
                raise

            # F. Compliance Engine Agent (validates GENERATED proposals; Risk fail skips exec)
            if prop.status == ProposalStatus.GENERATED.value:
                cm_t0 = time.perf_counter()
                cm_exec = start_agent_execution(
                    db,
                    agent_def=agent_defs["COMPLIANCE"],
                    simulation_id=sim.id,
                    cycle_id=cycle.id,
                    account_id=acct.id,
                    task_type="COMPLIANCE_VALIDATION",
                    input_data={"proposal_id": str(prop.id), "policy_id": str(policy.id)},
                    depends_on_ids=[rk_exec.id],
                )
                try:
                    outcome = ComplianceEngine.validate_proposal(
                        db,
                        proposal=prop,
                        account=acct,
                        owner_client=owner,
                        policy=policy,
                        risk_assessment=risk_row,
                        account_version=state.state_version,
                        cash_balance=cash_bal,
                        holdings_qty=holdings_qty,
                        prices=prices,
                        assets_by_id=assets_by_id,
                        trades=trades,
                        correlation_id=corr_id,
                    )
                    if not outcome.approved:
                        compliance_rejections += 1
                    complete_agent_execution(
                        db,
                        cm_exec,
                        output_model=ComplianceAgentOutput(
                            proposal_id=str(prop.id),
                            decision=outcome.check.decision,
                            rules_evaluated=outcome.check.rules_evaluated,
                            violations_count=len(outcome.violations),
                        ),
                        t0_perf=cm_t0,
                    )
                    last_dep_id = cm_exec.id
                except Exception as exc:
                    fail_agent_execution(db, cm_exec, exc=exc, t0_perf=cm_t0)
                    _attach_failure_meta(
                        exc,
                        agent_id=cm_exec.agent_id,
                        task_type=cm_exec.task_type,
                        input_data=cm_exec.input_data,
                        t0_perf=cm_t0,
                    )
                    raise

                # G. Execution Agent (only when Compliance APPROVED)
                if outcome.approved:
                    ex_t0 = time.perf_counter()
                    ex_exec = start_agent_execution(
                        db,
                        agent_def=agent_defs["EXECUTION"],
                        simulation_id=sim.id,
                        cycle_id=cycle.id,
                        account_id=acct.id,
                        task_type="ORDER_EXECUTION",
                        input_data={"proposal_id": str(prop.id)},
                        depends_on_ids=[cm_exec.id],
                    )
                    try:
                        batch = execute_approved_proposal(
                            db,
                            simulation_account=sim_acct,
                            proposal=prop,
                            market_date=cycle.market_date,
                            prices=prices,
                            assets_by_id=assets_by_id,
                            commission_bps=commission_bps,
                            slippage_bps=slippage_bps,
                            correlation_id=corr_id,
                        )
                        orders_executed += len(batch.executed_transactions)
                        complete_agent_execution(
                            db,
                            ex_exec,
                            output_model=ExecutionAgentOutput(
                                proposal_id=str(prop.id),
                                executed_count=len(batch.executed_transactions),
                                rejected_count=len(batch.rejected_orders),
                            ),
                            t0_perf=ex_t0,
                        )
                        last_dep_id = ex_exec.id
                    except (ComplianceRejectionError, StaleAuthorizationError) as exc:
                        compliance_rejections += 1
                        complete_agent_execution(
                            db,
                            ex_exec,
                            output_model=ExecutionAgentOutput(
                                proposal_id=str(prop.id),
                                executed_count=0,
                                rejected_count=1,
                            ),
                            t0_perf=ex_t0,
                        )
                        last_dep_id = ex_exec.id
                        logger.info(
                            "Pre-execution compliance rejected order safely",
                            extra={"extra_data": {"proposal_id": str(prop.id), "reason": str(exc)}},
                        )
                    except Exception as exc:
                        fail_agent_execution(db, ex_exec, exc=exc, t0_perf=ex_t0)
                        _attach_failure_meta(
                            exc,
                            agent_id=ex_exec.agent_id,
                            task_type=ex_exec.task_type,
                            input_data=ex_exec.input_data,
                            t0_perf=ex_t0,
                        )
                        raise

    # H. Performance & Audit Agent (Snapshot + Ledger Reconciliation + Checkpoint)
    pf_t0 = time.perf_counter()
    pf_exec = start_agent_execution(
        db,
        agent_def=agent_defs["PERFORMANCE_AUDIT"],
        simulation_id=sim.id,
        cycle_id=cycle.id,
        account_id=acct.id,
        task_type="PERFORMANCE_SNAPSHOT",
        input_data={"cycle_number": cycle.cycle_number, "snapshot_id": str(snap_id)},
        depends_on_ids=[last_dep_id],
    )
    try:
        from src.accounting.reconciliation import reconcile_simulation_account

        snap_row = record_cycle_portfolio_snapshot(
            db,
            sim_account=sim_acct,
            cycle_id=cycle.id,
            snapshot_date=cycle.market_date,
            prices=prices,
            previous_total_value=prev_total,
            running_peak_value=peak_val,
        )
        recon = reconcile_simulation_account(db, sim_acct.id)
        if not recon.reconciled:
            raise ValueError(
                f"Cash reconciliation mismatch for {sim_acct.id}: {recon.cash_discrepancy}"
            )
        state_row = db.scalar(
            select(SimulationAccountState).where(
                SimulationAccountState.simulation_account_id == sim_acct.id
            )
        )
        if state_row is not None:
            state_row.last_completed_cycle = cycle.cycle_number
            state_row.updated_at = utc_now()

        complete_agent_execution(
            db,
            pf_exec,
            output_model=PerformanceAuditOutput(
                snapshot_id=str(snap_row.id),
                total_value=str(snap_row.total_value),
                reconciled=recon.reconciled,
                cumulative_return=snap_row.cumulative_return,
                drawdown=snap_row.drawdown,
            ),
            t0_perf=pf_t0,
        )
    except Exception as exc:
        fail_agent_execution(db, pf_exec, exc=exc, t0_perf=pf_t0)
        _attach_failure_meta(
            exc,
            agent_id=pf_exec.agent_id,
            task_type=pf_exec.task_type,
            input_data=pf_exec.input_data,
            t0_perf=pf_t0,
        )
        raise

    return proposals_created, compliance_rejections, orders_executed
