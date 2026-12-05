"""Event-driven 24-month simulation runner with checkpointing, pause/resume, and recovery."""

import platform
import time
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import numpy as np
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from src.agents.base import AgentExecutionError, record_failed_agent_execution
from src.core.constants import (
    ActorType,
    CycleStatus,
    DatasetFrequency,
    SimulationStatus,
)
from src.core.exceptions import EntityNotFoundError, InvalidStateTransitionError
from src.financial.metrics import compute_return_series_metrics
from src.market_data.repository import MarketDataRepository
from src.orchestration.cycle_orchestrator import CycleSummary, run_simulation_cycle
from src.persistence.base import utc_now
from src.persistence.models.audit_performance import (
    AuditEvent,
    BenchmarkResult,
    PerformanceMetric,
)
from src.persistence.models.execution import SimulationTransaction
from src.persistence.models.portfolio import PortfolioSnapshot
from src.persistence.models.proposal import TradeProposal
from src.persistence.models.simulation import (
    Simulation,
    SimulationAccount,
    SimulationAccountState,
    SimulationCycle,
)
from src.persistence.session import transaction_scope
from src.simulation.service import SimulationInitService

_PERIODS_PER_YEAR: dict[str, int] = {
    DatasetFrequency.DAILY.value: 252,
    DatasetFrequency.WEEKLY.value: 52,
    DatasetFrequency.MONTHLY.value: 12,
}


@dataclass(frozen=True)
class SimulationRunResult:
    """Completed or paused simulation execution summary."""

    simulation_id: UUID
    status: SimulationStatus
    cycles_completed: int
    total_cycles: int
    orders_executed: int
    compliance_rejections: int
    elapsed_ms: int


def _build_historical_price_matrix(
    db: Session, sim: Simulation
) -> tuple[list, list[date], np.ndarray]:
    """Load dataset prices up to sim.end_date once; cycle slicing enforces <= market_date."""
    ordered_assets = MarketDataRepository.list_assets(db)
    lookback_days = int((sim.configuration or {}).get("lookback_days", 60))
    earliest_needed = sim.start_date - timedelta(days=lookback_days * 2 + 30)

    rows = MarketDataRepository.get_historical_prices_up_to(
        db, sim.dataset_id, sim.end_date, start_date=earliest_needed
    )
    by_date: dict[date, dict[UUID, float]] = {}
    for price_row, _sym in rows:
        by_date.setdefault(price_row.observation_date, {})[price_row.asset_id] = float(
            price_row.close_price
        )

    ordered_dates = sorted(
        d for d, pmap in by_date.items() if len(pmap) == len(ordered_assets)
    )
    matrix = np.array(
        [[by_date[d][a.id] for a in ordered_assets] for d in ordered_dates],
        dtype=float,
    )
    return ordered_assets, ordered_dates, matrix


