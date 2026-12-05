"""Deterministic, non-bypassable compliance validation engine (TRD Sec. 7 & INV-02..06,11).

Two mandatory validation stages:
1. PROPOSAL validation: Validates strategy proposal + risk assessment + full post-trade portfolio.
2. PRE_EXECUTION validation: Revalidates inside the atomic execution transaction against the
   live locked account state & version, policy version, exact approved ProposedTrade set, and
   non-expired approval hash.
"""

import hashlib
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.core.constants import (
    ALLOWED_PROPOSAL_TRANSITIONS,
    AccountStatus,
    ActorType,
    AssetClass,
    ClientStatus,
    ComplianceDecision,
    OrderSide,
    PermissionType,
    ProposalStatus,
    ProposalType,
    RiskStatus,
    ValidationStage,
)
from src.core.decimal_math import (
    compute_fee_from_bps,
    quantize_money,
    quantize_price,
    quantize_quantity,
    to_decimal,
)
from src.core.exceptions import InvalidStateTransitionError
from src.financial.rebalancer import ProposedOrderSpec
from src.persistence.base import utc_now
from src.persistence.models.account import Account
from src.persistence.models.audit_performance import AuditEvent
from src.persistence.models.client import Client
from src.persistence.models.client_policy import ClientPolicy
from src.persistence.models.market_data import Asset
from src.persistence.models.proposal import ProposedTrade, TradeProposal
from src.persistence.models.risk_compliance import ComplianceCheck, RiskAssessment
from src.policies.validator import resolve_effective_asset_constraints
from src.risk.engine import project_post_trade_portfolio

_WEIGHT_EPS = Decimal("0.0001")


@dataclass(frozen=True)
class ComplianceOutcome:
    """Structured result of deterministic compliance evaluation."""

    approved: bool
    check: ComplianceCheck
    violations: list[dict]


