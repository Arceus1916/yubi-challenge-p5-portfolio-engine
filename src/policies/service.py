"""Versioned policy creation and client-scoped retrieval service."""

from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.core.constants import ActorType
from src.core.decimal_math import quantize_weight, to_decimal
from src.core.exceptions import ClientIsolationError, EntityNotFoundError
from src.persistence.base import utc_now
from src.persistence.models.audit_performance import AuditEvent
from src.persistence.models.client import Client
from src.persistence.models.client_policy import ClientPolicy, PolicyAssetRule, PolicyClassRule
from src.persistence.session import transaction_scope
from src.policies.repository import PolicyRepository
from src.policies.schemas import PolicyCreateRequest
from src.policies.validator import validate_policy_payload


class PolicyService:
    """Manages immutable client investment policy versions."""

    @staticmethod
    def create_policy_version(
        db: Session,
        client_id: UUID,
        payload: PolicyCreateRequest,
        *,
        correlation_id: UUID | None = None,
    ) -> ClientPolicy:
        """Validate and create a new active policy version, retiring any prior active version."""
        with transaction_scope(db):
            client = db.scalar(
                select(Client).where(Client.id == client_id).with_for_update()
            )
            if client is None:
                raise EntityNotFoundError(
                    f"Client {client_id} not found", details={"client_id": client_id}
                )

            universe_assets = PolicyRepository.list_all_assets(db)
            assets_by_id = {a.id: a for a in universe_assets}
            validate_policy_payload(payload, assets_by_id, universe_assets=universe_assets)

            now = utc_now()
            current_active = PolicyRepository.get_active_policy(db, client_id)
            prev_version: int | None = None
            if current_active is not None:
                prev_version = current_active.version
                current_active.is_active = False
                current_active.effective_until = now
                db.flush()

            next_version = PolicyRepository.get_next_version(db, client_id)
            new_policy = ClientPolicy(
                client_id=client_id,
                version=next_version,
                objective=payload.objective.value,
                risk_tolerance=payload.risk_tolerance.value,
                max_portfolio_volatility=(
                    to_decimal(payload.max_portfolio_volatility)
                    if payload.max_portfolio_volatility is not None
                    else None
                ),
                max_drawdown=(
                    to_decimal(payload.max_drawdown)
                    if payload.max_drawdown is not None
                    else None
                ),
                min_liquidity_weight=to_decimal(payload.min_liquidity_weight),
                max_portfolio_turnover=(
                    to_decimal(payload.max_portfolio_turnover)
                    if payload.max_portfolio_turnover is not None
                    else None
                ),
                max_asset_concentration=to_decimal(payload.max_asset_concentration),
                effective_from=now,
                effective_until=None,
                is_active=True,
                created_at=now,
            )
            db.add(new_policy)
            db.flush()

            for ar in payload.asset_rules:
                max_w = ar.max_weight if ar.max_weight is not None else Decimal("1")
                db.add(
                    PolicyAssetRule(
                        policy_id=new_policy.id,
                        asset_id=ar.asset_id,
                        permission=ar.permission.value,
                        min_weight=quantize_weight(ar.min_weight),
                        max_weight=quantize_weight(max_w),
                        created_at=now,
                    )
                )

            for cr in payload.class_rules:
                max_w = cr.max_weight if cr.max_weight is not None else Decimal("1")
                db.add(
                    PolicyClassRule(
                        policy_id=new_policy.id,
                        asset_class=cr.asset_class.value,
                        permission=cr.permission.value,
                        min_weight=quantize_weight(cr.min_weight),
                        max_weight=quantize_weight(max_w),
                    )
                )

            db.add(
                AuditEvent(
                    actor_type=ActorType.USER.value,
                    event_type="POLICY_VERSION_CREATED",
                    entity_type="client_policy",
                    entity_id=new_policy.id,
                    event_data={
                        "client_id": str(client_id),
                        "version": next_version,
                        "previous_version": prev_version,
                    },
                    correlation_id=correlation_id or uuid4(),
                    occurred_at=now,
                )
            )
            db.flush()

        loaded = PolicyRepository.get_policy_by_id(db, new_policy.id)
        assert loaded is not None
        return loaded

    @staticmethod
    def get_active_policy_for_client(db: Session, client_id: UUID) -> ClientPolicy:
        """Return the client's active policy or raise EntityNotFoundError."""
        policy = PolicyRepository.get_active_policy(db, client_id)
        if policy is None:
            raise EntityNotFoundError(
                f"Active policy not found for client {client_id}",
                details={"client_id": client_id},
            )
        return policy

    @staticmethod
    def get_policy_for_client(db: Session, client_id: UUID, policy_id: UUID) -> ClientPolicy:
        """Fetch a policy version while enforcing strict client ownership (INV-01)."""
        policy = PolicyRepository.get_policy_by_id(db, policy_id)
        if policy is None:
            raise EntityNotFoundError(
                f"Policy {policy_id} not found", details={"policy_id": policy_id}
            )
        if policy.client_id != client_id:
            raise ClientIsolationError(
                "Cross-client policy access denied",
                details={"requested_client_id": client_id, "policy_id": policy_id},
            )
        return policy

    @staticmethod
    def list_policies_for_client(db: Session, client_id: UUID) -> list[ClientPolicy]:
        """List all immutable policy versions owned by client_id."""
        if db.get(Client, client_id) is None:
            raise EntityNotFoundError(
                f"Client {client_id} not found", details={"client_id": client_id}
            )
        return PolicyRepository.list_policies_for_client(db, client_id)
