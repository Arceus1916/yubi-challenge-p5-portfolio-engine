"""Constrained Mean-Variance Portfolio Optimizer (SciPy SLSQP) with deterministic fallback.

Objective (TRD Sec. 5.4):
Minimize: w^T Sigma w - lambda * (mu^T w)
Subject to:
- Per-asset effective bounds [min_w_i, max_w_i] (restricted assets fixed at 0)
- Asset-class bounds [class_min_c, class_max_c]
- Total investable allocation sum_i w_i <= 1 - min_liquidity_weight
- Long-only w_i >= 0
"""

from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

import numpy as np
from scipy.optimize import minimize

from src.core.constants import AssetClass, InvestmentObjective, PermissionType, RiskTolerance
from src.core.decimal_math import float_weights_to_decimal, quantize_weight, to_decimal
from src.financial.metrics import AssetStatistics
from src.persistence.models.client_policy import ClientPolicy
from src.policies.schemas import EffectiveAssetConstraint

_LAMBDA_BY_RISK: dict[RiskTolerance, float] = {
    RiskTolerance.CONSERVATIVE: 0.25,
    RiskTolerance.MODERATE: 0.65,
    RiskTolerance.AGGRESSIVE: 1.25,
}


@dataclass(frozen=True)
class ClassRuleSnapshot:
    """Thread-safe immutable snapshot of an asset-class rule."""

    asset_class: str
    permission: str
    min_weight: Decimal
    max_weight: Decimal


@dataclass(frozen=True)
class OptimizationPolicySnapshot:
    """Thread-safe immutable snapshot of ClientPolicy fields needed by MVO."""

    risk_tolerance: str
    objective: str
    min_liquidity_weight: Decimal
    max_portfolio_volatility: Decimal | None
    class_rules: tuple[ClassRuleSnapshot, ...]


def snapshot_policy_for_optimization(policy: ClientPolicy) -> OptimizationPolicySnapshot:
    """Materialize immutable policy data before dispatching compute to worker threads."""
    return OptimizationPolicySnapshot(
        risk_tolerance=policy.risk_tolerance,
        objective=policy.objective,
        min_liquidity_weight=to_decimal(policy.min_liquidity_weight),
        max_portfolio_volatility=(
            to_decimal(policy.max_portfolio_volatility)
            if policy.max_portfolio_volatility is not None
            else None
        ),
        class_rules=tuple(
            ClassRuleSnapshot(
                asset_class=cr.asset_class,
                permission=cr.permission,
                min_weight=to_decimal(cr.min_weight),
                max_weight=to_decimal(cr.max_weight),
            )
            for cr in policy.class_rules
        ),
    )


@dataclass(frozen=True)
class OptimizationResult:
    """Structured portfolio optimization result converted cleanly to Decimal weights."""

    target_weights: dict[UUID, Decimal]
    expected_return: float
    expected_volatility: float
    objective_value: float
    solver_status: str
    constraint_residual: float
    fallback_used: bool
    reason: str


def _risk_aversion_lambda(policy: ClientPolicy | OptimizationPolicySnapshot) -> float:
    base = _LAMBDA_BY_RISK.get(RiskTolerance(policy.risk_tolerance), 0.65)
    obj = InvestmentObjective(policy.objective)
    if obj == InvestmentObjective.PRESERVATION:
        return base * 0.6
    if obj == InvestmentObjective.INCOME:
        return base * 0.8
    if obj == InvestmentObjective.GROWTH:
        return base * 1.2
    return base


def _class_limits_map(
    policy: ClientPolicy | OptimizationPolicySnapshot,
) -> dict[AssetClass, tuple[Decimal, Decimal]]:
    limits: dict[AssetClass, tuple[Decimal, Decimal]] = {}
    for cr in policy.class_rules:
        cls = AssetClass(cr.asset_class)
        if cr.permission == PermissionType.RESTRICTED.value:
            limits[cls] = (Decimal("0"), Decimal("0"))
        else:
            limits[cls] = (quantize_weight(cr.min_weight), quantize_weight(cr.max_weight))
    return limits