def _finalize_performance_and_benchmark(
    db: Session,
    *,
    sim: Simulation,
    ordered_assets: list,
    ordered_dates: list[date],
    matrix: np.ndarray,
    elapsed_ms: int,
) -> None:
    """Compute aggregate & per-account PerformanceMetrics and BenchmarkResult from snapshots."""
    periods_per_year = _PERIODS_PER_YEAR.get(sim.evaluation_frequency, 12)
    sim_accounts = list(
        db.scalars(
            select(SimulationAccount).where(SimulationAccount.simulation_id == sim.id)
        ).all()
    )
    cycles = list(
        db.scalars(
            select(SimulationCycle)
            .where(SimulationCycle.simulation_id == sim.id)
            .order_by(SimulationCycle.cycle_number.asc())
        ).all()
    )
    if not cycles or not sim_accounts:
        return

    # Benchmark return series aligned to exact cycle dates
    bm_sym = str((sim.configuration or {}).get("benchmark_symbol", "SPY")).upper()
    bm_idx = next((i for i, a in enumerate(ordered_assets) if a.symbol == bm_sym), 0)
    date_to_row = {d: idx for idx, d in enumerate(ordered_dates)}
    bm_vals = [
        float(matrix[date_to_row[c.market_date], bm_idx])
        for c in cycles
        if c.market_date in date_to_row
    ]
    bm_metrics = compute_return_series_metrics(bm_vals, periods_per_year=periods_per_year)
    bm_total_ret = bm_metrics.total_return or 0.0

    # Capital-weighted aggregate portfolio series across all participating accounts
    snaps_all = list(
        db.scalars(
            select(PortfolioSnapshot)
            .where(PortfolioSnapshot.simulation_id == sim.id)
            .order_by(PortfolioSnapshot.snapshot_date.asc())
        ).all()
    )
    by_acct: dict[UUID, list[PortfolioSnapshot]] = {}
    by_cycle_sum: dict[UUID, Decimal] = {}
    for s in snaps_all:
        by_acct.setdefault(s.account_id, []).append(s)
        by_cycle_sum[s.cycle_id] = by_cycle_sum.get(s.cycle_id, Decimal("0")) + s.total_value

    now = utc_now()
    last_cycle = cycles[-1]

    # Per-account final PerformanceMetric
    for sa in sim_accounts:
        acct_snaps = by_acct.get(sa.account_id, [])
        if not acct_snaps:
            continue
        series = [float(sa.initial_cash)] + [float(s.total_value) for s in acct_snaps]
        m = compute_return_series_metrics(series, periods_per_year=periods_per_year)
        db.add(
            PerformanceMetric(
                simulation_id=sim.id,
                account_id=sa.account_id,
                cycle_id=last_cycle.id,
                metric_date=last_cycle.market_date,
                total_return=m.total_return,
                annualized_return=m.annualized_return,
                volatility=m.volatility_annual,
                sharpe_ratio=m.sharpe_ratio,
                maximum_drawdown=m.maximum_drawdown,
                value_at_risk=m.value_at_risk_95,
                expected_shortfall=m.expected_shortfall_95,
                turnover=None,
                benchmark_return=bm_total_ret,
                created_at=now,
            )
        )

    # Aggregate capital-weighted portfolio metric (account_id=None)
    init_total = sum((sa.initial_cash for sa in sim_accounts), Decimal("0"))
    agg_series = [float(init_total)] + [
        float(by_cycle_sum[c.id]) for c in cycles if c.id in by_cycle_sum
    ]
    agg_m = compute_return_series_metrics(agg_series, periods_per_year=periods_per_year)
    db.add(
        PerformanceMetric(
            simulation_id=sim.id,
            account_id=None,
            cycle_id=last_cycle.id,
            metric_date=last_cycle.market_date,
            total_return=agg_m.total_return,
            annualized_return=agg_m.annualized_return,
            volatility=agg_m.volatility_annual,
            sharpe_ratio=agg_m.sharpe_ratio,
            maximum_drawdown=agg_m.maximum_drawdown,
            value_at_risk=agg_m.value_at_risk_95,
            expected_shortfall=agg_m.expected_shortfall_95,
            turnover=None,
            benchmark_return=bm_total_ret,
            created_at=now,
        )
    )
    db.add(
        BenchmarkResult(
            simulation_id=sim.id,
            benchmark_name=bm_sym,
            baseline_configuration={
                "frequency": sim.evaluation_frequency,
                "start_date": sim.start_date.isoformat(),
                "end_date": sim.end_date.isoformat(),
                "account_count": len(sim_accounts),
                "cycles": len(cycles),
            },
            result_metrics={
                "aggregate_total_return": agg_m.total_return,
                "aggregate_annualized_return": agg_m.annualized_return,
                "aggregate_volatility": agg_m.volatility_annual,
                "aggregate_sharpe": agg_m.sharpe_ratio,
                "aggregate_max_drawdown": agg_m.maximum_drawdown,
                "benchmark_total_return": bm_total_ret,
                "excess_return": (
                    (agg_m.total_return - bm_total_ret)
                    if agg_m.total_return is not None
                    else None
                ),
            },
            environment_details={
                "python_version": platform.python_version(),
                "platform": platform.platform(),
            },
            execution_time_ms=elapsed_ms,
            created_at=now,
        )
    )
    db.flush()


