"""Deterministic Decimal portfolio valuation, returns, and drawdown calculations.

Formula definitions (TRD Sec. 5.1-5.3):
- V_p = C + sum_i (q_i * P_i)
- w_i = (q_i * P_i) / V_p,  w_cash = C / V_p
- R_p,t = (V_p,t - V_p,t-1 - F_t) / V_p,t-1
- Drawdown_t = (Peak_t - V_p,t) / Peak_t
"""

from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from src.core.decimal_math import quantize_money, quantize_weight, to_decimal
from src.core.exceptions import ValidationError


@dataclass(frozen=True)
class ValuationSnapshot:
    """Exact Decimal portfolio valuation breakdown."""

    cash_balance: Decimal
    holdings_value: Decimal
    total_value: Decimal
    position_values: dict[UUID, Decimal]
    weights: dict[UUID, Decimal]
    cash_weight: Decimal


def compute_portfolio_valuation(
    cash_balance: Decimal,
    holdings_qty: dict[UUID, Decimal],
    prices: dict[UUID, Decimal],
) -> ValuationSnapshot:
    """Value portfolio cash and holdings at exact market snapshot prices."""
    cash = quantize_money(cash_balance)
    if cash < Decimal("0"):
        raise ValidationError(f"Negative cash balance cannot be valued: {cash}")

    position_values: dict[UUID, Decimal] = {}
    holdings_val = Decimal("0.0000")
    for asset_id, raw_qty in holdings_qty.items():
        qty = to_decimal(raw_qty)
        if qty < Decimal("0"):
            raise ValidationError(f"Negative holding quantity for asset {asset_id}: {qty}")
        if qty == Decimal("0"):
            continue
        price = prices.get(asset_id)
        if price is None or to_decimal(price) <= Decimal("0"):
            raise ValidationError(
                f"Missing or non-positive market price for held asset {asset_id}"
            )
        pos_val = quantize_money(qty * to_decimal(price))
        position_values[asset_id] = pos_val
        holdings_val = quantize_money(holdings_val + pos_val)

    total_val = quantize_money(cash + holdings_val)
    weights: dict[UUID, Decimal] = {}
    if total_val > Decimal("0"):
        for asset_id, pos_val in position_values.items():
            weights[asset_id] = quantize_weight(pos_val / total_val)
        cash_weight = quantize_weight(cash / total_val)
    else:
        cash_weight = Decimal("0.0000000000")

    return ValuationSnapshot(
        cash_balance=cash,
        holdings_value=holdings_val,
        total_value=total_val,
        position_values=position_values,
        weights=weights,
        cash_weight=cash_weight,
    )


def compute_period_return(
    previous_value: Decimal,
    current_value: Decimal,
    external_flow: Decimal = Decimal("0"),
) -> float | None:
    """Compute single-period return R_p,t = (V_t - V_{t-1} - F_t) / V_{t-1}."""
    prev = to_decimal(previous_value)
    if prev <= Decimal("0"):
        return None
    curr = to_decimal(current_value)
    flow = to_decimal(external_flow)
    return float((curr - prev - flow) / prev)


def compute_drawdown(peak_value: Decimal, current_value: Decimal) -> float:
    """Compute non-negative drawdown (Peak_t - V_t) / Peak_t."""
    peak = to_decimal(peak_value)
    if peak <= Decimal("0"):
        return 0.0
    curr = to_decimal(current_value)
    if curr >= peak:
        return 0.0
    return float((peak - curr) / peak)
