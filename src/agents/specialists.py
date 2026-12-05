"""Deterministic specialist agent implementations for the portfolio decision DAG."""

from decimal import Decimal
from uuid import UUID

import numpy as np

from src.agents.base import (
    ClientProfileOutput,
    MarketIntelligenceOutput,
    PortfolioAnalystOutput,
    StrategyOutput,
)
from src.core.constants import ProposalType
from src.core.decimal_math import quantize_weight, to_decimal
from src.financial.metrics import AssetStatistics, compute_asset_statistics
from src.financial.valuation import compute_drawdown, compute_portfolio_valuation
from src.persistence.models.account import Account
from src.persistence.models.client_policy import ClientPolicy
from src.persistence.models.market_data import Asset
from src.policies.schemas import EffectiveAssetConstraint
from src.policies.validator import resolve_effective_asset_constraints


def compute_market_intelligence(
    *,
    symbols: list[str],
    price_matrix: np.ndarray,
    market_date_iso: str,
) -> tuple[AssetStatistics, MarketIntelligenceOutput]:
    """Market Intelligence Agent: compute returns, rolling vol, momentum & regime (no lookahead)."""
    stats = compute_asset_statistics(symbols, price_matrix)
    avg_vol = float(np.mean(stats.vol_annual)) if len(stats.vol_annual) > 0 else 0.0

    if avg_vol >= 0.28:
        regime = "STRESS"
    elif avg_vol >= 0.20:
        regime = "ELEVATED_VOL"
    elif avg_vol <= 0.10 and stats.observation_count >= 5:
        regime = "LOW_VOL"
    else:
        regime = "NORMAL"

    signals: dict[str, dict[str, float]] = {}
    for idx, sym in enumerate(symbols):
        col = price_matrix[:, idx]
        ret_20d = (
            float((col[-1] / col[-min(20, len(col))]) - 1.0)
            if len(col) >= 2 and col[-min(20, len(col))] > 0
            else 0.0
        )
        signals[sym] = {
            "last_price": float(col[-1]) if len(col) > 0 else 0.0,
            "mu_annual": float(stats.mu_annual[idx]),
            "vol_annual": float(stats.vol_annual[idx]),
            "momentum_20d": ret_20d,
        }

    out = MarketIntelligenceOutput(
        market_date=market_date_iso,
        lookback_observations=stats.observation_count,
        market_regime=regime,
        average_annual_vol=avg_vol,
        asset_signals=signals,
    )
    return stats, out


def analyze_client_profile(
    *,
    account: Account,
    policy: ClientPolicy,
    assets: list[Asset],
) -> tuple[dict[UUID, EffectiveAssetConstraint], ClientProfileOutput]:
    """Client Profile Agent: translate authoritative policy into structured asset constraints."""
    constraints = resolve_effective_asset_constraints(policy, assets)
    allowed = sorted(c.symbol for c in constraints.values() if c.is_allowed)
    restricted = sorted(c.symbol for c in constraints.values() if not c.is_allowed)

    out = ClientProfileOutput(
        client_id=str(account.client_id),
        account_id=str(account.id),
        policy_id=str(policy.id),
        policy_version=policy.version,
        objective=policy.objective,
        risk_tolerance=policy.risk_tolerance,
        min_liquidity_weight=str(quantize_weight(policy.min_liquidity_weight)),
        max_asset_concentration=str(quantize_weight(policy.max_asset_concentration)),
        allowed_symbols=allowed,
        restricted_symbols=restricted,
    )
    return constraints, out