def _enforce_decimal_bounds(
    raw_weights: dict[UUID, Decimal],
    constraints: dict[UUID, EffectiveAssetConstraint],
    max_investable: Decimal,
    class_limits: dict[AssetClass, tuple[Decimal, Decimal]] | None = None,
) -> dict[UUID, Decimal]:
    """Clamp per-asset, per-class, and total investable Decimal weights strictly within bounds."""
    bounded: dict[UUID, Decimal] = {}
    for asset_id, c in constraints.items():
        if not c.is_allowed:
            bounded[asset_id] = Decimal("0.0000000000")
            continue
        w = raw_weights.get(asset_id, Decimal("0"))
        w = max(c.min_weight, min(c.max_weight, w))
        bounded[asset_id] = quantize_weight(w)

    # Enforce asset-class upper limits first
    if class_limits:
        for cls, (c_min, c_max) in class_limits.items():
            cls_ids = [
                aid
                for aid, c in constraints.items()
                if c.asset_class == cls and c.is_allowed
            ]
            if not cls_ids:
                continue
            cls_sum = sum((bounded[aid] for aid in cls_ids), Decimal("0"))
            if cls_sum > c_max:
                cls_min_sum = sum((constraints[aid].min_weight for aid in cls_ids), Decimal("0"))
                flex = cls_sum - cls_min_sum
                target_flex = max(Decimal("0"), c_max - cls_min_sum)
                if flex > Decimal("0"):
                    scale = target_flex / flex
                    for aid in cls_ids:
                        lo = constraints[aid].min_weight
                        if bounded[aid] > lo:
                            adj = lo + (bounded[aid] - lo) * scale
                            bounded[aid] = quantize_weight(max(lo, adj))
                # Trim rounding dust if still above c_max
                cls_sum = sum((bounded[aid] for aid in cls_ids), Decimal("0"))
                if cls_sum > c_max:
                    excess = cls_sum - c_max
                    for aid in sorted(cls_ids, key=lambda x: bounded[x], reverse=True):
                        reducible = bounded[aid] - constraints[aid].min_weight
                        if reducible > Decimal("0"):
                            cut = min(reducible, excess)
                            bounded[aid] = quantize_weight(bounded[aid] - cut)
                            excess -= cut
                            if excess <= Decimal("0"):
                                break
            elif cls_sum < c_min:
                # Top up to c_min using available asset headroom
                deficit = c_min - cls_sum
                for aid in cls_ids:
                    headroom = constraints[aid].max_weight - bounded[aid]
                    if headroom > Decimal("0") and deficit > Decimal("0"):
                        add = min(headroom, deficit)
                        bounded[aid] = quantize_weight(bounded[aid] + add)
                        deficit -= add

    # Enforce portfolio investable ceiling (1 - min_liquidity_weight)
    total = sum(bounded.values(), Decimal("0"))
    if total > max_investable and total > Decimal("0"):
        min_sum = sum(
            (c.min_weight for c in constraints.values() if c.is_allowed), Decimal("0")
        )
        flexible_total = total - min_sum
        allowed_flexible = max(Decimal("0"), max_investable - min_sum)
        if flexible_total > Decimal("0"):
            scale = allowed_flexible / flexible_total
            for asset_id, c in constraints.items():
                if c.is_allowed and bounded[asset_id] > c.min_weight:
                    adj = c.min_weight + (bounded[asset_id] - c.min_weight) * scale
                    bounded[asset_id] = quantize_weight(max(c.min_weight, min(c.max_weight, adj)))

    total = sum(bounded.values(), Decimal("0"))
    if total > max_investable:
        excess = total - max_investable
        for asset_id in sorted(bounded.keys(), key=lambda aid: bounded[aid], reverse=True):
            c = constraints[asset_id]
            reducible = bounded[asset_id] - c.min_weight
            if reducible > Decimal("0"):
                cut = min(reducible, excess)
                bounded[asset_id] = quantize_weight(bounded[asset_id] - cut)
                excess -= cut
                if excess <= Decimal("0"):
                    break
    return bounded


