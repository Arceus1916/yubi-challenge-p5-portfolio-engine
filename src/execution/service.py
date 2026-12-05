"""Transactional order execution service with non-bypassable compliance & idempotency."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import select, update
from sqlalchemy.orm import Session, selectinload

from src.compliance.engine import ComplianceEngine
from src.core.constants import (
    ActorType,
    ComplianceDecision,
    OrderSide,
    OrderStatus,
    OrderType,
    ProposalStatus,
    ValidationStage,
)
from src.core.decimal_math import (
    compute_fee_from_bps,
    quantize_money,
    quantize_price,
    quantize_quantity,
    to_decimal,
)
from src.core.exceptions import (
    ClientIsolationError,
    ComplianceRejectionError,
    EntityNotFoundError,
    InsufficientFundsError,
    InsufficientHoldingsError,
    InvalidStateTransitionError,
    OptimisticLockError,
    StaleAuthorizationError,
)
from src.financial.rebalancer import ProposedOrderSpec
from src.persistence.base import utc_now
from src.persistence.models.account import Account
from src.persistence.models.audit_performance import AuditEvent
from src.persistence.models.client import Client
from src.persistence.models.client_policy import ClientPolicy
from src.persistence.models.execution import SimulationOrder, SimulationTransaction
from src.persistence.models.market_data import Asset
from src.persistence.models.proposal import ProposedTrade, TradeProposal
from src.persistence.models.risk_compliance import ComplianceCheck
from src.persistence.models.simulation import (
    SimulationAccount,
    SimulationAccountState,
    SimulationCashLedger,
    SimulationHolding,
)
from src.persistence.session import transaction_scope


@dataclass(frozen=True)
class ExecutionBatchResult:
    """Result summary of executing an approved proposal's proposed trades."""

    proposal_id: UUID
    executed_transactions: list[SimulationTransaction]
    rejected_orders: list[SimulationOrder]


def _load_sim_holdings_map(db: Session, simulation_account_id: UUID) -> dict[UUID, Decimal]:
    rows = db.scalars(
        select(SimulationHolding).where(
            SimulationHolding.simulation_account_id == simulation_account_id
        )
    ).all()
    return {h.asset_id: quantize_quantity(h.quantity) for h in rows if h.quantity > Decimal("0")}


