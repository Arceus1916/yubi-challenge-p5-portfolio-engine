"""Accounting reconciliation checks (INV-08) and cycle snapshot persistence."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.core.constants import CASH_RECONCILIATION_TOLERANCE
from src.core.decimal_math import quantize_money, quantize_quantity, to_decimal
from src.financial.valuation import (
    compute_drawdown,
    compute_period_return,
    compute_portfolio_valuation,
)
from src.persistence.base import utc_now
from src.persistence.models.portfolio import PortfolioSnapshot, PortfolioSnapshotHolding
from src.persistence.models.simulation import (
    SimulationAccount,
    SimulationAccountState,
    SimulationCashLedger,
    SimulationHolding,
)


@dataclass(frozen=True)
class ReconciliationReport:
    """Cash ledger, holdings, and valuation reconciliation result."""

    simulation_account_id: UUID
    state_cash: Decimal
    ledger_sum: Decimal
    cash_discrepancy: Decimal
    reconciled: bool


def reconcile_simulation_account(
    db: Session, simulation_account_id: UUID
) -> ReconciliationReport:
    """Verify SimulationAccountState.cash_balance matches sum of SimulationCashLedger entries."""
    state = db.scalar(
        select(SimulationAccountState).where(
            SimulationAccountState.simulation_account_id == simulation_account_id
        )
    )
    if state is None:
        raise ValueError(f"SimulationAccountState missing for {simulation_account_id}")

    entries = db.scalars(
        select(SimulationCashLedger)
        .where(SimulationCashLedger.simulation_account_id == simulation_account_id)
        .order_by(SimulationCashLedger.created_at.asc())
    ).all()
    ledger_sum = quantize_money(sum((to_decimal(e.amount) for e in entries), Decimal("0")))
    state_cash = quantize_money(state.cash_balance)
    discrepancy = abs(state_cash - ledger_sum)

    return ReconciliationReport(
        simulation_account_id=simulation_account_id,
        state_cash=state_cash,
        ledger_sum=ledger_sum,
        cash_discrepancy=discrepancy,
        reconciled=discrepancy <= CASH_RECONCILIATION_TOLERANCE,
    )


def record_cycle_portfolio_snapshot(
    db: Session,
    *,
    sim_account: SimulationAccount,
    cycle_id: UUID,
    snapshot_date: date,
    prices: dict[UUID, Decimal],
    previous_total_value: Decimal | None = None,
    running_peak_value: Decimal | None = None,
) -> PortfolioSnapshot:
    """Persist point-in-time PortfolioSnapshot + PortfolioSnapshotHolding rows (idempotent)."""
    existing = db.scalar(
        select(PortfolioSnapshot).where(
            PortfolioSnapshot.account_id == sim_account.account_id,
            PortfolioSnapshot.cycle_id == cycle_id,
        )
    )
    if existing is not None:
        return existing

    state = db.scalar(
        select(SimulationAccountState).where(
            SimulationAccountState.simulation_account_id == sim_account.id
        )
    )
    if state is None:
        raise ValueError(f"SimulationAccountState missing for {sim_account.id}")

    holdings = db.scalars(
        select(SimulationHolding).where(
            SimulationHolding.simulation_account_id == sim_account.id
        )
    ).all()
    holdings_qty = {
        h.asset_id: quantize_quantity(h.quantity) for h in holdings if h.quantity > Decimal("0")
    }
    valuation = compute_portfolio_valuation(
        quantize_money(state.cash_balance), holdings_qty, prices
    )

    prev_val = (
        previous_total_value if previous_total_value is not None else sim_account.initial_cash
    )
    period_ret = compute_period_return(prev_val, valuation.total_value)
    cum_ret = compute_period_return(sim_account.initial_cash, valuation.total_value)
    peak = max(
        running_peak_value if running_peak_value is not None else sim_account.initial_cash,
        valuation.total_value,
    )
    drawdown = compute_drawdown(peak, valuation.total_value)

    now = utc_now()
    snap = PortfolioSnapshot(
        account_id=sim_account.account_id,
        simulation_id=sim_account.simulation_id,
        cycle_id=cycle_id,
        snapshot_date=snapshot_date,
        cash_balance=valuation.cash_balance,
        holdings_value=valuation.holdings_value,
        total_value=valuation.total_value,
        portfolio_return=period_ret,
        cumulative_return=cum_ret,
        drawdown=drawdown,
        created_at=now,
    )
    db.add(snap)
    db.flush()

    for asset_id, qty in holdings_qty.items():
        db.add(
            PortfolioSnapshotHolding(
                portfolio_snapshot_id=snap.id,
                asset_id=asset_id,
                quantity=qty,
                market_price=prices[asset_id],
                market_value=valuation.position_values[asset_id],
                allocation_weight=valuation.weights[asset_id],
            )
        )
    db.flush()
    return snap