def analyze_portfolio_state(
    *,
    cash_balance: Decimal,
    holdings_qty: dict[UUID, Decimal],
    prices: dict[UUID, Decimal],
    peak_value: Decimal,
    reference_weights: dict[UUID, Decimal] | None = None,
) -> tuple[dict[UUID, Decimal], float, Decimal, PortfolioAnalystOutput]:
    """Portfolio Analyst Agent: compute valuation, weights, drawdown, and drift."""
    val = compute_portfolio_valuation(cash_balance, holdings_qty, prices)
    eff_peak = max(peak_value, val.total_value)
    drawdown = compute_drawdown(eff_peak, val.total_value)

    max_drift = Decimal("0")
    if reference_weights:
        all_ids = set(val.weights.keys()) | set(reference_weights.keys())
        for aid in all_ids:
            w_cur = val.weights.get(aid, Decimal("0"))
            w_ref = reference_weights.get(aid, Decimal("0"))
            drift = abs(w_cur - w_ref)
            if drift > max_drift:
                max_drift = drift

    out = PortfolioAnalystOutput(
        total_value=str(val.total_value),
        cash_balance=str(val.cash_balance),
        cash_weight=str(val.cash_weight),
        holdings_count=sum(1 for q in holdings_qty.values() if q > Decimal("0")),
        current_drawdown=drawdown,
        max_weight_drift=float(max_drift),
    )
    return val.weights, drawdown, val.total_value, out


def formulate_strategy_decision(
    *,
    policy: ClientPolicy,
    market_intel: MarketIntelligenceOutput,
    portfolio_analysis: PortfolioAnalystOutput,
    holdings_qty: dict[UUID, Decimal],
    constraints: dict[UUID, EffectiveAssetConstraint],
    rebalance_threshold: float,
    cycle_number: int,
) -> StrategyOutput:
    """Strategy Agent: decide INITIAL, REBALANCE, or HOLD with structured rationale."""
    has_holdings = any(q > Decimal("0") for q in holdings_qty.values())
    has_disallowed_holding = any(
        q > Decimal("0") and (aid not in constraints or not constraints[aid].is_allowed)
        for aid, q in holdings_qty.items()
    )
    cash_w = to_decimal(portfolio_analysis.cash_weight)
    min_liq = quantize_weight(policy.min_liquidity_weight)

    if not has_holdings:
        decision = ProposalType.INITIAL.value
        reason = "Account holds 100% cash; deploying initial policy-compliant target allocation."
    elif has_disallowed_holding:
        decision = ProposalType.REBALANCE.value
        reason = "Portfolio holds restricted/untradable asset requiring compliant exit rebalance."
    elif cash_w < min_liq:
        decision = ProposalType.REBALANCE.value
        reason = "Cash weight below policy minimum liquidity floor; rebalancing to restore buffer."
    elif portfolio_analysis.max_weight_drift >= rebalance_threshold:
        decision = ProposalType.REBALANCE.value
        reason = (
            f"Max allocation drift ({portfolio_analysis.max_weight_drift:.4f}) "
            f">= threshold ({rebalance_threshold:.4f})."
        )
    elif cycle_number % 3 == 0:
        decision = ProposalType.REBALANCE.value
        reason = "Scheduled periodic quarterly optimization review."
    else:
        decision = ProposalType.HOLD.value
        reason = "Portfolio remains within drift and policy boundaries; holding positions."

    rationale = {
        "market_inputs": {
            "market_date": market_intel.market_date,
            "regime": market_intel.market_regime,
            "average_annual_vol": market_intel.average_annual_vol,
        },
        "portfolio_state": {
            "total_value": portfolio_analysis.total_value,
            "cash_weight": portfolio_analysis.cash_weight,
            "current_drawdown": portfolio_analysis.current_drawdown,
            "max_weight_drift": portfolio_analysis.max_weight_drift,
        },
        "risk_considerations": {
            "objective": policy.objective,
            "risk_tolerance": policy.risk_tolerance,
            "max_volatility": str(policy.max_portfolio_volatility),
            "max_drawdown": str(policy.max_drawdown),
        },
        "strategy_assumptions": {
            "model": "Constrained Mean-Variance Optimization (SLSQP)",
            "note": (
                "Analytical rationale reflects quantitative inputs, "
                "not guaranteed future returns."
            ),
        },
    }
    return StrategyOutput(
        decision=decision,
        reason=reason,
        market_regime=market_intel.market_regime,
        max_weight_drift=portfolio_analysis.max_weight_drift,
        rationale=rationale,
    )
