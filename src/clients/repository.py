"""Client and account repository operations with explicit client isolation checks."""

from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from src.core.exceptions import ClientIsolationError, EntityNotFoundError
from src.persistence.models.account import Account
from src.persistence.models.client import Client, ClientProfile


class ClientRepository:
    """Data access layer for clients, profiles, and accounts."""

    @staticmethod
    def get_by_id(db: Session, client_id: UUID) -> Client | None:
        stmt = (
            select(Client)
            .where(Client.id == client_id)
            .options(selectinload(Client.profile), selectinload(Client.accounts))
        )
        return db.scalar(stmt)

    @staticmethod
    def get_by_code(db: Session, client_code: str) -> Client | None:
        stmt = (
            select(Client)
            .where(Client.client_code == client_code)
            .options(selectinload(Client.profile), selectinload(Client.accounts))
        )
        return db.scalar(stmt)

    @staticmethod
    def get_account_by_code(db: Session, account_code: str) -> Account | None:
        return db.scalar(select(Account).where(Account.account_code == account_code))

    @staticmethod
    def get_account_for_client(db: Session, client_id: UUID, account_id: UUID) -> Account:
        """Fetch account and strictly verify ownership by client_id (INV-01)."""
        account = db.get(Account, account_id)
        if account is None:
            raise EntityNotFoundError(
                f"Account {account_id} not found", details={"account_id": account_id}
            )
        if account.client_id != client_id:
            raise ClientIsolationError(
                "Cross-client account access denied",
                details={"requested_client_id": client_id, "account_id": account_id},
            )
        return account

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
    ) -> tuple[int, list[Client]]:
        base_stmt = select(Client).outerjoin(ClientProfile, Client.id == ClientProfile.client_id)

        if search:
            pattern = f"%{search.strip()}%"
            base_stmt = base_stmt.where(
                or_(Client.client_code.ilike(pattern), Client.display_name.ilike(pattern))
            )
        if risk_tolerance:
            base_stmt = base_stmt.where(ClientProfile.risk_tolerance == risk_tolerance)
        if investment_objective:
            base_stmt = base_stmt.where(ClientProfile.investment_objective == investment_objective)
        if status:
            base_stmt = base_stmt.where(Client.status == status)

        total = int(db.scalar(select(func.count()).select_from(base_stmt.subquery())) or 0)
        rows = list(
            db.scalars(
                base_stmt.options(
                    selectinload(Client.profile),
                    selectinload(Client.accounts),
                    selectinload(Client.policies),
                )
                .order_by(Client.client_code.asc())
                .offset(offset)
                .limit(limit)
            ).all()
        )
        return total, rows