def _equal_weight_fallback(
    constraints: dict[UUID, EffectiveAssetConstraint],
    max_investable: Decimal,
    class_limits: dict[AssetClass, tuple[Decimal, Decimal]] | None = None,
) -> dict[UUID, Decimal]:
    """Deterministic feasible equal-weight allocation honoring asset AND class bounds."""
    weights: dict[UUID, Decimal] = {}
    allowed_ids = [aid for aid, c in constraints.items() if c.is_allowed]
    for aid, c in constraints.items():
        weights[aid] = c.min_weight if c.is_allowed else Decimal("0.0000000000")

    class_limits = class_limits or {}

    def _class_sum(cls: AssetClass) -> Decimal:
        return sum(
            (weights[aid] for aid in allowed_ids if constraints[aid].asset_class == cls),
            Decimal("0"),
        )

    # 1. Satisfy asset-class minimum weights first
    for cls, (c_min, _c_max) in class_limits.items():
        cls_ids = [aid for aid in allowed_ids if constraints[aid].asset_class == cls]
        deficit = c_min - _class_sum(cls)
        if cls_ids and deficit > Decimal("0"):
            for _ in range(3):
                growable = [aid for aid in cls_ids if weights[aid] < constraints[aid].max_weight]
                if not growable or deficit <= Decimal("0"):
                    break
                slice_w = deficit / Decimal(len(growable))
                for aid in growable:
                    headroom = constraints[aid].max_weight - weights[aid]
                    delta = min(headroom, slice_w, deficit)
                    weights[aid] = quantize_weight(weights[aid] + delta)
                    deficit = max(Decimal("0"), c_min - _class_sum(cls))

    # 2. Distribute remaining investable capacity respecting BOTH asset and class max_weight
    remaining = max(Decimal("0"), max_investable - sum(weights.values(), Decimal("0")))
    if allowed_ids and remaining > Decimal("0"):
        for _ in range(5):
            growable: list[UUID] = []
            for aid in allowed_ids:
                c = constraints[aid]
                asset_room = c.max_weight - weights[aid]
                cls_max = (
                    class_limits[c.asset_class][1]
                    if c.asset_class in class_limits
                    else Decimal("1")
                )
                cls_room = cls_max - _class_sum(c.asset_class)
                if min(asset_room, cls_room) > Decimal("0.0000000001"):
                    growable.append(aid)

            if not growable or remaining <= Decimal("0"):
                break
            slice_w = remaining / Decimal(len(growable))
            added = Decimal("0")
            for aid in growable:
                c = constraints[aid]
                asset_room = c.max_weight - weights[aid]
                cls_max = (
                    class_limits[c.asset_class][1]
                    if c.asset_class in class_limits
                    else Decimal("1")
                )
                cls_room = max(Decimal("0"), cls_max - _class_sum(c.asset_class))
                delta = min(asset_room, cls_room, slice_w, remaining)
                if delta > Decimal("0"):
                    weights[aid] = quantize_weight(weights[aid] + delta)
                    added += delta
                    rem_val = max_investable - sum(weights.values(), Decimal("0"))
                    remaining = max(Decimal("0"), rem_val)
            if added <= Decimal("0.0000000001"):
                break

    return _enforce_decimal_bounds(weights, constraints, max_investable, class_limits)


