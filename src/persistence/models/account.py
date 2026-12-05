"""Financial account model."""

from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, Numeric, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.core.constants import AccountStatus
from src.persistence.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from src.persistence.models.client import Client


class Account(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Client financial portfolio account (source configuration & baseline balance)."""

    __tablename__ = "accounts"
    __table_args__ = (
        CheckConstraint("initial_capital >= 0", name="initial_capital_non_negative"),
        CheckConstraint("cash_balance >= 0", name="cash_balance_non_negative"),
        CheckConstraint("account_version >= 0", name="account_version_non_negative"),
    )

    client_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("clients.id"), nullable=False, index=True
    )
    account_code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    account_type: Mapped[str] = mapped_column(String(30), nullable=False, default="DISCRETIONARY")
    base_currency: Mapped[str] = mapped_column(String(3), nullable=False, default="USD")
    initial_capital: Mapped[Decimal] = mapped_column(Numeric(20, 4), nullable=False)
    cash_balance: Mapped[Decimal] = mapped_column(Numeric(20, 4), nullable=False)
    account_version: Mapped[int] = mapped_column(BigInteger, nullable=False, default=1)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=AccountStatus.ACTIVE.value, index=True
    )

    client: Mapped[Client] = relationship(back_populates="accounts")