def execute_single_simulation_order(
    db: Session,
    *,
    simulation_account: SimulationAccount,
    proposal: TradeProposal,
    proposed_trade_id: UUID | None,
    asset_id: UUID,
    side: OrderSide,
    quantity: Decimal,
    execution_price: Decimal,
    market_date: date,
    prices: dict[UUID, Decimal],
    assets_by_id: dict[UUID, Asset],
    idempotency_key: str,
    commission_bps: int = 5,
    slippage_bps: int = 5,
    expected_approval_version: int | None = None,
    expected_live_version: int | None = None,
    remaining_batch_specs: list[ProposedOrderSpec] | None = None,
    correlation_id: UUID | None = None,
) -> SimulationTransaction:
    """Atomically validate compliance, lock account state, settle cash/holdings, and record tx."""
    corr_id = correlation_id or uuid4()

    qty = quantize_quantity(quantity)
    price = quantize_price(execution_price)
    if qty <= Decimal("0") or price <= Decimal("0"):
        raise ValueError("Order quantity and execution price must be positive")

    rejection_exc: Exception | None = None
    sim_tx: SimulationTransaction | None = None

    with transaction_scope(db):
        # 1. Row-level lock on isolated simulation account state BEFORE idempotency check
        state = db.scalar(
            select(SimulationAccountState)
            .where(SimulationAccountState.simulation_account_id == simulation_account.id)
            .with_for_update()
        )
        if state is None:
            raise EntityNotFoundError(
                f"SimulationAccountState missing for {simulation_account.id}"
            )

        # 2. Authoritative idempotency & terminal order check inside lock (INV-07, INV-10)
        existing_order = db.scalar(
            select(SimulationOrder).where(SimulationOrder.idempotency_key == idempotency_key)
        )
        if existing_order is not None:
            if existing_order.status == OrderStatus.EXECUTED.value:
                existing_tx = db.scalar(
                    select(SimulationTransaction).where(
                        SimulationTransaction.simulation_order_id == existing_order.id
                    )
                )
                if existing_tx is not None:
                    return existing_tx
            if existing_order.status in (
                OrderStatus.REJECTED.value,
                OrderStatus.CANCELLED.value,
            ):
                raise InvalidStateTransitionError(
                    f"Order with idempotency_key '{idempotency_key}' is already in terminal "
                    f"state {existing_order.status} and cannot be retried",
                    details={"order_id": str(existing_order.id), "status": existing_order.status},
                )

        if expected_live_version is not None and state.state_version != expected_live_version:
            raise OptimisticLockError(
                "SimulationAccountState version changed unexpectedly before order execution",
                details={
                    "expected_live_version": expected_live_version,
                    "actual_version": state.state_version,
                },
            )

        account = db.get(Account, simulation_account.account_id)
        if account is None:
            raise EntityNotFoundError(f"Account {simulation_account.account_id} not found")
        if proposal.account_id != account.id or (
            proposal.simulation_id != simulation_account.simulation_id
        ):
            raise ClientIsolationError(
                "Cross-account or cross-simulation proposal execution denied",
                details={
                    "proposal_id": str(proposal.id),
                    "proposal_account_id": str(proposal.account_id),
                    "target_account_id": str(account.id),
                },
            )

        owner_client = db.get(Client, account.client_id)
        policy = db.scalar(
            select(ClientPolicy)
            .where(ClientPolicy.id == simulation_account.initial_policy_id)
            .options(
                selectinload(ClientPolicy.asset_rules),
                selectinload(ClientPolicy.class_rules),
            )
        )
        if policy is None:
            raise EntityNotFoundError(f"Policy {simulation_account.initial_policy_id} not found")

        now = utc_now()
        if existing_order is None:
            sim_order = SimulationOrder(
                simulation_id=simulation_account.simulation_id,
                simulation_account_id=simulation_account.id,
                proposal_id=proposal.id,
                proposed_trade_id=proposed_trade_id,
                asset_id=asset_id,
                side=side.value,
                quantity=qty,
                order_type=OrderType.MARKET.value,
                limit_price=None,
                status=OrderStatus.CREATED.value,
                idempotency_key=idempotency_key,
                created_at=now,
                updated_at=now,
            )
            db.add(sim_order)
            db.flush()
        else:
            sim_order = existing_order

        # 3. Non-bypassable PRE_EXECUTION compliance authorization (INV-02, INV-11)
        holdings_map = _load_sim_holdings_map(db, simulation_account.id)
        gross_est = quantize_money(qty * price)
        fees_est = compute_fee_from_bps(gross_est, commission_bps, slippage_bps)
        order_spec = ProposedOrderSpec(
            asset_id=asset_id,
            side=side,
            quantity=qty,
            reference_price=price,
            estimated_value=gross_est,
            estimated_fees=fees_est,
        )

        outcome = ComplianceEngine.authorize_pre_execution(
            db,
            proposal=proposal,
            simulation_id=simulation_account.simulation_id,
            account=account,
            owner_client=owner_client,
            policy=policy,
            current_account_version=state.state_version,
            cash_balance=quantize_money(state.cash_balance),
            holdings_qty=holdings_map,
            prices=prices,
            assets_by_id=assets_by_id,
            order_spec=order_spec,
            proposed_trade_id=proposed_trade_id,
            simulation_order_id=sim_order.id,
            expected_approval_version=expected_approval_version,
            commission_bps=commission_bps,
            slippage_bps=slippage_bps,
            remaining_batch_specs=remaining_batch_specs,
        )

        if not outcome.approved:
            sim_order.status = OrderStatus.REJECTED.value
            sim_order.updated_at = now
            db.add(
                AuditEvent(
                    simulation_id=simulation_account.simulation_id,
                    cycle_id=proposal.cycle_id,
                    account_id=account.id,
                    actor_type=ActorType.SYSTEM.value,
                    event_type="ORDER_REJECTED",
                    entity_type="simulation_order",
                    entity_id=sim_order.id,
                    event_data={
                        "proposal_id": str(proposal.id),
                        "violations": outcome.violations,
                    },
                    correlation_id=corr_id,
                    occurred_at=now,
                )
            )
            db.flush()
            is_stale = any(
                v.get("rule_id") == "AUTHORIZATION_FRESHNESS" for v in outcome.violations
            )
            if is_stale:
                rejection_exc = StaleAuthorizationError(
                    "Pre-execution compliance rejected stale authorization",
                    details={"violations": outcome.violations, "order_id": str(sim_order.id)},
                )
            else:
                rejection_exc = ComplianceRejectionError(
                    "Pre-execution compliance rejected order",
                    details={"violations": outcome.violations, "order_id": str(sim_order.id)},
                )
        else:
            sim_order.status = OrderStatus.APPROVED.value

            # 4. Authoritative Decimal recalculation & balance/holdings settlement
            gross_value = quantize_money(qty * price)
            fees = compute_fee_from_bps(gross_value, commission_bps, slippage_bps)
            fees_money = to_decimal(fees)

            if side == OrderSide.BUY:
                net_cash_change = quantize_money(-(gross_value + fees_money))
                new_cash = quantize_money(to_decimal(state.cash_balance) + net_cash_change)
                if new_cash < Decimal("0"):
                    raise InsufficientFundsError(
                        f"Insufficient simulation cash: need {gross_value + fees_money}, "
                        f"have {state.cash_balance}"
                    )
            else:
                net_cash_change = quantize_money(gross_value - fees_money)
                new_cash = quantize_money(to_decimal(state.cash_balance) + net_cash_change)
                if new_cash < Decimal("0"):
                    raise InsufficientFundsError("Sale proceeds cannot cover fees")

            holding = db.scalar(
                select(SimulationHolding).where(
                    SimulationHolding.simulation_account_id == simulation_account.id,
                    SimulationHolding.asset_id == asset_id,
                )
            )
            if side == OrderSide.BUY:
                if holding is None:
                    holding = SimulationHolding(
                        simulation_account_id=simulation_account.id,
                        asset_id=asset_id,
                        quantity=qty,
                        average_cost=price,
                        updated_at=now,
                    )
                    db.add(holding)
                else:
                    old_qty = to_decimal(holding.quantity)
                    old_cost = to_decimal(holding.average_cost)
                    new_qty = quantize_quantity(old_qty + qty)
                    new_avg = quantize_price(((old_qty * old_cost) + (qty * price)) / new_qty)
                    holding.quantity = new_qty
                    holding.average_cost = new_avg
                    holding.updated_at = now
            else:
                if holding is None or to_decimal(holding.quantity) < qty:
                    held = holding.quantity if holding else Decimal("0")
                    raise InsufficientHoldingsError(
                        f"Insufficient holdings to sell {qty} (held: {held})"
                    )
                new_qty = quantize_quantity(to_decimal(holding.quantity) - qty)
                holding.quantity = new_qty
                if new_qty == Decimal("0"):
                    holding.average_cost = Decimal("0")
                holding.updated_at = now

            expected_ver = state.state_version
            upd_stmt = (
                update(SimulationAccountState)
                .where(
                    SimulationAccountState.id == state.id,
                    SimulationAccountState.state_version == expected_ver,
                )
                .values(
                    cash_balance=new_cash,
                    state_version=expected_ver + 1,
                    updated_at=now,
                )
            )
            res = db.execute(upd_stmt)
            if res.rowcount != 1:
                raise OptimisticLockError(
                    "Concurrent modification detected on SimulationAccountState",
                    details={"simulation_account_id": str(simulation_account.id)},
                )
            db.expire(state)

            sim_tx = SimulationTransaction(
                simulation_order_id=sim_order.id,
                simulation_id=simulation_account.simulation_id,
                simulation_account_id=simulation_account.id,
                asset_id=asset_id,
                transaction_type=side.value,
                quantity=qty,
                execution_price=price,
                gross_value=gross_value,
                fees=fees,
                net_cash_change=net_cash_change,
                simulation_date=market_date,
                executed_at=now,
                created_at=now,
            )
            db.add(sim_tx)
            db.flush()

            db.add(
                SimulationCashLedger(
                    simulation_account_id=simulation_account.id,
                    simulation_transaction_id=sim_tx.id,
                    entry_type=side.value,
                    amount=net_cash_change,
                    balance_after=new_cash,
                    reference_id=sim_order.id,
                    created_at=now,
                )
            )

            sim_order.status = OrderStatus.EXECUTED.value
            sim_order.updated_at = now

            db.add(
                AuditEvent(
                    simulation_id=simulation_account.simulation_id,
                    cycle_id=proposal.cycle_id,
                    account_id=account.id,
                    actor_type=ActorType.SYSTEM.value,
                    event_type="ORDER_EXECUTED",
                    entity_type="simulation_transaction",
                    entity_id=sim_tx.id,
                    event_data={
                        "order_id": str(sim_order.id),
                        "proposal_id": str(proposal.id),
                        "side": side.value,
                        "quantity": str(qty),
                        "execution_price": str(price),
                        "net_cash_change": str(net_cash_change),
                        "balance_after": str(new_cash),
                    },
                    correlation_id=corr_id,
                    occurred_at=now,
                )
            )
            db.flush()

    if rejection_exc is not None:
        raise rejection_exc

    assert sim_tx is not None
    return sim_tx


