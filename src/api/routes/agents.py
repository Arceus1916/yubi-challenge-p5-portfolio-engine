"""Multi-agent registry, operational status, and execution provenance REST routes."""

from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from src.agents.base import ensure_agent_definitions
from src.core.exceptions import EntityNotFoundError
from src.persistence.models.agent import AgentDefinition, AgentExecution, AgentTaskDependency
from src.persistence.session import get_db

router = APIRouter(prefix="/api/v1/agents", tags=["Agent Operations"])


@router.get("")
def list_agents(db: Session = Depends(get_db)) -> list[dict]:
    """List registered specialist agents with aggregate execution counts."""
    agent_count = int(db.scalar(select(func.count()).select_from(AgentDefinition)) or 0)
    if agent_count == 0:
        ensure_agent_definitions(db)
        db.commit()
    agents = list(
        db.scalars(select(AgentDefinition).order_by(AgentDefinition.agent_code.asc())).all()
    )
    exec_rows = db.execute(
        select(
            AgentExecution.agent_id,
            AgentExecution.status,
            func.count(AgentExecution.id),
            func.sum(AgentExecution.execution_time_ms),
            func.count(AgentExecution.execution_time_ms),
        ).group_by(AgentExecution.agent_id, AgentExecution.status)
    ).all()

    stats_map: dict[UUID, dict] = {}
    for aid, st, cnt, sum_ms, cnt_ms in exec_rows:
        entry = stats_map.setdefault(
            aid,
            {"total": 0, "success": 0, "failed": 0, "_sum_ms": 0.0, "_cnt_ms": 0, "avg_ms": 0.0},
        )
        entry["total"] += int(cnt)
        if st == "SUCCESS":
            entry["success"] += int(cnt)
        elif st in ("FAILED", "TIMEOUT"):
            entry["failed"] += int(cnt)
        if sum_ms is not None and cnt_ms:
            entry["_sum_ms"] += float(sum_ms)
            entry["_cnt_ms"] += int(cnt_ms)

    for entry in stats_map.values():
        cnt_ms = entry.pop("_cnt_ms")
        sum_ms = entry.pop("_sum_ms")
        entry["avg_ms"] = round(sum_ms / cnt_ms, 2) if cnt_ms > 0 else 0.0

    return [
        {
            "id": str(a.id),
            "agent_code": a.agent_code,
            "name": a.name,
            "responsibility": a.responsibility,
            "agent_type": a.agent_type,
            "version": a.version,
            "is_enabled": a.is_enabled,
            "stats": stats_map.get(a.id, {"total": 0, "success": 0, "failed": 0, "avg_ms": 0.0}),
        }
        for a in agents
    ]


@router.get("/status")
def agent_operational_status(
    simulation_id: UUID | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict:
    """Return operational agent execution summary."""
    stmt = select(AgentExecution.status, func.count(AgentExecution.id))
    if simulation_id is not None:
        stmt = stmt.where(AgentExecution.simulation_id == simulation_id)
    rows = db.execute(stmt.group_by(AgentExecution.status)).all()
    counts = {st: int(cnt) for st, cnt in rows}
    return {
        "simulation_id": str(simulation_id) if simulation_id else None,
        "counts": counts,
    }


@router.get("/executions")
def list_agent_executions(
    simulation_id: UUID | None = Query(default=None),
    cycle_id: UUID | None = Query(default=None),
    account_id: UUID | None = Query(default=None),
    status: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
) -> list[dict]:
    """List agent task execution records with filtering."""
    stmt = select(AgentExecution)
    if simulation_id is not None:
        stmt = stmt.where(AgentExecution.simulation_id == simulation_id)
    if cycle_id is not None:
        stmt = stmt.where(AgentExecution.cycle_id == cycle_id)
    if account_id is not None:
        stmt = stmt.where(AgentExecution.account_id == account_id)
    if status:
        stmt = stmt.where(AgentExecution.status == status)
    rows = list(db.scalars(stmt.order_by(AgentExecution.created_at.desc()).limit(limit)).all())
    defs = {a.id: a.agent_code for a in db.scalars(select(AgentDefinition)).all()}
    return [
        {
            "id": str(r.id),
            "agent_id": str(r.agent_id),
            "agent_code": defs.get(r.agent_id, ""),
            "simulation_id": str(r.simulation_id),
            "cycle_id": str(r.cycle_id),
            "account_id": str(r.account_id) if r.account_id else None,
            "task_type": r.task_type,
            "status": r.status,
            "execution_time_ms": r.execution_time_ms,
            "started_at": r.started_at,
            "completed_at": r.completed_at,
            "error_details": r.error_details,
        }
        for r in rows
    ]


@router.get("/executions/{execution_id}")
def get_agent_execution(execution_id: UUID, db: Session = Depends(get_db)) -> dict:
    """Retrieve complete agent execution payload and upstream DAG dependencies."""
    ex = db.get(AgentExecution, execution_id)
    if ex is None:
        raise EntityNotFoundError(f"AgentExecution {execution_id} not found")
    deps = list(
        db.scalars(
            select(AgentTaskDependency.depends_on_execution_id).where(
                AgentTaskDependency.execution_id == execution_id
            )
        ).all()
    )
    ad = db.get(AgentDefinition, ex.agent_id)
    return {
        "id": str(ex.id),
        "agent_code": ad.agent_code if ad else "",
        "simulation_id": str(ex.simulation_id),
        "cycle_id": str(ex.cycle_id),
        "account_id": str(ex.account_id) if ex.account_id else None,
        "task_type": ex.task_type,
        "status": ex.status,
        "input_data": ex.input_data,
        "output_data": ex.output_data,
        "error_details": ex.error_details,
        "execution_time_ms": ex.execution_time_ms,
        "depends_on": [str(d) for d in deps],
    }
