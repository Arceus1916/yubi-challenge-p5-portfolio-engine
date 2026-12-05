"""Agent registry, structured I/O validation, DAG dependency checks, and bounded execution."""

import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeoutError
from threading import Lock
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from src.core.constants import AgentExecutionStatus, AgentType
from src.core.exceptions import DomainError
from src.persistence.base import utc_now
from src.persistence.models.agent import AgentDefinition, AgentExecution, AgentTaskDependency

_POOL_LOCK = Lock()
_COMPUTE_POOL = ThreadPoolExecutor(max_workers=4, thread_name_prefix="agent-compute")


def _get_compute_pool() -> ThreadPoolExecutor:
    with _POOL_LOCK:
        return _COMPUTE_POOL


def _recycle_compute_pool(stale_pool: ThreadPoolExecutor) -> None:
    """Replace an exhausted/timed-out pool so hung threads cannot starve future tasks."""
    global _COMPUTE_POOL
    with _POOL_LOCK:
        if _COMPUTE_POOL is stale_pool:
            _COMPUTE_POOL = ThreadPoolExecutor(max_workers=4, thread_name_prefix="agent-compute")
            stale_pool.shutdown(wait=False, cancel_futures=True)


class AgentExecutionError(DomainError):
    """Raised when a specialist agent fails, times out, or produces invalid output."""

    code = "AGENT_EXECUTION_FAILED"
    http_status = 500


# --- Structured Versioned Agent Output Contracts (TRD Sec. 4.1-4.2) ---


class MarketIntelligenceOutput(BaseModel):
    market_date: str
    lookback_observations: int
    market_regime: str
    average_annual_vol: float
    asset_signals: dict[str, dict[str, float]]


class ClientProfileOutput(BaseModel):
    client_id: str
    account_id: str
    policy_id: str
    policy_version: int
    objective: str
    risk_tolerance: str
    min_liquidity_weight: str
    max_asset_concentration: str
    allowed_symbols: list[str]
    restricted_symbols: list[str]


class PortfolioAnalystOutput(BaseModel):
    total_value: str
    cash_balance: str
    cash_weight: str
    holdings_count: int
    current_drawdown: float
    max_weight_drift: float


class StrategyOutput(BaseModel):
    decision: str
    reason: str
    market_regime: str
    max_weight_drift: float
    rationale: dict[str, Any] = Field(default_factory=dict)


class OptimizerOutput(BaseModel):
    solver_status: str
    fallback_used: bool
    expected_return: float
    expected_volatility: float
    proposed_trades_count: int
    proposal_id: str | None = None


class RiskAgentOutput(BaseModel):
    proposal_id: str
    risk_status: str
    portfolio_volatility: float | None
    value_at_risk: float | None
    expected_shortfall: float | None
    concentration_score: float | None


class ComplianceAgentOutput(BaseModel):
    proposal_id: str
    decision: str
    rules_evaluated: int
    violations_count: int


class ExecutionAgentOutput(BaseModel):
    proposal_id: str
    executed_count: int
    rejected_count: int


class PerformanceAuditOutput(BaseModel):
    snapshot_id: str
    total_value: str
    reconciled: bool
    cumulative_return: float | None
    drawdown: float | None


