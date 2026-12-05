"""Client lifecycle and isolated account management services."""

from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from src.clients.repository import ClientRepository
from src.clients.schemas import (
    AccountResponse,
    ClientCreateRequest,
    ClientDetailResponse,
    ClientProfileResponse,
    ClientSummaryResponse,
)
from src.core.constants import AccountStatus, ActorType, CashEntryType, ClientStatus
from src.core.decimal_math import quantize_money
from src.core.exceptions import ClientIsolationError, EntityNotFoundError, ValidationError
from src.persistence.base import utc_now
from src.persistence.models.account import Account
from src.persistence.models.audit_performance import AuditEvent
from src.persistence.models.client import Client, ClientProfile
from src.persistence.models.portfolio import CashLedger
from src.persistence.session import transaction_scope
from src.policies.schemas import PolicyResponse
from src.policies.service import PolicyService


class ClientService:
    """Orchestrates client creation, lookup, and isolation boundaries."""

    @staticmethod
    def create_client(
        db: Session,
        payload: ClientCreateRequest,
        *,
        correlation_id: UUID | None = None,
    ) -> ClientDetailResponse:
        """Create client, profile, funded account, initial ledger entry, and policy v1."""
        corr_id = correlation_id or uuid4()

        client_code = payload.client_code.strip()
        account_code = payload.account_code.strip()

        with transaction_scope(db):
            if ClientRepository.get_by_code(db, client_code) is not None:
                raise ValidationError(
                    f"Duplicate client_code: {client_code}",
                    details={"client_code": client_code},
                )
            if ClientRepository.get_account_by_code(db, account_code) is not None:
                raise ValidationError(
                    f"Duplicate account_code: {account_code}",
                    details={"account_code": account_code},
                )

            now = utc_now()
            initial_cap = quantize_money(payload.initial_capital)

            client = Client(
                client_code=payload.client_code.strip(),
                display_name=payload.display_name.strip(),
                email=payload.email,
                status=ClientStatus.ACTIVE.value,
                created_at=now,
                updated_at=now,
            )
            db.add(client)
            db.flush()

            profile = ClientProfile(
                client_id=client.id,
                investment_objective=payload.profile.investment_objective.value,
                risk_tolerance=payload.profile.risk_tolerance.value,
                investment_horizon_months=payload.profile.investment_horizon_months,
                liquidity_requirement=payload.profile.liquidity_requirement,
                investment_experience=payload.profile.investment_experience,
                created_at=now,
                updated_at=now,
            )
            db.add(profile)

            account = Account(
                client_id=client.id,
                account_code=payload.account_code.strip(),
                account_type=payload.account_type.strip(),
                base_currency=payload.base_currency.upper(),
                initial_capital=initial_cap,
                cash_balance=initial_cap,
                account_version=1,
                status=AccountStatus.ACTIVE.value,
                created_at=now,
                updated_at=now,
            )
            db.add(account)
            db.flush()

            db.add(
                CashLedger(
                    account_id=account.id,
                    transaction_id=None,
                    entry_type=CashEntryType.INITIAL_FUNDING.value,
                    amount=initial_cap,
                    balance_after=initial_cap,
                    reference_id=account.id,
                    created_at=now,
                )
            )

            db.add(
                AuditEvent(
                    account_id=account.id,
                    actor_type=ActorType.USER.value,
                    event_type="CLIENT_CREATED",
                    entity_type="client",
                    entity_id=client.id,
                    event_data={
                        "client_code": client.client_code,
                        "account_code": account.account_code,
                        "initial_capital": str(initial_cap),
                    },
                    correlation_id=corr_id,
                    occurred_at=now,
                )
            )
            db.flush()

            # Nested transaction_scope creates policy v1 cleanly
            policy = PolicyService.create_policy_version(
                db, client.id, payload.initial_policy, correlation_id=corr_id
            )

        return ClientService.get_client_detail(db, client.id, active_policy_override=policy)

    @staticmethod
    def get_client_detail(
        db: Session,
        client_id: UUID,
        *,
        active_policy_override=None,
    ) -> ClientDetailResponse:
        """Retrieve complete client detail including profile, accounts, and active policy."""
        client = ClientRepository.get_by_id(db, client_id)
        if client is None:
            raise EntityNotFoundError(
                f"Client {client_id} not found", details={"client_id": client_id}
            )

        policies = PolicyService.list_policies_for_client(db, client_id)
        if active_policy_override is not None and active_policy_override.client_id != client_id:
            raise ClientIsolationError(
                "Cross-client policy override rejected",
                details={"client_id": client_id, "policy_id": active_policy_override.id},
            )
        active_policy = active_policy_override or next(
            (p for p in policies if p.is_active), None
        )
        accounts = sorted(client.accounts, key=lambda a: a.account_code)
        primary = AccountResponse.model_validate(accounts[0]) if accounts else None

        summary = ClientSummaryResponse(
            id=client.id,
            client_code=client.client_code,
            display_name=client.display_name,
            status=ClientStatus(client.status),
            created_at=client.created_at,
            updated_at=client.updated_at,
            profile=(
                ClientProfileResponse.model_validate(client.profile) if client.profile else None
            ),
            primary_account=primary,
            active_policy_version=active_policy.version if active_policy else None,
        )
        return ClientDetailResponse(
            client=summary,
            accounts=[AccountResponse.model_validate(a) for a in accounts],
            active_policy=PolicyResponse.model_validate(active_policy) if active_policy else None,
            policy_versions_count=len(policies),
        )

    @staticmethod
    def list_clients(
        db: Session,
        *,
        search: str | None = None,
        risk_tolerance: str | None = None,
        investment_objective: str | None = None,
        status: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> tuple[int, list[ClientSummaryResponse]]:
        total, clients = ClientRepository.list_clients(
            db,
            search=search,
            risk_tolerance=risk_tolerance,
            investment_objective=investment_objective,
            status=status,
            limit=limit,
            offset=offset,
        )
        items: list[ClientSummaryResponse] = []
        for client in clients:
            accounts = sorted(client.accounts, key=lambda a: a.account_code)
            primary = AccountResponse.model_validate(accounts[0]) if accounts else None
            active = next((p for p in client.policies if p.is_active), None)
            items.append(
                ClientSummaryResponse(
                    id=client.id,
                    client_code=client.client_code,
                    display_name=client.display_name,
                    status=ClientStatus(client.status),
                    created_at=client.created_at,
                    updated_at=client.updated_at,
                    profile=(
                        ClientProfileResponse.model_validate(client.profile)
                        if client.profile
                        else None
                    ),
                    primary_account=primary,
                    active_policy_version=active.version if active else None,
                )
            )
        return total, items