class SimulationRunner:
    """Executes, pauses, resumes, stops, and recovers multi-cycle simulations."""

    @staticmethod
    def run_simulation(
        db: Session,
        simulation_id: UUID,
        *,
        max_cycles: int | None = None,
        timeout_seconds: float = 10.0,
        max_retries: int = 1,
        correlation_id: UUID | None = None,
    ) -> SimulationRunResult:
        """Start or resume a simulation chronologically with per-cycle checkpointing."""
        corr_id = correlation_id or uuid4()
        t0 = time.perf_counter()

        with transaction_scope(db):
            sim = db.scalar(
                select(Simulation).where(Simulation.id == simulation_id).with_for_update()
            )
            if sim is None:
                raise EntityNotFoundError(
                    f"Simulation {simulation_id} not found",
                    details={"simulation_id": str(simulation_id)},
                )
            if SimulationStatus(sim.status) == SimulationStatus.RUNNING:
                raise InvalidStateTransitionError(
                    f"Simulation {simulation_id} is already RUNNING; concurrent start rejected",
                    details={"simulation_id": str(simulation_id), "status": sim.status},
                )
            SimulationInitService.transition_status(db, sim, SimulationStatus.RUNNING)
            db.add(
                AuditEvent(
                    simulation_id=sim.id,
                    actor_type=ActorType.SYSTEM.value,
                    event_type="SIMULATION_STARTED",
                    entity_type="simulation",
                    entity_id=sim.id,
                    event_data={"status": sim.status, "max_cycles": max_cycles},
                    correlation_id=corr_id,
                    occurred_at=utc_now(),
                )
            )

        ordered_assets, ordered_dates, matrix = _build_historical_price_matrix(db, sim)
        cycles = list(
            db.scalars(
                select(SimulationCycle)
                .where(SimulationCycle.simulation_id == sim.id)
                .order_by(SimulationCycle.cycle_number.asc())
            ).all()
        )

        total_executed = 0
        total_rejected = 0
        cycles_run_now = 0
        active_cycle_id: UUID | None = None

        try:
            for cycle in cycles:
                db.refresh(sim)
                if sim.status in (SimulationStatus.PAUSED.value, SimulationStatus.STOPPED.value):
                    break
                if cycle.status == CycleStatus.COMPLETED.value:
                    continue
                if max_cycles is not None and cycles_run_now >= max_cycles:
                    break

                active_cycle_id = cycle.id
                with transaction_scope(db):
                    cycle.status = CycleStatus.RUNNING.value
                    if cycle.started_at is None:
                        cycle.started_at = utc_now()

                summary: CycleSummary = run_simulation_cycle(
                    db,
                    sim=sim,
                    cycle=cycle,
                    ordered_assets=ordered_assets,
                    historical_dates=ordered_dates,
                    historical_price_matrix=matrix,
                    timeout_seconds=timeout_seconds,
                    max_retries=max_retries,
                    correlation_id=corr_id,
                )

                total_completed_acct_count = int(
                    db.scalar(
                        select(func.count())
                        .select_from(SimulationAccountState)
                        .join(
                            SimulationAccount,
                            SimulationAccountState.simulation_account_id == SimulationAccount.id,
                        )
                        .where(
                            SimulationAccount.simulation_id == sim.id,
                            SimulationAccountState.last_completed_cycle >= cycle.cycle_number,
                        )
                    )
                    or 0
                )

                if summary.accounts_failed > 0:
                    with transaction_scope(db):
                        cycle.status = CycleStatus.FAILED.value
                        cycle.accounts_processed = total_completed_acct_count
                        cycle.accounts_failed = summary.accounts_failed
                    raise AgentExecutionError(
                        f"Cycle {cycle.cycle_number} completed with "
                        f"{summary.accounts_failed} failed account(s)",
                        details={
                            "cycle_number": cycle.cycle_number,
                            "accounts_failed": summary.accounts_failed,
                        },
                    )

                with transaction_scope(db):
                    cycle.status = CycleStatus.COMPLETED.value
                    cycle.completed_at = utc_now()
                    cycle.accounts_processed = total_completed_acct_count
                    cycle.accounts_failed = 0

                active_cycle_id = None
                total_executed += summary.orders_executed
                total_rejected += summary.compliance_rejections
                cycles_run_now += 1

            elapsed_ms = max(1, int((time.perf_counter() - t0) * 1000))
            completed_count = sum(
                1 for c in cycles if c.status == CycleStatus.COMPLETED.value
            )

            db.refresh(sim)
            if completed_count == len(cycles) and sim.status == SimulationStatus.RUNNING.value:
                cumulative_executed = int(
                    db.scalar(
                        select(func.count())
                        .select_from(SimulationTransaction)
                        .where(SimulationTransaction.simulation_id == sim.id)
                    )
                    or 0
                )
                cumulative_rejected = int(
                    db.scalar(
                        select(func.count())
                        .select_from(TradeProposal)
                        .where(
                            TradeProposal.simulation_id == sim.id,
                            TradeProposal.status.in_(["RISK_REJECTED", "COMPLIANCE_REJECTED"]),
                        )
                    )
                    or 0
                )
                with transaction_scope(db):
                    _finalize_performance_and_benchmark(
                        db,
                        sim=sim,
                        ordered_assets=ordered_assets,
                        ordered_dates=ordered_dates,
                        matrix=matrix,
                        elapsed_ms=elapsed_ms,
                    )
                    SimulationInitService.transition_status(db, sim, SimulationStatus.COMPLETED)
                    db.add(
                        AuditEvent(
                            simulation_id=sim.id,
                            actor_type=ActorType.SYSTEM.value,
                            event_type="SIMULATION_COMPLETED",
                            entity_type="simulation",
                            entity_id=sim.id,
                            event_data={
                                "cycles_completed": completed_count,
                                "orders_executed": cumulative_executed,
                                "compliance_rejections": cumulative_rejected,
                                "elapsed_ms": elapsed_ms,
                            },
                            correlation_id=corr_id,
                            occurred_at=utc_now(),
                        )
                    )
            elif (
                max_cycles is not None
                and completed_count < len(cycles)
                and sim.status == SimulationStatus.RUNNING.value
            ):
                with transaction_scope(db):
                    SimulationInitService.transition_status(db, sim, SimulationStatus.PAUSED)

        except Exception as exc:
            db.rollback()
            failure_meta = getattr(exc, "_agent_failure_meta", None)
            with transaction_scope(db):
                if active_cycle_id is not None:
                    active_c = db.get(SimulationCycle, active_cycle_id)
                    if active_c is not None and active_c.status == CycleStatus.RUNNING.value:
                        active_c.status = CycleStatus.FAILED.value
                    if failure_meta is not None:
                        record_failed_agent_execution(
                            db,
                            agent_id=failure_meta["agent_id"],
                            simulation_id=simulation_id,
                            cycle_id=active_cycle_id,
                            account_id=None,
                            task_type=failure_meta["task_type"],
                            input_data=failure_meta["input_data"],
                            exc=exc,
                            execution_time_ms=failure_meta["execution_time_ms"],
                        )
                sim_err = db.get(Simulation, simulation_id)
                if sim_err is not None and sim_err.status == SimulationStatus.RUNNING.value:
                    SimulationInitService.transition_status(db, sim_err, SimulationStatus.FAILED)
                db.add(
                    AuditEvent(
                        simulation_id=simulation_id,
                        actor_type=ActorType.SYSTEM.value,
                        event_type="SIMULATION_FAILED",
                        entity_type="simulation",
                        entity_id=simulation_id,
                        event_data={"error_type": type(exc).__name__, "message": str(exc)},
                        correlation_id=corr_id,
                        occurred_at=utc_now(),
                    )
                )
            raise

        db.refresh(sim)
        completed_count = sum(1 for c in cycles if c.status == CycleStatus.COMPLETED.value)
        return SimulationRunResult(
            simulation_id=sim.id,
            status=SimulationStatus(sim.status),
            cycles_completed=completed_count,
            total_cycles=len(cycles),
            orders_executed=total_executed,
            compliance_rejections=total_rejected,
            elapsed_ms=max(1, int((time.perf_counter() - t0) * 1000)),
        )

    @staticmethod
    def pause_simulation(db: Session, simulation_id: UUID) -> Simulation:
        sim = db.get(Simulation, simulation_id)
        if sim is None:
            raise EntityNotFoundError(f"Simulation {simulation_id} not found")
        with transaction_scope(db):
            SimulationInitService.transition_status(db, sim, SimulationStatus.PAUSED)
        return sim

    @staticmethod
    def stop_simulation(db: Session, simulation_id: UUID) -> Simulation:
        sim = db.get(Simulation, simulation_id)
        if sim is None:
            raise EntityNotFoundError(f"Simulation {simulation_id} not found")
        with transaction_scope(db):
            SimulationInitService.transition_status(db, sim, SimulationStatus.STOPPED)
        return sim

    @staticmethod
    def recover_simulation(db: Session, simulation_id: UUID) -> Simulation:
        """Transition FAILED simulation -> RECOVERABLE -> ready to resume."""
        sim = db.get(Simulation, simulation_id)
        if sim is None:
            raise EntityNotFoundError(f"Simulation {simulation_id} not found")
        with transaction_scope(db):
            SimulationInitService.transition_status(db, sim, SimulationStatus.RECOVERABLE)
        return sim
