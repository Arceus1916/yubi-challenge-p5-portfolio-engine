"""Simulation lifecycle, monitoring, comparison, and client-scoped portfolio routes."""

from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from src.analytics.service import AnalyticsService
from src.core.constants import CycleStatus
from src.core.exceptions import ClientIsolationError, EntityNotFoundError
from src.financial.valuation import compute_portfolio_valuation
from src.market_data.repository import MarketDataRepository
from src.persistence.models.account import Account
from src.persistence.models.execution import SimulationOrder, SimulationTransaction
from src.persistence.models.market_data import Asset
from src.persistence.models.portfolio import PortfolioSnapshot
from src.persistence.models.simulation import (
    Simulation,
    SimulationAccount,
    SimulationAccountState,
    SimulationCycle,
    SimulationHolding,
)
from src.persistence.session import get_db
from src.simulation.runner import SimulationRunner
from src.simulation.schemas import (
    SimulationCreateRequest,
    SimulationDetailResponse,
    SimulationResponse,
)
from src.simulation.service import SimulationInitService

router = APIRouter(prefix="/api/v1/simulations", tags=["Simulations"])


@router.post("", response_model=SimulationDetailResponse, status_code=status.HTTP_201_CREATED)
def create_simulation(
    payload: SimulationCreateRequest,
    db: Session = Depends(get_db),
) -> SimulationDetailResponse:
    """Create, validate, and initialize an isolated simulation run."""
    return SimulationInitService.create_and_initialize_simulation(db, payload)


@router.get("", response_model=list[SimulationResponse])
def list_simulations(db: Session = Depends(get_db)) -> list[SimulationResponse]:
    """List all configured and executed simulations."""
    return SimulationInitService.list_simulations(db)


@router.get("/compare")
def compare_simulations(
    ids: list[UUID] = Query(..., description="Two or more simulation IDs to compare"),
    db: Session = Depends(get_db),
) -> dict:
    """Compare multiple simulations and surface configuration differences."""
    return AnalyticsService.compare_simulations(db, ids)


@router.get("/{simulation_id}", response_model=SimulationDetailResponse)
def get_simulation(
    simulation_id: UUID,
    db: Session = Depends(get_db),
) -> SimulationDetailResponse:
    """Retrieve simulation details and participating isolated simulation accounts."""
    return SimulationInitService.get_simulation_detail(db, simulation_id)


@router.post("/{simulation_id}/start")
def start_simulation(
    simulation_id: UUID,
    max_cycles: int | None = Query(default=None, ge=1),
    db: Session = Depends(get_db),
) -> dict:
    """Start (or resume) simulation execution synchronously with per-cycle checkpoints."""
    res = SimulationRunner.run_simulation(db, simulation_id, max_cycles=max_cycles)
    return {
        "simulation_id": str(res.simulation_id),
        "status": res.status.value,
        "cycles_completed": res.cycles_completed,
        "total_cycles": res.total_cycles,
        "orders_executed": res.orders_executed,
        "compliance_rejections": res.compliance_rejections,
        "elapsed_ms": res.elapsed_ms,
    }


@router.post("/{simulation_id}/pause")
def pause_simulation(simulation_id: UUID, db: Session = Depends(get_db)) -> dict:
    sim = SimulationRunner.pause_simulation(db, simulation_id)
    return {"simulation_id": str(sim.id), "status": sim.status}


@router.post("/{simulation_id}/resume")
def resume_simulation(
    simulation_id: UUID,
    max_cycles: int | None = Query(default=None, ge=1),
    db: Session = Depends(get_db),
) -> dict:
    res = SimulationRunner.run_simulation(db, simulation_id, max_cycles=max_cycles)
    return {
        "simulation_id": str(res.simulation_id),
        "status": res.status.value,
        "cycles_completed": res.cycles_completed,
        "total_cycles": res.total_cycles,
        "orders_executed": res.orders_executed,
        "compliance_rejections": res.compliance_rejections,
        "elapsed_ms": res.elapsed_ms,
    }


