"""Deterministic portfolio rebalancing calculator (TRD Sec. 5.6-5.7)."""

from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from src.core.constants import MIN_ORDER_VALUE_DEFAULT, OrderSide
from src.core.decimal_math import (
    compute_fee_from_bps,
    quantize_money,
    quantize_price,
    quantize_quantity,
    quantize_weight,
    to_decimal,
)
from src.financial.valuation import compute_portfolio_valuation
from src.policies.schemas import EffectiveAssetConstraint


@dataclass(frozen=True)
class ProposedOrderSpec:
    """Deterministic order specification ready for risk & compliance validation."""

    asset_id: UUID
    side: OrderSide
    quantity: Decimal
    reference_price: Decimal
    estimated_value: Decimal
    estimated_fees: Decimal


def generate_rebalance_trades(
    *,
    cash_balance: Decimal,
    holdings_qty: dict[UUID, Decimal],
    prices: dict[UUID, Decimal],
    target_weights: dict[UUID, Decimal],
    constraints: dict[UUID, EffectiveAssetConstraint],
    min_liquidity_weight: Decimal,
    max_turnover: Decimal | None = None,
    rebalance_threshold: float = 0.03,
    min_order_value: Decimal = MIN_ORDER_VALUE_DEFAULT,
    commission_bps: int = 5,
    slippage_bps: int = 5,
) -> list[ProposedOrderSpec]:
    """Generate SELL-first, BUY-second rebalance trades honoring liquidity & turnover limits."""
    valuation = compute_portfolio_valuation(cash_balance, holdings_qty, prices)
    total_val = valuation.total_value
    if total_val <= Decimal("0"):
        return []

    thresh = to_decimal(rebalance_threshold)
    min_cash_floor = quantize_money(total_val * to_decimal(min_liquidity_weight))
    priority_sells: list[ProposedOrderSpec] = []
    regular_sells: list[ProposedOrderSpec] = []
    buys_raw: list[tuple[UUID, Decimal, Decimal]] = []

    projected_cash = valuation.cash_balance
    gross_budget_turnover = (
        quantize_money(to_decimal(max_turnover) * Decimal("2") * total_val * Decimal("0.98"))
        if max_turnover is not None
        else None
    )
    used_gross = Decimal("0.0000")

    # 1. Determine SELLs first (forced liquidations & overweight trims take top priority)
    all_asset_ids = set(holdings_qty.keys()) | set(target_weights.keys())
    for asset_id in sorted(all_asset_ids):
        held_qty = quantize_quantity(holdings_qty.get(asset_id, Decimal("0")))
        price_raw = prices.get(asset_id)
        if price_raw is None or to_decimal(price_raw) <= Decimal("0"):
            continue
        price = quantize_price(price_raw)

        constraint = constraints.get(asset_id)
        is_allowed = constraint.is_allowed if constraint is not None else False
        target_w = (
            to_decimal(target_weights.get(asset_id, Decimal("0")))
            if is_allowed
            else Decimal("0")
        )
        curr_w = valuation.weights.get(asset_id, Decimal("0"))
        deviation = curr_w - target_w
        overweight = (
            is_allowed
            and constraint is not None
            and curr_w > to_decimal(constraint.max_weight)
        )

        if (not is_allowed and held_qty > Decimal("0")) or (
            held_qty > Decimal("0") and (deviation > thresh or overweight)
        ):
            # When overweight, trim to target_w (with small headroom if target_w == max_weight)
            effective_target_w = target_w
            if (
                overweight
                and constraint is not None
                and effective_target_w >= to_decimal(constraint.max_weight)
                and to_decimal(constraint.max_weight)
                > to_decimal(constraint.min_weight) + Decimal("0.002")
            ):
                effective_target_w = max(
                    to_decimal(constraint.min_weight),
                    quantize_weight(to_decimal(constraint.max_weight) - Decimal("0.002")),
                )

            target_val = quantize_money(total_val * effective_target_w)
            curr_val = valuation.position_values.get(asset_id, Decimal("0"))
            sell_val = curr_val - target_val
            if (
                sell_val >= min_order_value
                or (not is_allowed and curr_val > Decimal("0"))
                or (overweight and sell_val > Decimal("0"))
            ):
                raw_qty = (
                    held_qty
                    if not is_allowed
                    else min(held_qty, quantize_quantity(sell_val / price))
                )
                if raw_qty > Decimal("0"):
                    gross = quantize_money(raw_qty * price)
                    fees = compute_fee_from_bps(gross, commission_bps, slippage_bps)
                    if gross > Decimal("0"):
                        spec = ProposedOrderSpec(
                            asset_id=asset_id,
                            side=OrderSide.SELL,
                            quantity=raw_qty,
                            reference_price=price,
                            estimated_value=gross,
                            estimated_fees=fees,
                        )
                        if not is_allowed or overweight:
                            priority_sells.append(spec)
                        else:
                            regular_sells.append(spec)
                        projected_cash = quantize_money(projected_cash + gross - to_decimal(fees))
                        used_gross = quantize_money(used_gross + gross)
        elif is_allowed and (-deviation) > thresh:
            # Leave ~20 bps headroom below max_weight against post-fee NAV shrink
            capped_target_w = target_w
            if constraint is not None:
                safe_upper = max(
                    to_decimal(constraint.min_weight),
                    quantize_weight(to_decimal(constraint.max_weight) - Decimal("0.002")),
                )
                if capped_target_w > safe_upper:
                    capped_target_w = safe_upper
            target_val = quantize_money(total_val * capped_target_w)
            curr_val = valuation.position_values.get(asset_id, Decimal("0"))
            buy_val = target_val - curr_val
            if buy_val >= min_order_value:
                buys_raw.append((asset_id, buy_val, price))

    sells = priority_sells + regular_sells

    # 2. Allocate BUYs strictly within deployable cash above min_cash_floor & turnover budget
    deployable_cash = max(Decimal("0.0000"), quantize_money(projected_cash - min_cash_floor))
    total_buy_need = sum((b[1] for b in buys_raw), Decimal("0"))
    fee_rate = Decimal(commission_bps + slippage_bps) / Decimal("10000")

    buys: list[ProposedOrderSpec] = []
    if deployable_cash >= min_order_value and total_buy_need > Decimal("0"):
        max_gross_budget = deployable_cash / (Decimal("1") + fee_rate)
        if gross_budget_turnover is not None:
            rem_turnover_gross = max(Decimal("0.0000"), gross_budget_turnover - used_gross)
            max_gross_budget = min(max_gross_budget, rem_turnover_gross)

        scale = min(Decimal("1"), max_gross_budget / total_buy_need)
        remaining_cash = deployable_cash
        remaining_gross_cap = max_gross_budget

        for asset_id, desired_val, price in buys_raw:
            scaled_val = quantize_money(desired_val * scale)
            if scaled_val < min_order_value:
                continue
            qty = quantize_quantity(scaled_val / price)
            if qty <= Decimal("0"):
                continue
            gross = quantize_money(qty * price)
            if gross > remaining_gross_cap:
                qty = quantize_quantity(remaining_gross_cap / price)
                if qty <= Decimal("0"):
                    continue
                gross = quantize_money(qty * price)
            fees = compute_fee_from_bps(gross, commission_bps, slippage_bps)
            total_cost = quantize_money(gross + to_decimal(fees))
            if total_cost > remaining_cash:
                max_afford_gross = remaining_cash / (Decimal("1") + fee_rate)
                qty = quantize_quantity(max_afford_gross / price)
                if qty <= Decimal("0"):
                    continue
                gross = quantize_money(qty * price)
                fees = compute_fee_from_bps(gross, commission_bps, slippage_bps)
                total_cost = quantize_money(gross + to_decimal(fees))
            if (
                gross >= min_order_value
                and total_cost <= remaining_cash
                and gross <= remaining_gross_cap + Decimal("0.01")
            ):
                buys.append(
                    ProposedOrderSpec(
                        asset_id=asset_id,
                        side=OrderSide.BUY,
                        quantity=qty,
                        reference_price=price,
                        estimated_value=gross,
                        estimated_fees=fees,
                    )
                )
                remaining_cash = quantize_money(remaining_cash - total_cost)
                remaining_gross_cap = max(Decimal("0"), quantize_money(remaining_gross_cap - gross))

    return sells + buys
