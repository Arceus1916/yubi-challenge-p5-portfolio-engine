"""Client identity and investment profile models."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, Numeric, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.core.constants import ClientStatus
from src.persistence.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, utc_now

if TYPE_CHECKING:
    from src.persistence.models.account import Account
    from src.persistence.models.client_policy import ClientPolicy


class Client(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Registered investment client identity."""

    __tablename__ = "clients"

    client_code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False, index=True)
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=ClientStatus.ACTIVE.value
    )

    profile: Mapped[ClientProfile | None] = relationship(
        back_populates="client", uselist=False, cascade="all, delete-orphan"
    )
    accounts: Mapped[list[Account]] = relationship(back_populates="client")
    policies: Mapped[list[ClientPolicy]] = relationship(back_populates="client")


class ClientProfile(UUIDPrimaryKeyMixin, Base):
    """Descriptive investment profile per client."""

    __tablename__ = "client_profiles"
    __table_args__ = (
        CheckConstraint("investment_horizon_months > 0", name="horizon_positive"),
        CheckConstraint(
            "liquidity_requirement >= 0 AND liquidity_requirement <= 1",
            name="liquidity_requirement_range",
        ),
    )

    client_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("clients.id"), unique=True, nullable=False
    )
    investment_objective: Mapped[str] = mapped_column(String(40), nullable=False)
    risk_tolerance: Mapped[str] = mapped_column(String(20), nullable=False)
    investment_horizon_months: Mapped[int] = mapped_column(Integer, nullable=False)
    liquidity_requirement: Mapped[Decimal] = mapped_column(Numeric(12, 6), nullable=False)
    investment_experience: Mapped[str | None] = mapped_column(String(30), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )

    client: Mapped[Client] = relationship(back_populates="profile")