def _compute_validation_hash(
    *,
    proposal_id: UUID,
    account_id: UUID,
    policy_id: UUID,
    account_version: int,
    stage: ValidationStage,
    trades: list[ProposedOrderSpec],
) -> str:
    canonical_trades = "|".join(
        f"{t.asset_id}:{t.side.value}:{quantize_quantity(t.quantity)}:"
        f"{quantize_price(t.reference_price)}"
        for t in sorted(
            trades,
            key=lambda x: (str(x.asset_id), x.side.value, str(quantize_quantity(x.quantity))),
        )
    )
    raw = (
        f"{proposal_id}:{account_id}:{policy_id}:{account_version}:{stage.value}:{canonical_trades}"
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _evaluate_rules(
    *,
    account: Account,
    owner_client: Client | None,
    policy: ClientPolicy,
    risk_assessment: RiskAssessment | None,
    cash_balance: Decimal,
    holdings_qty: dict[UUID, Decimal],
    prices: dict[UUID, Decimal],
    assets_by_id: dict[UUID, Asset],
    trades: list[ProposedOrderSpec],
) -> tuple[int, list[dict]]:
    """Evaluate all deterministic compliance rules against current & post-trade portfolio."""
    violations: list[dict] = []
    rules_evaluated = 0

    # 1. Account & client eligibility
    rules_evaluated += 1
    if owner_client is None or owner_client.status != ClientStatus.ACTIVE.value:
        violations.append(
            {"rule_id": "CLIENT_ACTIVE", "reason": "Owning client is missing or inactive"}
        )
    if account.status != AccountStatus.ACTIVE.value:
        violations.append(
            {"rule_id": "ACCOUNT_ACTIVE", "reason": f"Account status is {account.status}"}
        )

    # 2. Policy ownership check
    rules_evaluated += 1
    if policy.client_id != account.client_id:
        violations.append(
            {
                "rule_id": "POLICY_OWNERSHIP",
                "reason": "Policy does not belong to owning client (isolation breach)",
            }
        )

    # 3. Risk assessment gate
    rules_evaluated += 1
    if risk_assessment is None or risk_assessment.risk_status != RiskStatus.PASS.value:
        status_str = risk_assessment.risk_status if risk_assessment else "MISSING"
        violations.append(
            {
                "rule_id": "RISK_ASSESSMENT_PASS",
                "reason": f"Risk assessment status is {status_str}; PASS required",
            }
        )

    # 4. Per-trade asset eligibility, suitability, and quantity checks
    constraints = resolve_effective_asset_constraints(policy, list(assets_by_id.values()))
    for t in trades:
        rules_evaluated += 1
        asset = assets_by_id.get(t.asset_id)
        if asset is None:
            violations.append(
                {"rule_id": "ASSET_EXISTS", "reason": f"Unknown asset {t.asset_id}"}
            )
            continue
        if t.quantity <= Decimal("0") or t.reference_price <= Decimal("0"):
            violations.append(
                {
                    "rule_id": "VALID_ORDER_PARAMS",
                    "reason": f"Invalid quantity/price for {asset.symbol}",
                }
            )
        constraint = constraints.get(t.asset_id)
        if t.side == OrderSide.BUY and (constraint is None or not constraint.is_allowed):
            reason = constraint.restriction_reason if constraint else "UNIVERSE_EXCLUDED"
            violations.append(
                {
                    "rule_id": "PERMITTED_ASSET_UNIVERSE",
                    "reason": f"Asset {asset.symbol} is restricted/untradable ({reason})",
                    "asset_symbol": asset.symbol,
                }
            )
        if t.side == OrderSide.SELL:
            held = quantize_quantity(holdings_qty.get(t.asset_id, Decimal("0")))
            if t.quantity > held:
                violations.append(
                    {
                        "rule_id": "ASSET_AVAILABILITY",
                        "reason": (
                            f"Sell quantity {t.quantity} exceeds held {held} for {asset.symbol}"
                        ),
                    }
                )

    # 5. Complete post-trade portfolio checks
    projection = project_post_trade_portfolio(
        cash_balance=cash_balance,
        holdings_qty=holdings_qty,
        prices=prices,
        trades=trades,
    )

    rules_evaluated += 1
    if projection.cash_shortfall:
        violations.append(
            {
                "rule_id": "BUYING_POWER",
                "reason": (
                    f"Insufficient buying power: post-trade cash {projection.cash_balance} < 0"
                ),
            }
        )

    rules_evaluated += 1
    min_liq = to_decimal(policy.min_liquidity_weight)
    if projection.total_value > Decimal("0") and projection.cash_weight + _WEIGHT_EPS < min_liq:
        violations.append(
            {
                "rule_id": "MIN_LIQUIDITY",
                "reason": (
                    f"Post-trade cash weight {projection.cash_weight:.6f} < "
                    f"min_liquidity_weight {min_liq:.6f}"
                ),
            }
        )

    # 6. Concentration & per-asset allocation boundaries
    max_conc = to_decimal(policy.max_asset_concentration)
    for aid, post_w in projection.weights.items():
        rules_evaluated += 1
        c = constraints.get(aid)
        if post_w > max_conc + _WEIGHT_EPS:
            sym = c.symbol if c else str(aid)
            violations.append(
                {
                    "rule_id": "MAX_ASSET_CONCENTRATION",
                    "reason": f"Post-trade weight of {sym} ({post_w:.6f}) > limit {max_conc:.6f}",
                }
            )
        if c is not None and c.is_allowed and post_w > c.max_weight + _WEIGHT_EPS:
            violations.append(
                {
                    "rule_id": "ASSET_MAX_WEIGHT",
                    "reason": (
                        f"Post-trade weight of {c.symbol} ({post_w:.6f}) > "
                        f"asset limit {c.max_weight:.6f}"
                    ),
                }
            )
        if c is not None and not c.is_allowed and post_w > _WEIGHT_EPS:
            bought_restricted = any(
                t.asset_id == aid and t.side == OrderSide.BUY for t in trades
            )
            if bought_restricted:
                violations.append(
                    {
                        "rule_id": "RESTRICTED_ASSET_HOLDING",
                        "reason": f"Restricted asset {c.symbol} purchased",
                    }
                )

    # 7. Asset-class boundaries
    class_weights: dict[AssetClass, Decimal] = {}
    for aid, post_w in projection.weights.items():
        asset = assets_by_id.get(aid)
        if asset is not None:
            cls = AssetClass(asset.asset_class)
            class_weights[cls] = class_weights.get(cls, Decimal("0")) + post_w

    for cr in policy.class_rules:
        rules_evaluated += 1
        cls = AssetClass(cr.asset_class)
        cw = class_weights.get(cls, Decimal("0"))
        if cr.permission == PermissionType.RESTRICTED.value and cw > _WEIGHT_EPS:
            bought_cls = any(
                assets_by_id.get(t.asset_id) is not None
                and AssetClass(assets_by_id[t.asset_id].asset_class) == cls
                and t.side == OrderSide.BUY
                for t in trades
            )
            if bought_cls:
                violations.append(
                    {
                        "rule_id": "RESTRICTED_ASSET_CLASS",
                        "reason": f"Restricted asset class {cls.value} has post-trade exposure",
                    }
                )
        if cw > to_decimal(cr.max_weight) + _WEIGHT_EPS:
            violations.append(
                {
                    "rule_id": "CLASS_MAX_WEIGHT",
                    "reason": (
                        f"Post-trade class {cls.value} weight {cw:.6f} > "
                        f"max {to_decimal(cr.max_weight):.6f}"
                    ),
                }
            )

    # 8. Turnover limit
    if policy.max_portfolio_turnover is not None:
        rules_evaluated += 1
        max_turn = to_decimal(policy.max_portfolio_turnover)
        if Decimal(str(projection.turnover)) > max_turn + _WEIGHT_EPS:
            violations.append(
                {
                    "rule_id": "MAX_PORTFOLIO_TURNOVER",
                    "reason": (
                        f"Turnover {projection.turnover:.6f} > limit {max_turn:.6f}"
                    ),
                }
            )

    return rules_evaluated, violations


class ComplianceEngine:
    """Deterministic, non-bypassable compliance gate."""

    @staticmethod
    def validate_proposal(
        db: Session,
        *,
        proposal: TradeProposal,
        account: Account,
        owner_client: Client | None,
        policy: ClientPolicy,
        risk_assessment: RiskAssessment | None,
        account_version: int,
        cash_balance: Decimal,
        holdings_qty: dict[UUID, Decimal],
        prices: dict[UUID, Decimal],
        assets_by_id: dict[UUID, Asset],
        trades: list[ProposedOrderSpec],
        ttl_seconds: int = 3600,
        correlation_id: UUID | None = None,
    ) -> ComplianceOutcome:
        """Stage 1: Deterministically validate a proposal and persist immutable ComplianceCheck."""
        current_status = ProposalStatus(proposal.status)
        if current_status != ProposalStatus.GENERATED:
            raise InvalidStateTransitionError(
                f"Proposal {proposal.id} is in {current_status.value} state and cannot be validated"
            )

        rules_evaluated, violations = _evaluate_rules(
            account=account,
            owner_client=owner_client,
            policy=policy,
            risk_assessment=risk_assessment,
            cash_balance=cash_balance,
            holdings_qty=holdings_qty,
            prices=prices,
            assets_by_id=assets_by_id,
            trades=trades,
        )

        # Verify proposal ownership matches account & policy
        if proposal.account_id != account.id:
            violations.append(
                {
                    "rule_id": "PROPOSAL_ACCOUNT_OWNERSHIP",
                    "reason": "Proposal account_id does not match target account",
                }
            )
        if proposal.policy_id != policy.id:
            violations.append(
                {
                    "rule_id": "PROPOSAL_POLICY_MATCH",
                    "reason": "Proposal policy_id does not match validated policy",
                }
            )

        now = utc_now()
        approved = len(violations) == 0
        decision = (
            ComplianceDecision.APPROVED.value if approved else ComplianceDecision.REJECTED.value
        )
        v_hash = _compute_validation_hash(
            proposal_id=proposal.id,
            account_id=account.id,
            policy_id=policy.id,
            account_version=account_version,
            stage=ValidationStage.PROPOSAL,
            trades=trades,
        )

        check = ComplianceCheck(
            proposal_id=proposal.id,
            account_id=account.id,
            policy_id=policy.id,
            order_id=None,
            simulation_order_id=None,
            validation_stage=ValidationStage.PROPOSAL.value,
            account_version=account_version,
            decision=decision,
            rules_evaluated=rules_evaluated,
            violations=violations,
            validation_hash=v_hash,
            authorization_expires_at=(now + timedelta(seconds=ttl_seconds)) if approved else None,
            created_at=now,
        )
        db.add(check)

        target_status = (
            ProposalStatus.APPROVED if approved else ProposalStatus.COMPLIANCE_REJECTED
        )
        if target_status not in ALLOWED_PROPOSAL_TRANSITIONS[current_status]:
            raise InvalidStateTransitionError(
                f"Invalid proposal transition: {current_status.value} -> {target_status.value}"
            )
        proposal.status = target_status.value

        db.add(
            AuditEvent(
                simulation_id=proposal.simulation_id,
                cycle_id=proposal.cycle_id,
                account_id=account.id,
                actor_type=ActorType.SYSTEM.value,
                event_type="COMPLIANCE_APPROVED" if approved else "COMPLIANCE_REJECTED",
                entity_type="trade_proposal",
                entity_id=proposal.id,
                event_data={
                    "policy_id": str(policy.id),
                    "policy_version": policy.version,
                    "account_version": account_version,
                    "rules_evaluated": rules_evaluated,
                    "violations": violations,
                },
                correlation_id=correlation_id or uuid4(),
                occurred_at=now,
            )
        )
        db.flush()
        return ComplianceOutcome(approved=approved, check=check, violations=violations)

    @staticmethod
    def authorize_pre_execution(
        db: Session,
        *,
        proposal: TradeProposal,
        simulation_id: UUID | None = None,
        account: Account,
        owner_client: Client | None,
        policy: ClientPolicy,
        current_account_version: int,
        cash_balance: Decimal,
        holdings_qty: dict[UUID, Decimal],
        prices: dict[UUID, Decimal],
        assets_by_id: dict[UUID, Asset],
        order_spec: ProposedOrderSpec,
        proposed_trade_id: UUID | None = None,
        order_id: UUID | None = None,
        simulation_order_id: UUID | None = None,
        expected_approval_version: int | None = None,
        commission_bps: int = 5,
        slippage_bps: int = 5,
        remaining_batch_specs: list[ProposedOrderSpec] | None = None,
    ) -> ComplianceOutcome:
        """Stage 2: Mandatory pre-execution check bound to live state & approved ProposedTrade."""
        now = utc_now()
        violations: list[dict] = []
        rules_evaluated = 0
        expired_flag = False

        # 1. Verify cross-account, cross-simulation, and proposal status/expiration
        rules_evaluated += 1
        if proposal.account_id != account.id:
            violations.append(
                {
                    "rule_id": "CLIENT_ISOLATION_PROPOSAL",
                    "reason": "Proposal does not belong to target account",
                }
            )
        if simulation_id is not None and proposal.simulation_id != simulation_id:
            violations.append(
                {
                    "rule_id": "SIMULATION_ISOLATION_PROPOSAL",
                    "reason": "Proposal does not belong to target simulation",
                }
            )
        if proposal.proposal_type == ProposalType.HOLD.value:
            violations.append(
                {
                    "rule_id": "HOLD_PROPOSAL_NO_TRADES",
                    "reason": "HOLD proposal cannot authorize trade execution",
                }
            )
        if proposal.status != ProposalStatus.APPROVED.value:
            violations.append(
                {
                    "rule_id": "PROPOSAL_APPROVED",
                    "reason": f"Proposal status is {proposal.status}, not APPROVED",
                }
            )
        if proposal.expires_at is not None:
            exp = proposal.expires_at
            exp_utc = exp if exp.tzinfo is not None else exp.replace(tzinfo=now.tzinfo)
            if exp_utc <= now:
                expired_flag = True
                violations.append(
                    {"rule_id": "PROPOSAL_NOT_EXPIRED", "reason": "Proposal has expired"}
                )

        # 2. Verify order matches an approved ProposedTrade on this proposal (no substitution!)
        rules_evaluated += 1
        proposal_trades = list(
            db.scalars(
                select(ProposedTrade).where(ProposedTrade.proposal_id == proposal.id)
            ).all()
        )
        if not proposal_trades:
            violations.append(
                {
                    "rule_id": "APPROVED_PROPOSED_TRADE_EXISTS",
                    "reason": "Proposal contains no approved ProposedTrade items",
                }
            )
        else:
            matched_pt: ProposedTrade | None = None
            if proposed_trade_id is not None:
                matched_pt = next(
                    (pt for pt in proposal_trades if pt.id == proposed_trade_id), None
                )
            else:
                matched_pt = next(
                    (
                        pt
                        for pt in proposal_trades
                        if pt.asset_id == order_spec.asset_id
                        and pt.side == order_spec.side.value
                        and quantize_quantity(pt.quantity) == quantize_quantity(order_spec.quantity)
                    ),
                    None,
                )

            if matched_pt is None:
                violations.append(
                    {
                        "rule_id": "PROPOSED_TRADE_MATCH",
                        "reason": "Order does not match any approved ProposedTrade on proposal",
                    }
                )
            elif (
                matched_pt.asset_id != order_spec.asset_id
                or matched_pt.side != order_spec.side.value
                or quantize_quantity(matched_pt.quantity) != quantize_quantity(order_spec.quantity)
            ):
                violations.append(
                    {
                        "rule_id": "PROPOSED_TRADE_INTEGRITY",
                        "reason": "Order parameters diverge from approved ProposedTrade",
                    }
                )

        # 3. Verify valid PROPOSAL-stage ComplianceCheck, account_id, policy, version, and hash
        rules_evaluated += 1
        prior_check = db.scalar(
            select(ComplianceCheck)
            .where(
                ComplianceCheck.proposal_id == proposal.id,
                ComplianceCheck.validation_stage == ValidationStage.PROPOSAL.value,
            )
            .order_by(ComplianceCheck.created_at.desc())
        )
        if prior_check is None or prior_check.decision != ComplianceDecision.APPROVED.value:
            violations.append(
                {
                    "rule_id": "PRIOR_COMPLIANCE_APPROVAL",
                    "reason": "Missing APPROVED proposal-stage compliance authorization",
                }
            )
        else:
            if prior_check.account_id != account.id:
                violations.append(
                    {
                        "rule_id": "CLIENT_ISOLATION_CHECK",
                        "reason": "ComplianceCheck account_id does not match target account",
                    }
                )
            if prior_check.policy_id != policy.id:
                violations.append(
                    {
                        "rule_id": "POLICY_VERSION_MATCH",
                        "reason": "Policy version changed since proposal approval",
                    }
                )
            version_to_match = (
                expected_approval_version
                if expected_approval_version is not None
                else current_account_version
            )
            if prior_check.account_version != version_to_match:
                violations.append(
                    {
                        "rule_id": "AUTHORIZATION_FRESHNESS",
                        "reason": (
                            f"Stale authorization: approved for v{prior_check.account_version}, "
                            f"expected v{version_to_match} (live v{current_account_version})"
                        ),
                    }
                )
            if prior_check.authorization_expires_at is not None:
                auth_exp = prior_check.authorization_expires_at
                auth_exp_utc = (
                    auth_exp if auth_exp.tzinfo is not None else auth_exp.replace(tzinfo=now.tzinfo)
                )
                if auth_exp_utc <= now:
                    expired_flag = True
                    violations.append(
                        {
                            "rule_id": "AUTHORIZATION_NOT_EXPIRED",
                            "reason": "Compliance authorization expired",
                        }
                    )

            # Verify validation_hash against the stored ProposedTrade rows
            if proposal_trades:
                pt_specs = [
                    ProposedOrderSpec(
                        asset_id=pt.asset_id,
                        side=OrderSide(pt.side),
                        quantity=quantize_quantity(pt.quantity),
                        reference_price=quantize_price(pt.reference_price),
                        estimated_value=quantize_money(pt.estimated_value),
                        estimated_fees=to_decimal(pt.estimated_fees),
                    )
                    for pt in proposal_trades
                ]
                expected_hash = _compute_validation_hash(
                    proposal_id=proposal.id,
                    account_id=prior_check.account_id,
                    policy_id=prior_check.policy_id,
                    account_version=prior_check.account_version,
                    stage=ValidationStage.PROPOSAL,
                    trades=pt_specs,
                )
                if prior_check.validation_hash != expected_hash:
                    violations.append(
                        {
                            "rule_id": "VALIDATION_HASH_INTEGRITY",
                            "reason": "Proposal trades were altered after compliance approval",
                        }
                    )

        # 4. Verify RiskAssessment PASS
        risk_assessment = db.scalar(
            select(RiskAssessment)
            .where(RiskAssessment.proposal_id == proposal.id)
            .order_by(RiskAssessment.created_at.desc())
        )

        # Recompute live fees and evaluate complete post-trade rules
        gross = quantize_money(order_spec.quantity * order_spec.reference_price)
        fees = compute_fee_from_bps(gross, commission_bps, slippage_bps)
        live_spec = ProposedOrderSpec(
            asset_id=order_spec.asset_id,
            side=order_spec.side,
            quantity=order_spec.quantity,
            reference_price=order_spec.reference_price,
            estimated_value=gross,
            estimated_fees=fees,
        )

        # Verify live immediate buying power for live_spec alone before factoring in remaining batch
        rules_evaluated += 1
        live_only_proj = project_post_trade_portfolio(
            cash_balance=cash_balance,
            holdings_qty=holdings_qty,
            prices=prices,
            trades=[live_spec],
        )
        if live_only_proj.cash_shortfall:
            violations.append(
                {
                    "rule_id": "BUYING_POWER",
                    "reason": (
                        f"Insufficient live buying power for order: "
                        f"post-order cash {live_only_proj.cash_balance} < 0"
                    ),
                }
            )

        batch_trades = [live_spec] + list(remaining_batch_specs or [])
        inner_rules, inner_violations = _evaluate_rules(
            account=account,
            owner_client=owner_client,
            policy=policy,
            risk_assessment=risk_assessment,
            cash_balance=cash_balance,
            holdings_qty=holdings_qty,
            prices=prices,
            assets_by_id=assets_by_id,
            trades=batch_trades,
        )
        rules_evaluated += inner_rules
        violations.extend(inner_violations)

        approved = len(violations) == 0
        v_hash = _compute_validation_hash(
            proposal_id=proposal.id,
            account_id=account.id,
            policy_id=policy.id,
            account_version=current_account_version,
            stage=ValidationStage.PRE_EXECUTION,
            trades=[live_spec],
        )
        check = ComplianceCheck(
            proposal_id=proposal.id,
            account_id=account.id,
            policy_id=policy.id,
            order_id=order_id,
            simulation_order_id=simulation_order_id,
            validation_stage=ValidationStage.PRE_EXECUTION.value,
            account_version=current_account_version,
            decision=(
                ComplianceDecision.APPROVED.value if approved else ComplianceDecision.REJECTED.value
            ),
            rules_evaluated=rules_evaluated,
            violations=violations,
            validation_hash=v_hash,
            authorization_expires_at=now + timedelta(seconds=60) if approved else None,
            created_at=now,
        )
        db.add(check)

        if not approved and proposal.status == ProposalStatus.APPROVED.value:
            proposal.status = (
                ProposalStatus.EXPIRED.value
                if expired_flag
                else ProposalStatus.COMPLIANCE_REJECTED.value
            )

        db.flush()
        return ComplianceOutcome(approved=approved, check=check, violations=violations)
