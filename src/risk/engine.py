"""Independent post-trade portfolio risk evaluation engine (TRD Sec. 4.2.7 & 5.5)."""

from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

import numpy as np

from src.core.constants import OrderSide, RiskStatus
from src.core.decimal_math import quantize_money, quantize_quantity, to_decimal
from src.financial.metrics import AssetStatistics, estimate_portfolio_risk_from_weights
from src.financial.rebalancer import ProposedOrderSpec
from src.financial.valuation import compute_portfolio_valuation
from src.persistence.base import utc_now
from src.persistence.models.client_policy import ClientPolicy
from src.persistence.models.risk_compliance import RiskAssessment


@dataclass(frozen=True)
class PostTradeProjection:
    """Simulated post-trade cash, holdings, weights, and turnover."""

    cash_balance: Decimal
    holdings_qty: dict[UUID, Decimal]
    total_value: Decimal
    weights: dict[UUID, Decimal]
    cash_weight: Decimal
    turnover: float
    cash_shortfall: bool
    holdings_shortfall: bool


def project_post_trade_portfolio(
    *,
    cash_balance: Decimal,
    holdings_qty: dict[UUID, Decimal],
    prices: dict[UUID, Decimal],
    trades: list[ProposedOrderSpec],
) -> PostTradeProjection:
    """Deterministically project post-trade cash, holdings, and weights."""
    pre_val = compute_portfolio_valuation(cash_balance, holdings_qty, prices)
    proj_cash = pre_val.cash_balance
    proj_holdings: dict[UUID, Decimal] = {
        aid: quantize_quantity(qty) for aid, qty in holdings_qty.items() if qty > Decimal("0")
    }

    holdings_shortfall = False
    traded_gross = Decimal("0.0000")

    for trade in trades:
        gross = quantize_money(trade.quantity * trade.reference_price)
        traded_gross += gross
        fees = to_decimal(trade.estimated_fees)
        if trade.side == OrderSide.SELL:
            cur_qty = proj_holdings.get(trade.asset_id, Decimal("0"))
            if trade.quantity > cur_qty:
                holdings_shortfall = True
                proj_holdings[trade.asset_id] = Decimal("0")
            else:
                proj_holdings[trade.asset_id] = quantize_quantity(cur_qty - trade.quantity)
            proj_cash = quantize_money(proj_cash + gross - fees)
        else:
            proj_cash = quantize_money(proj_cash - gross - fees)
            cur_qty = proj_holdings.get(trade.asset_id, Decimal("0"))
            proj_holdings[trade.asset_id] = quantize_quantity(cur_qty + trade.quantity)

    if proj_cash < Decimal("0"):
        safe_val = compute_portfolio_valuation(Decimal("0"), proj_holdings, prices)
        return PostTradeProjection(
            cash_balance=proj_cash,
            holdings_qty=proj_holdings,
            total_value=safe_val.total_value,
            weights=safe_val.weights,
            cash_weight=Decimal("0"),
            turnover=float(traded_gross / (Decimal("2") * pre_val.total_value))
            if pre_val.total_value > Decimal("0")
            else 0.0,
            cash_shortfall=True,
            holdings_shortfall=holdings_shortfall,
        )

    post_val = compute_portfolio_valuation(proj_cash, proj_holdings, prices)
    turnover = (
        float(traded_gross / (Decimal("2") * pre_val.total_value))
        if pre_val.total_value > Decimal("0")
        else 0.0
    )
    return PostTradeProjection(
        cash_balance=post_val.cash_balance,
        holdings_qty=proj_holdings,
        total_value=post_val.total_value,
        weights=post_val.weights,
        cash_weight=post_val.cash_weight,
        turnover=turnover,
        cash_shortfall=False,
        holdings_shortfall=holdings_shortfall,
    )


