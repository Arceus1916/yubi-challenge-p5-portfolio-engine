"""Trade proposals, compliance checks, execution ledger, and audit trail routes."""

from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from src.core.constants import ComplianceDecision
from src.core.exceptions import EntityNotFoundError
from src.persistence.models.audit_performance import AuditEvent
from src.persistence.models.execution import SimulationOrder, SimulationTransaction
from src.persistence.models.market_data import Asset
from src.persistence.models.proposal import ProposedTrade, TradeProposal
from src.persistence.models.risk_compliance import ComplianceCheck, RiskAssessment
from src.persistence.session import get_db

router = APIRouter(prefix="/api/v1", tags=["Decisions, Compliance & Execution"])


@router.get("/decisions")
def list_decisions(
    simulation_id: UUID | None = Query(default=None),
    account_id: UUID | None = Query(default=None),
    status: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
) -> list[dict]:
    """List strategy trade proposals with optional simulation/account/status filters."""
    stmt = select(TradeProposal)
    if simulation_id is not None:
        stmt = stmt.where(TradeProposal.simulation_id == simulation_id)
    if account_id is not None:
        stmt = stmt.where(TradeProposal.account_id == account_id)
    if status:
        stmt = stmt.where(TradeProposal.status == status)
    rows = list(db.scalars(stmt.order_by(TradeProposal.created_at.desc()).limit(limit)).all())
    return [
        {
            "id": str(p.id),
            "account_id": str(p.account_id),
            "simulation_id": str(p.simulation_id),
            "cycle_id": str(p.cycle_id),
            "proposal_type": p.proposal_type,
            "status": p.status,
            "policy_id": str(p.policy_id),
            "created_at": p.created_at,
        }
        for p in rows
    ]


@router.get("/decisions/{proposal_id}")
def get_decision_detail(proposal_id: UUID, db: Session = Depends(get_db)) -> dict:
    """Return full provenance chain: proposal -> trades -> risk -> compliance -> orders/txs."""
    prop = db.get(TradeProposal, proposal_id)
    if prop is None:
        raise EntityNotFoundError(f"TradeProposal {proposal_id} not found")
    assets_by_id = {a.id: a.symbol for a in db.scalars(select(Asset)).all()}
    trades = list(
        db.scalars(select(ProposedTrade).where(ProposedTrade.proposal_id == proposal_id)).all()
    )
    risk = db.scalar(
        select(RiskAssessment)
        .where(RiskAssessment.proposal_id == proposal_id)
        .order_by(RiskAssessment.created_at.desc())
    )
    checks = list(
        db.scalars(
            select(ComplianceCheck)
            .where(ComplianceCheck.proposal_id == proposal_id)
            .order_by(ComplianceCheck.created_at.asc())
        ).all()
    )
    orders = list(
        db.scalars(select(SimulationOrder).where(SimulationOrder.proposal_id == proposal_id)).all()
    )
    order_ids = [o.id for o in orders]
    txs = (
        list(
            db.scalars(
                select(SimulationTransaction).where(
                    SimulationTransaction.simulation_order_id.in_(order_ids)
                )
            ).all()
        )
        if order_ids
        else []
    )
    return {
        "proposal": {
            "id": str(prop.id),
            "account_id": str(prop.account_id),
            "simulation_id": str(prop.simulation_id),
            "cycle_id": str(prop.cycle_id),
            "policy_id": str(prop.policy_id),
            "market_snapshot_id": str(prop.market_snapshot_id),
            "proposal_type": prop.proposal_type,
            "status": prop.status,
            "rationale": prop.rationale,
            "target_allocation": prop.target_allocation,
            "created_at": prop.created_at,
        },
        "proposed_trades": [
            {
                "id": str(t.id),
                "symbol": assets_by_id.get(t.asset_id, str(t.asset_id)),
                "side": t.side,
                "quantity": str(t.quantity),
                "reference_price": str(t.reference_price),
                "estimated_value": str(t.estimated_value),
                "estimated_fees": str(t.estimated_fees),
            }
            for t in trades
        ],
        "risk_assessment": (
            {
                "id": str(risk.id),
                "risk_status": risk.risk_status,
                "portfolio_volatility": risk.portfolio_volatility,
                "maximum_drawdown": risk.maximum_drawdown,
                "value_at_risk": risk.value_at_risk,
                "expected_shortfall": risk.expected_shortfall,
                "concentration_score": risk.concentration_score,
                "liquidity_score": risk.liquidity_score,
                "risk_details": risk.risk_details,
            }
            if risk
            else None
        ),
        "compliance_checks": [
            {
                "id": str(c.id),
                "validation_stage": c.validation_stage,
                "decision": c.decision,
                "account_version": c.account_version,
                "rules_evaluated": c.rules_evaluated,
                "violations": c.violations,
                "validation_hash": c.validation_hash,
                "created_at": c.created_at,
            }
            for c in checks
        ],
        "orders": [
            {
                "id": str(o.id),
                "symbol": assets_by_id.get(o.asset_id, str(o.asset_id)),
                "side": o.side,
                "quantity": str(o.quantity),
                "status": o.status,
            }
            for o in orders
        ],
        "transactions": [
            {
                "id": str(tx.id),
                "order_id": str(tx.simulation_order_id),
                "symbol": assets_by_id.get(tx.asset_id, str(tx.asset_id)),
                "side": tx.transaction_type,
                "quantity": str(tx.quantity),
                "execution_price": str(tx.execution_price),
                "gross_value": str(tx.gross_value),
                "fees": str(tx.fees),
                "net_cash_change": str(tx.net_cash_change),
            }
            for tx in txs
        ],
    }


