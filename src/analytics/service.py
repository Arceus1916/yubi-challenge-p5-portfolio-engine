"""Quantitative analytics & simulation comparison service (Appflow Sec. 5.13-5.14)."""

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from src.core.constants import ComplianceDecision, OrderStatus
from src.core.exceptions import EntityNotFoundError, ValidationError
from src.persistence.models.agent import AgentDefinition, AgentExecution
from src.persistence.models.audit_performance import BenchmarkResult, PerformanceMetric
from src.persistence.models.execution import SimulationOrder, SimulationTransaction
from src.persistence.models.portfolio import PortfolioSnapshot
from src.persistence.models.proposal import TradeProposal
from src.persistence.models.risk_compliance import ComplianceCheck
from src.persistence.models.simulation import Simulation, SimulationAccount, SimulationCycle


class AnalyticsService:
    """Computes backend-authoritative analytics from simulation & compliance records."""

    @staticmethod
    def get_simulation_analytics(db: Session, simulation_id: UUID) -> dict:
        sim = db.get(Simulation, simulation_id)
        if sim is None:
            raise EntityNotFoundError(f"Simulation {simulation_id} not found")

        agg_metric = db.scalar(
            select(PerformanceMetric)
            .where(
                PerformanceMetric.simulation_id == simulation_id,
                PerformanceMetric.account_id.is_(None),
            )
            .order_by(PerformanceMetric.created_at.desc())
        )
        benchmark = db.scalar(
            select(BenchmarkResult)
            .where(BenchmarkResult.simulation_id == simulation_id)
            .order_by(BenchmarkResult.created_at.desc())
        )
        client_metrics = list(
            db.scalars(
                select(PerformanceMetric).where(
                    PerformanceMetric.simulation_id == simulation_id,
                    PerformanceMetric.account_id.is_not(None),
                )
            ).all()
        )

        # Time series: aggregate portfolio value per cycle
        cycles = list(
            db.scalars(
                select(SimulationCycle)
                .where(SimulationCycle.simulation_id == simulation_id)
                .order_by(SimulationCycle.cycle_number.asc())
            ).all()
        )
        snaps = list(
            db.scalars(
                select(PortfolioSnapshot).where(PortfolioSnapshot.simulation_id == simulation_id)
            ).all()
        )
        by_cycle: dict[UUID, dict] = {}
        for s in snaps:
            bucket = by_cycle.setdefault(
                s.cycle_id, {"cash": 0.0, "holdings": 0.0, "total": 0.0, "drawdowns": []}
            )
            bucket["cash"] += float(s.cash_balance)
            bucket["holdings"] += float(s.holdings_value)
            bucket["total"] += float(s.total_value)
            if s.drawdown is not None:
                bucket["drawdowns"].append(float(s.drawdown))

        equity_curve = []
        for c in cycles:
            if c.id in by_cycle:
                b = by_cycle[c.id]
                avg_dd = sum(b["drawdowns"]) / len(b["drawdowns"]) if b["drawdowns"] else 0.0
                equity_curve.append(
                    {
                        "cycle_number": c.cycle_number,
                        "market_date": c.market_date.isoformat(),
                        "cash_balance": round(b["cash"], 4),
                        "holdings_value": round(b["holdings"], 4),
                        "total_value": round(b["total"], 4),
                        "average_drawdown": round(avg_dd, 6),
                    }
                )

        # Compliance & execution statistics
        total_proposals = int(
            db.scalar(
                select(func.count())
                .select_from(TradeProposal)
                .where(TradeProposal.simulation_id == simulation_id)
            )
            or 0
        )
        rejected_proposals = int(
            db.scalar(
                select(func.count())
                .select_from(TradeProposal)
                .where(
                    TradeProposal.simulation_id == simulation_id,
                    TradeProposal.status.in_(["RISK_REJECTED", "COMPLIANCE_REJECTED"]),
                )
            )
            or 0
        )
        compliance_checks_rejected = int(
            db.scalar(
                select(func.count())
                .select_from(ComplianceCheck)
                .join(TradeProposal, ComplianceCheck.proposal_id == TradeProposal.id)
                .where(
                    TradeProposal.simulation_id == simulation_id,
                    ComplianceCheck.decision == ComplianceDecision.REJECTED.value,
                )
            )
            or 0
        )
        executed_orders = int(
            db.scalar(
                select(func.count())
                .select_from(SimulationOrder)
                .where(
                    SimulationOrder.simulation_id == simulation_id,
                    SimulationOrder.status == OrderStatus.EXECUTED.value,
                )
            )
            or 0
        )
        confirmed_breaches = int(
            db.scalar(
                select(func.count())
                .select_from(SimulationTransaction)
                .join(
                    SimulationOrder,
                    SimulationTransaction.simulation_order_id == SimulationOrder.id,
                )
                .outerjoin(
                    ComplianceCheck,
                    (ComplianceCheck.simulation_order_id == SimulationOrder.id)
                    & (ComplianceCheck.decision == ComplianceDecision.APPROVED.value),
                )
                .where(
                    SimulationTransaction.simulation_id == simulation_id,
                    ComplianceCheck.id.is_(None),
                )
            )
            or 0
        )

        # Agent execution stats
        agent_defs = {a.id: a for a in db.scalars(select(AgentDefinition)).all()}
        exec_rows = list(
            db.scalars(
                select(AgentExecution).where(AgentExecution.simulation_id == simulation_id)
            ).all()
        )
        agent_stats: dict[str, dict] = {}
        for ex in exec_rows:
            ad = agent_defs.get(ex.agent_id)
            code = ad.agent_code if ad else str(ex.agent_id)
            st = agent_stats.setdefault(
                code,
                {"agent_code": code, "total": 0, "success": 0, "failed": 0, "total_ms": 0},
            )
            st["total"] += 1
            if ex.status == "SUCCESS":
                st["success"] += 1
            elif ex.status in ("FAILED", "TIMEOUT"):
                st["failed"] += 1
            if ex.execution_time_ms is not None:
                st["total_ms"] += int(ex.execution_time_ms)

        for st in agent_stats.values():
            st["avg_ms"] = round(st["total_ms"] / st["total"], 2) if st["total"] > 0 else 0.0

        return {
            "simulation_id": str(simulation_id),
            "status": sim.status,
            "aggregate_metrics": (
                {
                    "total_return": agg_metric.total_return,
                    "annualized_return": agg_metric.annualized_return,
                    "volatility": agg_metric.volatility,
                    "sharpe_ratio": agg_metric.sharpe_ratio,
                    "maximum_drawdown": agg_metric.maximum_drawdown,
                    "value_at_risk": agg_metric.value_at_risk,
                    "expected_shortfall": agg_metric.expected_shortfall,
                    "benchmark_return": agg_metric.benchmark_return,
                }
                if agg_metric
                else None
            ),
            "benchmark": benchmark.result_metrics if benchmark else None,
            "equity_curve": equity_curve,
            "client_metrics": [
                {
                    "account_id": str(cm.account_id),
                    "total_return": cm.total_return,
                    "annualized_return": cm.annualized_return,
                    "volatility": cm.volatility,
                    "sharpe_ratio": cm.sharpe_ratio,
                    "maximum_drawdown": cm.maximum_drawdown,
                }
                for cm in client_metrics
            ],
            "compliance_summary": {
                "total_proposals": total_proposals,
                "prevented_rejections": rejected_proposals,
                "compliance_checks_rejected": compliance_checks_rejected,
                "executed_orders": executed_orders,
                "confirmed_breaches": confirmed_breaches,
            },
            "agent_effectiveness": list(agent_stats.values()),
        }

    @staticmethod
    def compare_simulations(db: Session, simulation_ids: list[UUID]) -> dict:
        """Compare multiple simulations while explicitly flagging configuration differences."""
        if len(set(simulation_ids)) < 2:
            raise ValidationError(
                "At least two distinct simulation IDs are required for comparison"
            )
        sims = [db.get(Simulation, sid) for sid in simulation_ids]
        if any(s is None for s in sims):
            raise EntityNotFoundError("One or more simulations not found for comparison")

        valid_sims = [s for s in sims if s is not None]
        datasets = {str(s.dataset_id) for s in valid_sims}
        ranges = {(s.start_date.isoformat(), s.end_date.isoformat()) for s in valid_sims}
        freqs = {s.evaluation_frequency for s in valid_sims}
        acct_counts = {
            int(
                db.scalar(
                    select(func.count())
                    .select_from(SimulationAccount)
                    .where(SimulationAccount.simulation_id == s.id)
                )
                or 0
            )
            for s in valid_sims
        }
        comparable = (
            len(datasets) == 1 and len(ranges) == 1 and len(freqs) == 1 and len(acct_counts) == 1
        )
        differences: list[str] = []
        if len(datasets) > 1:
            differences.append("Different market datasets")
        if len(ranges) > 1:
            differences.append("Different start/end date ranges")
        if len(freqs) > 1:
            differences.append("Different evaluation frequencies")
        if len(acct_counts) > 1:
            differences.append("Different participating account counts")

        entries = [AnalyticsService.get_simulation_analytics(db, s.id) for s in valid_sims]
        return {
            "comparable": comparable,
            "configuration_differences": differences,
            "simulations": entries,
        }