def execute_approved_proposal(
    db: Session,
    *,
    simulation_account: SimulationAccount,
    proposal: TradeProposal,
    market_date: date,
    prices: dict[UUID, Decimal],
    assets_by_id: dict[UUID, Asset],
    commission_bps: int = 5,
    slippage_bps: int = 5,
    correlation_id: UUID | None = None,
) -> ExecutionBatchResult:
    """Execute all proposed trades of an APPROVED proposal atomically (all-or-nothing batch)."""
    if proposal.status != ProposalStatus.APPROVED.value:
        raise ComplianceRejectionError(
            f"Proposal {proposal.id} is {proposal.status}; cannot execute without APPROVED status"
        )

    proposed = list(
        db.scalars(
            select(ProposedTrade)
            .where(ProposedTrade.proposal_id == proposal.id)
            .order_by(ProposedTrade.side.desc(), ProposedTrade.created_at.asc())
        ).all()
    )
    if not proposed:
        return ExecutionBatchResult(
            proposal_id=proposal.id, executed_transactions=[], rejected_orders=[]
        )

    state = db.scalar(
        select(SimulationAccountState).where(
            SimulationAccountState.simulation_account_id == simulation_account.id
        )
    )
    if state is None:
        raise EntityNotFoundError(f"SimulationAccountState missing for {simulation_account.id}")

    batch_start_version = state.state_version
    executed: list[SimulationTransaction] = []
    rejected: list[SimulationOrder] = []
    corr_id = correlation_id or uuid4()

    live_specs: list[ProposedOrderSpec] = []
    for pt in proposed:
        lp = quantize_price(prices.get(pt.asset_id, pt.reference_price))
        lq = quantize_quantity(pt.quantity)
        lg = quantize_money(lq * lp)
        lf = compute_fee_from_bps(lg, commission_bps, slippage_bps)
        live_specs.append(
            ProposedOrderSpec(
                asset_id=pt.asset_id,
                side=OrderSide(pt.side),
                quantity=lq,
                reference_price=lp,
                estimated_value=lg,
                estimated_fees=lf,
            )
        )

    rejection_exc: Exception | None = None
    failing_pt: ProposedTrade | None = None
    failing_idem_key: str | None = None
    failing_violations: list[dict] = []

    with transaction_scope(db):
        savepoint = db.begin_nested()
        try:
            for idx, pt in enumerate(proposed):
                idem_key = f"{simulation_account.id}:{proposal.id}:{pt.id}"
                live_price = prices.get(pt.asset_id, pt.reference_price)
                try:
                    tx = execute_single_simulation_order(
                        db,
                        simulation_account=simulation_account,
                        proposal=proposal,
                        proposed_trade_id=pt.id,
                        asset_id=pt.asset_id,
                        side=OrderSide(pt.side),
                        quantity=pt.quantity,
                        execution_price=live_price,
                        market_date=market_date,
                        prices=prices,
                        assets_by_id=assets_by_id,
                        idempotency_key=idem_key,
                        commission_bps=commission_bps,
                        slippage_bps=slippage_bps,
                        expected_approval_version=batch_start_version,
                        expected_live_version=batch_start_version + idx,
                        remaining_batch_specs=live_specs[idx + 1 :],
                        correlation_id=corr_id,
                    )
                    executed.append(tx)
                except (ComplianceRejectionError, StaleAuthorizationError) as exc:
                    rejection_exc = exc
                    failing_pt = pt
                    failing_idem_key = idem_key
                    failing_violations = list(exc.details.get("violations", []))
                    raise
            savepoint.commit()
            proposal.status = ProposalStatus.EXECUTED.value
            db.flush()
        except (ComplianceRejectionError, StaleAuthorizationError):
            savepoint.rollback()
            db.expire_all()
            executed.clear()
            if failing_pt is not None and failing_idem_key is not None:
                now = utc_now()
                # Re-persist durable REJECTED audit trail cleanly with zero partial fills
                prop_row = db.get(TradeProposal, proposal.id)
                if prop_row is not None and prop_row.status == ProposalStatus.APPROVED.value:
                    expired = any(
                        v.get("rule_id")
                        in ("PROPOSAL_NOT_EXPIRED", "AUTHORIZATION_NOT_EXPIRED")
                        for v in failing_violations
                    )
                    prop_row.status = (
                        ProposalStatus.EXPIRED.value
                        if expired
                        else ProposalStatus.COMPLIANCE_REJECTED.value
                    )
                sim_order = db.scalar(
                    select(SimulationOrder).where(
                        SimulationOrder.idempotency_key == failing_idem_key
                    )
                )
                if sim_order is None:
                    sim_order = SimulationOrder(
                        simulation_id=simulation_account.simulation_id,
                        simulation_account_id=simulation_account.id,
                        proposal_id=proposal.id,
                        proposed_trade_id=failing_pt.id,
                        asset_id=failing_pt.asset_id,
                        side=failing_pt.side,
                        quantity=quantize_quantity(failing_pt.quantity),
                        order_type=OrderType.MARKET.value,
                        limit_price=None,
                        status=OrderStatus.REJECTED.value,
                        idempotency_key=failing_idem_key,
                        created_at=now,
                        updated_at=now,
                    )
                    db.add(sim_order)
                    db.flush()
                else:
                    sim_order.status = OrderStatus.REJECTED.value
                    sim_order.updated_at = now
                rejected.append(sim_order)

                acct = db.get(Account, simulation_account.account_id)
                db.add(
                    ComplianceCheck(
                        proposal_id=proposal.id,
                        account_id=simulation_account.account_id,
                        policy_id=simulation_account.initial_policy_id,
                        order_id=None,
                        simulation_order_id=sim_order.id,
                        validation_stage=ValidationStage.PRE_EXECUTION.value,
                        account_version=batch_start_version,
                        decision=ComplianceDecision.REJECTED.value,
                        rules_evaluated=max(1, len(failing_violations)),
                        violations=failing_violations,
                        validation_hash=f"rejected:{sim_order.id}",
                        authorization_expires_at=None,
                        created_at=now,
                    )
                )
                db.add(
                    AuditEvent(
                        simulation_id=simulation_account.simulation_id,
                        cycle_id=proposal.cycle_id,
                        account_id=acct.id if acct is not None else simulation_account.account_id,
                        actor_type=ActorType.SYSTEM.value,
                        event_type="ORDER_REJECTED",
                        entity_type="simulation_order",
                        entity_id=sim_order.id,
                        event_data={
                            "proposal_id": str(proposal.id),
                            "violations": failing_violations,
                        },
                        correlation_id=corr_id,
                        occurred_at=now,
                    )
                )
                db.flush()

    if rejection_exc is not None:
        raise rejection_exc

    return ExecutionBatchResult(
        proposal_id=proposal.id,
        executed_transactions=executed,
        rejected_orders=rejected,
    )