@router.get("/compliance/summary")
def get_compliance_summary(
    simulation_id: UUID | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict:
    """Return compliance evaluation statistics distinguishing prevented vs confirmed breaches."""
    checks_stmt = select(ComplianceCheck)
    if simulation_id is not None:
        checks_stmt = checks_stmt.join(
            TradeProposal, ComplianceCheck.proposal_id == TradeProposal.id
        ).where(TradeProposal.simulation_id == simulation_id)
    checks = list(db.scalars(checks_stmt).all())
    approved = sum(1 for c in checks if c.decision == ComplianceDecision.APPROVED.value)
    rejected = sum(1 for c in checks if c.decision == ComplianceDecision.REJECTED.value)

    tx_stmt = (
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
        .where(ComplianceCheck.id.is_(None))
    )
    if simulation_id is not None:
        tx_stmt = tx_stmt.where(SimulationTransaction.simulation_id == simulation_id)
    confirmed_breaches = int(db.scalar(tx_stmt) or 0)

    return {
        "simulation_id": str(simulation_id) if simulation_id else None,
        "total_checks": len(checks),
        "approved_checks": approved,
        "prevented_rejections": rejected,
        "confirmed_breaches": confirmed_breaches,
    }


@router.get("/compliance/checks")
def list_compliance_checks(
    simulation_id: UUID | None = Query(default=None),
    decision: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
) -> list[dict]:
    stmt = select(ComplianceCheck)
    if simulation_id is not None:
        stmt = stmt.join(
            TradeProposal, ComplianceCheck.proposal_id == TradeProposal.id
        ).where(TradeProposal.simulation_id == simulation_id)
    if decision:
        stmt = stmt.where(ComplianceCheck.decision == decision)
    rows = list(db.scalars(stmt.order_by(ComplianceCheck.created_at.desc()).limit(limit)).all())
    return [
        {
            "id": str(c.id),
            "proposal_id": str(c.proposal_id),
            "account_id": str(c.account_id),
            "policy_id": str(c.policy_id),
            "validation_stage": c.validation_stage,
            "account_version": c.account_version,
            "decision": c.decision,
            "rules_evaluated": c.rules_evaluated,
            "violations": c.violations,
            "created_at": c.created_at,
        }
        for c in rows
    ]


@router.get("/compliance/violations")
def list_compliance_violations(
    simulation_id: UUID | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
) -> list[dict]:
    return list_compliance_checks(
        simulation_id=simulation_id,
        decision=ComplianceDecision.REJECTED.value,
        limit=limit,
        db=db,
    )


@router.get("/execution/orders")
def list_execution_orders(
    simulation_id: UUID | None = Query(default=None),
    status: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
) -> list[dict]:
    stmt = select(SimulationOrder)
    if simulation_id is not None:
        stmt = stmt.where(SimulationOrder.simulation_id == simulation_id)
    if status:
        stmt = stmt.where(SimulationOrder.status == status)
    rows = list(db.scalars(stmt.order_by(SimulationOrder.created_at.desc()).limit(limit)).all())
    assets_by_id = {a.id: a.symbol for a in db.scalars(select(Asset)).all()}
    return [
        {
            "id": str(o.id),
            "simulation_id": str(o.simulation_id),
            "proposal_id": str(o.proposal_id),
            "symbol": assets_by_id.get(o.asset_id, str(o.asset_id)),
            "side": o.side,
            "quantity": str(o.quantity),
            "order_type": o.order_type,
            "status": o.status,
            "created_at": o.created_at,
        }
        for o in rows
    ]


@router.get("/execution/transactions")
def list_execution_transactions(
    simulation_id: UUID | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
) -> list[dict]:
    stmt = select(SimulationTransaction)
    if simulation_id is not None:
        stmt = stmt.where(SimulationTransaction.simulation_id == simulation_id)
    rows = list(
        db.scalars(stmt.order_by(SimulationTransaction.executed_at.desc()).limit(limit)).all()
    )
    assets_by_id = {a.id: a.symbol for a in db.scalars(select(Asset)).all()}
    return [
        {
            "id": str(t.id),
            "simulation_id": str(t.simulation_id),
            "order_id": str(t.simulation_order_id),
            "symbol": assets_by_id.get(t.asset_id, str(t.asset_id)),
            "side": t.transaction_type,
            "quantity": str(t.quantity),
            "execution_price": str(t.execution_price),
            "gross_value": str(t.gross_value),
            "fees": str(t.fees),
            "net_cash_change": str(t.net_cash_change),
            "simulation_date": t.simulation_date.isoformat(),
        }
        for t in rows
    ]


@router.get("/audit/events")
def list_audit_events(
    simulation_id: UUID | None = Query(default=None),
    event_type: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
) -> list[dict]:
    stmt = select(AuditEvent)
    if simulation_id is not None:
        stmt = stmt.where(AuditEvent.simulation_id == simulation_id)
    if event_type:
        stmt = stmt.where(AuditEvent.event_type == event_type)
    rows = list(db.scalars(stmt.order_by(AuditEvent.id.desc()).limit(limit)).all())
    return [
        {
            "id": e.id,
            "simulation_id": str(e.simulation_id) if e.simulation_id else None,
            "account_id": str(e.account_id) if e.account_id else None,
            "actor_type": e.actor_type,
            "event_type": e.event_type,
            "entity_type": e.entity_type,
            "entity_id": str(e.entity_id) if e.entity_id else None,
            "event_data": e.event_data,
            "correlation_id": str(e.correlation_id),
            "occurred_at": e.occurred_at,
        }
        for e in rows
    ]