DEFAULT_AGENT_SPECS: list[dict[str, str]] = [
    {
        "agent_code": "ORCHESTRATOR",
        "name": "Orchestrator Agent",
        "responsibility": "Coordinates simulation cycles, DAG dependencies, and checkpoints.",
        "agent_type": AgentType.DETERMINISTIC.value,
        "version": "1.0.0",
    },
    {
        "agent_code": "CLIENT_PROFILE",
        "name": "Client Profile Agent",
        "responsibility": "Interprets versioned client investment profiles and policy bounds.",
        "agent_type": AgentType.DETERMINISTIC.value,
        "version": "1.0.0",
    },
    {
        "agent_code": "MARKET_INTELLIGENCE",
        "name": "Market Intelligence Agent",
        "responsibility": "Computes rolling returns, volatility, covariance, and market regime.",
        "agent_type": AgentType.DETERMINISTIC.value,
        "version": "1.0.0",
    },
    {
        "agent_code": "PORTFOLIO_ANALYST",
        "name": "Portfolio Analyst Agent",
        "responsibility": "Evaluates portfolio valuation, weights, drift, and drawdown.",
        "agent_type": AgentType.DETERMINISTIC.value,
        "version": "1.0.0",
    },
    {
        "agent_code": "STRATEGY",
        "name": "Strategy Agent",
        "responsibility": "Determines INITIAL, REBALANCE, or HOLD actions and rationale.",
        "agent_type": AgentType.HYBRID.value,
        "version": "1.0.0",
    },
    {
        "agent_code": "OPTIMIZER",
        "name": "Portfolio Optimization Engine",
        "responsibility": "Solves constrained mean-variance optimization with safe fallbacks.",
        "agent_type": AgentType.DETERMINISTIC.value,
        "version": "1.0.0",
    },
    {
        "agent_code": "RISK_ASSESSMENT",
        "name": "Risk Assessment Agent",
        "responsibility": "Evaluates post-trade volatility, VaR, ES, liquidity, and concentration.",
        "agent_type": AgentType.DETERMINISTIC.value,
        "version": "1.0.0",
    },
    {
        "agent_code": "COMPLIANCE",
        "name": "Deterministic Compliance Engine",
        "responsibility": "Enforces non-negotiable policy and pre-execution restrictions.",
        "agent_type": AgentType.DETERMINISTIC.value,
        "version": "1.0.0",
    },
    {
        "agent_code": "EXECUTION",
        "name": "Execution Agent",
        "responsibility": "Processes compliance-authorized orders atomically with idempotency.",
        "agent_type": AgentType.DETERMINISTIC.value,
        "version": "1.0.0",
    },
    {
        "agent_code": "PERFORMANCE_AUDIT",
        "name": "Performance and Audit Agent",
        "responsibility": "Computes portfolio snapshots, reconciliation, and analytics.",
        "agent_type": AgentType.DETERMINISTIC.value,
        "version": "1.0.0",
    },
]


def ensure_agent_definitions(db: Session) -> dict[str, AgentDefinition]:
    """Idempotently register all 10 specialist agents in agent_definitions."""
    existing = {a.agent_code: a for a in db.scalars(select(AgentDefinition)).all()}
    now = utc_now()
    for spec in DEFAULT_AGENT_SPECS:
        if spec["agent_code"] not in existing:
            agent = AgentDefinition(
                agent_code=spec["agent_code"],
                name=spec["name"],
                responsibility=spec["responsibility"],
                agent_type=spec["agent_type"],
                version=spec["version"],
                is_enabled=True,
                created_at=now,
            )
            db.add(agent)
            db.flush()
            existing[agent.agent_code] = agent
    return existing


def _has_dependency_path(
    db: Session, start_exec_id: UUID, target_exec_id: UUID, visited: set[UUID] | None = None
) -> bool:
    """DFS check to prevent dependency cycles in AgentTaskDependency."""
    if start_exec_id == target_exec_id:
        return True
    visited = visited or set()
    if start_exec_id in visited:
        return False
    visited.add(start_exec_id)
    upstream = db.scalars(
        select(AgentTaskDependency.depends_on_execution_id).where(
            AgentTaskDependency.execution_id == start_exec_id
        )
    ).all()
    return any(_has_dependency_path(db, dep_id, target_exec_id, visited) for dep_id in upstream)


def record_task_dependency(
    db: Session, *, execution_id: UUID, depends_on_execution_id: UUID
) -> None:
    """Persist an acyclic DAG edge between agent executions."""
    if execution_id == depends_on_execution_id:
        raise AgentExecutionError("Agent task cannot depend on itself")
    if _has_dependency_path(db, depends_on_execution_id, execution_id):
        raise AgentExecutionError("Dependency cycle detected in agent task DAG")
    db.add(
        AgentTaskDependency(
            execution_id=execution_id,
            depends_on_execution_id=depends_on_execution_id,
            created_at=utc_now(),
        )
    )
    db.flush()