def optimize_portfolio_mvo(
    *,
    asset_ids: list[UUID],
    constraints: dict[UUID, EffectiveAssetConstraint],
    policy: ClientPolicy | OptimizationPolicySnapshot,
    stats: AssetStatistics,
    current_weights: dict[UUID, Decimal] | None = None,
) -> OptimizationResult:
    """Run constrained mean-variance optimization with safe deterministic fallback."""
    max_investable = max(
        Decimal("0"), Decimal("1") - quantize_weight(policy.min_liquidity_weight)
    )
    max_inv_float = float(max_investable)
    class_limits = _class_limits_map(policy)

    if stats.observation_count < 5 or len(asset_ids) == 0:
        fallback_w = _equal_weight_fallback(constraints, max_investable, class_limits)
        return OptimizationResult(
            target_weights=fallback_w,
            expected_return=0.0,
            expected_volatility=0.0,
            objective_value=0.0,
            solver_status="FALLBACK_INSUFFICIENT_HISTORY",
            constraint_residual=0.0,
            fallback_used=True,
            reason="Insufficient historical observations for covariance estimation; "
            "applied feasible equal-weight bounds fallback.",
        )

    bounds: list[tuple[float, float]] = []
    min_sum = 0.0
    for aid in asset_ids:
        c = constraints[aid]
        if not c.is_allowed:
            bounds.append((0.0, 0.0))
        else:
            lo = float(c.min_weight)
            hi = max(lo, float(c.max_weight))
            bounds.append((lo, hi))
            min_sum += lo

    eq_w = _equal_weight_fallback(constraints, max_investable, class_limits)
    x0 = np.array([float(eq_w[aid]) for aid in asset_ids], dtype=float)

    lam = _risk_aversion_lambda(policy)
    mu = stats.mu_annual
    sigma = stats.cov_annual

    def objective_fn(w: np.ndarray) -> float:
        return float(w @ sigma @ w - lam * (mu @ w))

    def objective_jac(w: np.ndarray) -> np.ndarray:
        return 2.0 * (sigma @ w) - lam * mu

    n_assets = len(asset_ids)
    ones_pos = np.ones(n_assets, dtype=float)
    ones_neg = -ones_pos

    scipy_constraints: list[dict] = [
        {
            "type": "ineq",
            "fun": lambda w, m=max_inv_float: m - float(np.sum(w)),
            "jac": lambda _w, g=ones_neg: g,
        },
        {
            "type": "ineq",
            "fun": lambda w, lo=min_sum: float(np.sum(w)) - lo,
            "jac": lambda _w, g=ones_pos: g,
        },
    ]

    for cr in policy.class_rules:
        cls = AssetClass(cr.asset_class)
        idxs = [
            i
            for i, aid in enumerate(asset_ids)
            if constraints[aid].asset_class == cls and constraints[aid].is_allowed
        ]
        c_min = float(to_decimal(cr.min_weight))
        c_max = float(to_decimal(cr.max_weight))
        if idxs:
            mask_pos = np.zeros(n_assets, dtype=float)
            mask_pos[idxs] = 1.0
            mask_neg = -mask_pos
            if c_min > 0.0:
                scipy_constraints.append(
                    {
                        "type": "ineq",
                        "fun": lambda w, ii=idxs, lo=c_min: float(np.sum(w[ii])) - lo,
                        "jac": lambda _w, g=mask_pos: g,
                    }
                )
            if c_max < 1.0:
                scipy_constraints.append(
                    {
                        "type": "ineq",
                        "fun": lambda w, ii=idxs, hi=c_max: hi - float(np.sum(w[ii])),
                        "jac": lambda _w, g=mask_neg: g,
                    }
                )

    if policy.max_portfolio_volatility is not None:
        max_var = (float(to_decimal(policy.max_portfolio_volatility)) ** 2) * 0.95
        scipy_constraints.append(
            {
                "type": "ineq",
                "fun": lambda w, s=sigma, mv=max_var: mv - float(w @ s @ w),
                "jac": lambda w, s=sigma: -2.0 * (s @ w),
            }
        )

    res = minimize(
        objective_fn,
        x0,
        method="SLSQP",
        jac=objective_jac,
        bounds=bounds,
        constraints=scipy_constraints,
        options={"maxiter": 200, "ftol": 1e-9, "disp": False},
    )

    if not res.success or np.any(np.isnan(res.x)):
        safe_w = (
            _enforce_decimal_bounds(current_weights, constraints, max_investable, class_limits)
            if current_weights
            else eq_w
        )
        return OptimizationResult(
            target_weights=safe_w,
            expected_return=0.0,
            expected_volatility=0.0,
            objective_value=0.0,
            solver_status=f"FALLBACK_SOLVER_FAILED:{res.message}",
            constraint_residual=float("inf"),
            fallback_used=True,
            reason="SLSQP solver did not converge; reverted to feasible safe allocation.",
        )

    w_sol = np.clip(res.x, [b[0] for b in bounds], [b[1] for b in bounds])
    residual = max(0.0, float(np.sum(w_sol)) - max_inv_float)
    for c_def in scipy_constraints:
        val = float(c_def["fun"](w_sol))
        if val < 0.0:
            residual = max(residual, -val)

    if residual > 1e-4:
        return OptimizationResult(
            target_weights=eq_w,
            expected_return=0.0,
            expected_volatility=0.0,
            objective_value=0.0,
            solver_status="FALLBACK_RESIDUAL_EXCEEDED",
            constraint_residual=residual,
            fallback_used=True,
            reason=(
                f"Constraint residual {residual:.6f} exceeded tolerance; "
                "used equal-weight bounds."
            ),
        )

    sym_to_id = {constraints[aid].symbol: aid for aid in asset_ids}
    float_dict = {constraints[aid].symbol: float(w_sol[i]) for i, aid in enumerate(asset_ids)}
    dec_by_sym = float_weights_to_decimal(float_dict)
    raw_dec = {sym_to_id[sym]: dec_w for sym, dec_w in dec_by_sym.items()}
    final_weights = _enforce_decimal_bounds(raw_dec, constraints, max_investable, class_limits)

    exp_ret = float(mu @ w_sol)
    exp_vol = float(np.sqrt(max(0.0, float(w_sol @ sigma @ w_sol))))
    return OptimizationResult(
        target_weights=final_weights,
        expected_return=exp_ret,
        expected_volatility=exp_vol,
        objective_value=float(res.fun),
        solver_status="OPTIMAL",
        constraint_residual=residual,
        fallback_used=False,
        reason="Constrained mean-variance optimization converged within tolerance.",
    )