class RiskEngine:
    """Evaluates post-trade risk metrics against client policy thresholds."""

    @staticmethod
    def evaluate_proposal(
        *,
        proposal_id: UUID,
        agent_execution_id: UUID | None,
        policy: ClientPolicy,
        cash_balance: Decimal,
        holdings_qty: dict[UUID, Decimal],
        prices: dict[UUID, Decimal],
        trades: list[ProposedOrderSpec],
        asset_symbols_ordered: list[tuple[UUID, str]],
        stats: AssetStatistics,
        current_drawdown: float = 0.0,
    ) -> tuple[RiskAssessment, PostTradeProjection]:
        """Compute risk metrics on post-trade portfolio and compare to policy ceilings."""
        projection = project_post_trade_portfolio(
            cash_balance=cash_balance,
            holdings_qty=holdings_qty,
            prices=prices,
            trades=trades,
        )

        breaches: list[str] = []
        if projection.cash_shortfall:
            breaches.append(f"Projected post-trade cash is negative ({projection.cash_balance})")
        if projection.holdings_shortfall:
            breaches.append("Proposed SELL quantity exceeds current holdings")

        weight_vec = np.array(
            [
                float(projection.weights.get(aid, Decimal("0")))
                for aid, _sym in asset_symbols_ordered
            ],
            dtype=float,
        )
        non_zero_positions = bool(np.any(weight_vec > 0.0))

        est_vol: float | None = None
        var_95: float | None = None
        es_95: float | None = None
        if non_zero_positions:
            est_vol, var_95, es_95 = estimate_portfolio_risk_from_weights(weight_vec, stats)
            if est_vol is None:
                assessment = RiskAssessment(
                    proposal_id=proposal_id,
                    agent_execution_id=agent_execution_id,
                    portfolio_volatility=None,
                    maximum_drawdown=current_drawdown,
                    value_at_risk=None,
                    expected_shortfall=None,
                    concentration_score=float(np.sum(weight_vec**2)),
                    liquidity_score=float(projection.cash_weight),
                    risk_status=RiskStatus.INSUFFICIENT_DATA.value,
                    risk_details={
                        "reason": "Insufficient historical market observations for risk estimation",
                        "observation_count": stats.observation_count,
                    },
                    created_at=utc_now(),
                )
                return assessment, projection
        else:
            est_vol = 0.0
            var_95 = 0.0
            es_95 = 0.0

        max_single_w = float(np.max(weight_vec)) if len(weight_vec) > 0 else 0.0
        hhi = float(np.sum(weight_vec**2))
        liq_score = float(projection.cash_weight)

        if policy.max_portfolio_volatility is not None and est_vol is not None:
            if est_vol > float(policy.max_portfolio_volatility) + 1e-6:
                breaches.append(
                    f"Projected volatility {est_vol:.4f} exceeds ceiling "
                    f"{float(policy.max_portfolio_volatility):.4f}"
                )

        if policy.max_drawdown is not None and current_drawdown > float(policy.max_drawdown) + 1e-6:
            # Allow de-risking SELL-only trades when drawdown is already elevated
            has_buys = any(t.side == OrderSide.BUY for t in trades)
            if has_buys:
                breaches.append(
                    f"Current drawdown {current_drawdown:.4f} exceeds ceiling "
                    f"{float(policy.max_drawdown):.4f}; risk-increasing buys blocked"
                )

        if max_single_w > float(policy.max_asset_concentration) + 1e-6:
            breaches.append(
                f"Max single-asset weight {max_single_w:.4f} exceeds concentration limit "
                f"{float(policy.max_asset_concentration):.4f}"
            )

        if liq_score + 1e-6 < float(policy.min_liquidity_weight):
            breaches.append(
                f"Projected cash liquidity {liq_score:.4f} below minimum "
                f"{float(policy.min_liquidity_weight):.4f}"
            )

        if policy.max_portfolio_turnover is not None:
            if projection.turnover > float(policy.max_portfolio_turnover) + 1e-6:
                breaches.append(
                    f"Proposed turnover {projection.turnover:.4f} exceeds limit "
                    f"{float(policy.max_portfolio_turnover):.4f}"
                )

        status = RiskStatus.FAIL if breaches else RiskStatus.PASS
        assessment = RiskAssessment(
            proposal_id=proposal_id,
            agent_execution_id=agent_execution_id,
            portfolio_volatility=est_vol,
            maximum_drawdown=current_drawdown,
            value_at_risk=var_95,
            expected_shortfall=es_95,
            concentration_score=hhi,
            liquidity_score=liq_score,
            risk_status=status.value,
            risk_details={
                "breaches": breaches,
                "max_single_weight": max_single_w,
                "turnover": projection.turnover,
                "observation_count": stats.observation_count,
            },
            created_at=utc_now(),
        )
        return assessment, projection