@router.post("/{simulation_id}/stop")
def stop_simulation(simulation_id: UUID, db: Session = Depends(get_db)) -> dict:
    sim = SimulationRunner.stop_simulation(db, simulation_id)
    return {"simulation_id": str(sim.id), "status": sim.status}


@router.post("/{simulation_id}/recover")
def recover_simulation(simulation_id: UUID, db: Session = Depends(get_db)) -> dict:
    sim = SimulationRunner.recover_simulation(db, simulation_id)
    return {"simulation_id": str(sim.id), "status": sim.status}


@router.get("/{simulation_id}/progress")
def get_simulation_progress(simulation_id: UUID, db: Session = Depends(get_db)) -> dict:
    sim = db.get(Simulation, simulation_id)
    if sim is None:
        raise EntityNotFoundError(f"Simulation {simulation_id} not found")
    cycles = list(
        db.scalars(
            select(SimulationCycle)
            .where(SimulationCycle.simulation_id == simulation_id)
            .order_by(SimulationCycle.cycle_number.asc())
        ).all()
    )
    completed = sum(1 for c in cycles if c.status == CycleStatus.COMPLETED.value)
    total = len(cycles)
    pct = round((completed / total) * 100.0, 2) if total > 0 else 0.0
    last_completed = next(
        (c for c in reversed(cycles) if c.status == CycleStatus.COMPLETED.value), None
    )
    return {
        "simulation_id": str(sim.id),
        "status": sim.status,
        "completed_cycles": completed,
        "total_cycles": total,
        "completion_percentage": pct,
        "current_market_date": last_completed.market_date.isoformat() if last_completed else None,
        "accounts_processed_last_cycle": last_completed.accounts_processed if last_completed else 0,
        "accounts_failed_last_cycle": last_completed.accounts_failed if last_completed else 0,
    }


@router.get("/{simulation_id}/cycles")
def list_simulation_cycles(simulation_id: UUID, db: Session = Depends(get_db)) -> list[dict]:
    if db.get(Simulation, simulation_id) is None:
        raise EntityNotFoundError(f"Simulation {simulation_id} not found")
    cycles = list(
        db.scalars(
            select(SimulationCycle)
            .where(SimulationCycle.simulation_id == simulation_id)
            .order_by(SimulationCycle.cycle_number.asc())
        ).all()
    )
    return [
        {
            "id": str(c.id),
            "cycle_number": c.cycle_number,
            "market_date": c.market_date.isoformat(),
            "status": c.status,
            "accounts_processed": c.accounts_processed,
            "accounts_failed": c.accounts_failed,
            "started_at": c.started_at,
            "completed_at": c.completed_at,
        }
        for c in cycles
    ]