def run_bounded_compute[TOut](
    fn: Callable[[], TOut],
    *,
    timeout_seconds: float = 10.0,
    max_retries: int = 1,
) -> TOut:
    """Execute pure computational agent logic with bounded timeout and retry limit."""
    last_exc: Exception | None = None
    attempts = max(1, max_retries + 1)
    for _ in range(attempts):
        pool = _get_compute_pool()
        future = pool.submit(fn)
        try:
            return future.result(timeout=timeout_seconds)
        except FuturesTimeoutError as exc:
            future.cancel()
            _recycle_compute_pool(pool)
            last_exc = TimeoutError(f"Agent computation timed out after {timeout_seconds}s")
            last_exc.__cause__ = exc
        except DomainError:
            raise
        except Exception as exc:
            last_exc = exc
    assert last_exc is not None
    raise last_exc


def start_agent_execution(
    db: Session,
    *,
    agent_def: AgentDefinition,
    simulation_id: UUID,
    cycle_id: UUID,
    account_id: UUID | None,
    task_type: str,
    input_data: dict[str, Any],
    depends_on_ids: list[UUID] | None = None,
) -> AgentExecution:
    """Create a RUNNING AgentExecution record and link validated DAG dependencies."""
    now = utc_now()
    exec_row = AgentExecution(
        agent_id=agent_def.id,
        simulation_id=simulation_id,
        cycle_id=cycle_id,
        account_id=account_id,
        task_type=task_type,
        status=AgentExecutionStatus.RUNNING.value,
        input_data=input_data,
        output_data=None,
        error_details=None,
        started_at=now,
        created_at=now,
    )
    db.add(exec_row)
    db.flush()

    if depends_on_ids:
        seen_deps: set[UUID] = set()
        for dep_id in depends_on_ids:
            if dep_id == exec_row.id:
                raise AgentExecutionError("Agent task cannot depend on itself")
            if dep_id not in seen_deps:
                seen_deps.add(dep_id)
                # Newly created exec_row has zero incoming edges, so upstream edges stay acyclic.
                db.add(
                    AgentTaskDependency(
                        execution_id=exec_row.id,
                        depends_on_execution_id=dep_id,
                        created_at=now,
                    )
                )
        db.flush()
    return exec_row


def complete_agent_execution(
    db: Session,
    exec_row: AgentExecution,
    *,
    output_model: BaseModel,
    t0_perf: float,
) -> AgentExecution:
    """Mark an AgentExecution as SUCCESS with validated structured output."""
    exec_row.status = AgentExecutionStatus.SUCCESS.value
    exec_row.output_data = output_model.model_dump()
    exec_row.execution_time_ms = max(0, int((time.perf_counter() - t0_perf) * 1000))
    exec_row.completed_at = utc_now()
    db.flush()
    return exec_row


def fail_agent_execution(
    db: Session,
    exec_row: AgentExecution,
    *,
    exc: Exception,
    t0_perf: float,
) -> AgentExecution:
    """Mark an AgentExecution as TIMEOUT or FAILED without producing accepted results."""
    is_timeout = isinstance(exc, TimeoutError | FuturesTimeoutError)
    exec_row.status = (
        AgentExecutionStatus.TIMEOUT.value if is_timeout else AgentExecutionStatus.FAILED.value
    )
    exec_row.error_details = {
        "error_type": type(exc).__name__,
        "message": str(exc),
    }
    exec_row.execution_time_ms = max(0, int((time.perf_counter() - t0_perf) * 1000))
    exec_row.completed_at = utc_now()
    db.flush()
    return exec_row


def record_failed_agent_execution(
    db: Session,
    *,
    agent_id: UUID,
    simulation_id: UUID,
    cycle_id: UUID,
    account_id: UUID | None,
    task_type: str,
    input_data: dict[str, Any],
    exc: Exception,
    execution_time_ms: int,
) -> AgentExecution:
    """Persist a durable FAILED/TIMEOUT AgentExecution row inside a recovery transaction."""
    now = utc_now()
    is_timeout = isinstance(exc, TimeoutError | FuturesTimeoutError)
    row = AgentExecution(
        agent_id=agent_id,
        simulation_id=simulation_id,
        cycle_id=cycle_id,
        account_id=account_id,
        task_type=task_type,
        status=(
            AgentExecutionStatus.TIMEOUT.value if is_timeout else AgentExecutionStatus.FAILED.value
        ),
        input_data=input_data,
        output_data=None,
        error_details={"error_type": type(exc).__name__, "message": str(exc)},
        execution_time_ms=max(0, execution_time_ms),
        started_at=now,
        completed_at=now,
        created_at=now,
    )
    db.add(row)
    db.flush()
    return row