@router.get("/{simulation_id}/clients/{client_id}/portfolio")
def get_simulation_client_portfolio(
    simulation_id: UUID,
    client_id: UUID,
    db: Session = Depends(get_db),
) -> dict:
    """Return isolated simulation portfolio holdings, valuation, snapshots, & transactions."""
    sim = db.get(Simulation, simulation_id)
    if sim is None:
        raise EntityNotFoundError(f"Simulation {simulation_id} not found")

    row = db.execute(
        select(SimulationAccount, Account)
        .join(Account, SimulationAccount.account_id == Account.id)
        .where(
            SimulationAccount.simulation_id == simulation_id,
            Account.client_id == client_id,
        )
    ).first()
    if row is None:
        has_account = db.scalar(select(Account.id).where(Account.client_id == client_id))
        if has_account is None:
            raise EntityNotFoundError(f"Account not found for client {client_id}")
        raise ClientIsolationError(
            "Client does not participate in the requested simulation",
            details={"simulation_id": str(simulation_id), "client_id": str(client_id)},
        )
    sim_acct, acct = row

    state = db.scalar(
        select(SimulationAccountState).where(
            SimulationAccountState.simulation_account_id == sim_acct.id
        )
    )
    holdings = list(
        db.scalars(
            select(SimulationHolding).where(
                SimulationHolding.simulation_account_id == sim_acct.id
            )
        ).all()
    )
    assets_by_id = {a.id: a for a in db.scalars(select(Asset)).all()}

    last_completed_cycle = db.scalar(
        select(SimulationCycle)
        .where(
            SimulationCycle.simulation_id == simulation_id,
            SimulationCycle.status == CycleStatus.COMPLETED.value,
        )
        .order_by(SimulationCycle.cycle_number.desc())
    )
    prices = {}
    if last_completed_cycle is not None:
        prices = {
            a.id: p.close_price
            for p, a in MarketDataRepository.get_prices_on_date(
                db, sim.dataset_id, last_completed_cycle.market_date
            )
        }

    holdings_qty = {h.asset_id: h.quantity for h in holdings if h.quantity > 0}
    cash = state.cash_balance if state else sim_acct.initial_cash
    val = (
        compute_portfolio_valuation(cash, holdings_qty, prices)
        if prices and holdings_qty
        else compute_portfolio_valuation(cash, {}, {})
    )

    snaps = list(
        db.scalars(
            select(PortfolioSnapshot)
            .where(
                PortfolioSnapshot.simulation_id == simulation_id,
                PortfolioSnapshot.account_id == acct.id,
            )
            .order_by(PortfolioSnapshot.snapshot_date.asc())
        ).all()
    )
    txs = list(
        db.scalars(
            select(SimulationTransaction)
            .where(SimulationTransaction.simulation_account_id == sim_acct.id)
            .order_by(SimulationTransaction.simulation_date.desc())
        ).all()
    )
    orders = {
        o.id: o
        for o in db.scalars(
            select(SimulationOrder).where(SimulationOrder.simulation_account_id == sim_acct.id)
        ).all()
    }

    return {
        "simulation_id": str(simulation_id),
        "client_id": str(client_id),
        "account_id": str(acct.id),
        "simulation_account_id": str(sim_acct.id),
        "initial_cash": str(sim_acct.initial_cash),
        "cash_balance": str(val.cash_balance),
        "holdings_value": str(val.holdings_value),
        "total_value": str(val.total_value),
        "holdings": [
            {
                "asset_id": str(h.asset_id),
                "symbol": assets_by_id[h.asset_id].symbol if h.asset_id in assets_by_id else "",
                "asset_class": (
                    assets_by_id[h.asset_id].asset_class if h.asset_id in assets_by_id else ""
                ),
                "quantity": str(h.quantity),
                "average_cost": str(h.average_cost),
                "market_price": str(prices[h.asset_id]) if h.asset_id in prices else None,
                "market_value": str(val.position_values.get(h.asset_id, "0.0000")),
                "weight": str(val.weights.get(h.asset_id, "0.0000000000")),
            }
            for h in holdings
            if h.quantity > 0
        ],
        "snapshots": [
            {
                "snapshot_date": s.snapshot_date.isoformat(),
                "cash_balance": str(s.cash_balance),
                "holdings_value": str(s.holdings_value),
                "total_value": str(s.total_value),
                "portfolio_return": s.portfolio_return,
                "cumulative_return": s.cumulative_return,
                "drawdown": s.drawdown,
            }
            for s in snaps
        ],
        "transactions": [
            {
                "id": str(tx.id),
                "order_id": str(tx.simulation_order_id),
                "proposal_id": (
                    str(orders[tx.simulation_order_id].proposal_id)
                    if tx.simulation_order_id in orders
                    else None
                ),
                "symbol": (
                    assets_by_id[tx.asset_id].symbol if tx.asset_id in assets_by_id else ""
                ),
                "side": tx.transaction_type,
                "quantity": str(tx.quantity),
                "execution_price": str(tx.execution_price),
                "gross_value": str(tx.gross_value),
                "fees": str(tx.fees),
                "net_cash_change": str(tx.net_cash_change),
                "simulation_date": tx.simulation_date.isoformat(),
            }
            for tx in txs
        ],
    }
