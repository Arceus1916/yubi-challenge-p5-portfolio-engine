"""Versioned investment policy and rule models."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.persistence.base import Base, UUIDPrimaryKeyMixin, utc_now

if TYPE_CHECKING:
    from src.persistence.models.client import Client


class ClientPolicy(UUIDPrimaryKeyMixin, Base):
    """Immutable versioned client investment policy."""

    __tablename__ = "client_policies"
    __table_args__ = (
        UniqueConstraint("client_id", "version", name="uq_client_policies_client_version"),
        Index(
            "ix_client_policies_one_active",
            "client_id",
            unique=True,
            postgresql_where=text("is_active = true"),
            sqlite_where=text("is_active = 1"),
        ),
        Index("ix_client_policies_client_active", "client_id", "is_active"),
        CheckConstraint("version >= 1", name="policy_version_positive"),
        CheckConstraint(
            "min_liquidity_weight >= 0 AND min_liquidity_weight <= 1",
            name="min_liquidity_range",
        ),
        CheckConstraint(
            "max_asset_concentration > 0 AND max_asset_concentration <= 1",
            name="max_concentration_range",
        ),
        CheckConstraint(
            "max_portfolio_volatility IS NULL OR max_portfolio_volatility > 0",
            name="max_vol_positive",
        ),
        CheckConstraint(
            "max_drawdown IS NULL OR (max_drawdown > 0 AND max_drawdown <= 1)",
            name="max_drawdown_range",
        ),
        CheckConstraint(
            "max_portfolio_turnover IS NULL OR max_portfolio_turnover >= 0",
            name="max_turnover_non_negative",
        ),
    )

    client_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("clients.id"), nullable=False
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    objective: Mapped[str] = mapped_column(String(40), nullable=False)
    risk_tolerance: Mapped[str] = mapped_column(String(20), nullable=False)
    max_portfolio_volatility: Mapped[Decimal | None] = mapped_column(Numeric(12, 8), nullable=True)
    max_drawdown: Mapped[Decimal | None] = mapped_column(Numeric(12, 8), nullable=True)
    min_liquidity_weight: Mapped[Decimal] = mapped_column(Numeric(12, 10), nullable=False)
    max_portfolio_turnover: Mapped[Decimal | None] = mapped_column(Numeric(12, 8), nullable=True)
    max_asset_concentration: Mapped[Decimal] = mapped_column(Numeric(12, 10), nullable=False)
    effective_from: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    effective_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    client: Mapped[Client] = relationship(back_populates="policies")
    asset_rules: Mapped[list[PolicyAssetRule]] = relationship(
        back_populates="policy", cascade="all, delete-orphan"
    )
    class_rules: Mapped[list[PolicyClassRule]] = relationship(
        back_populates="policy", cascade="all, delete-orphan"
    )


class PolicyAssetRule(UUIDPrimaryKeyMixin, Base):
    """Asset-level permission and allocation boundaries."""

    __tablename__ = "policy_asset_rules"
    __table_args__ = (
        UniqueConstraint("policy_id", "asset_id", name="uq_policy_asset_rules_policy_asset"),
        CheckConstraint("min_weight >= 0", name="asset_min_weight_non_negative"),
        CheckConstraint("max_weight <= 1", name="asset_max_weight_lte_one"),
        CheckConstraint("min_weight <= max_weight", name="asset_min_lte_max"),
    )

    policy_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("client_policies.id"), nullable=False, index=True
    )
    asset_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("assets.id"), nullable=False
    )
    permission: Mapped[str] = mapped_column(String(20), nullable=False)
    min_weight: Mapped[Decimal] = mapped_column(
        Numeric(12, 10), nullable=False, default=Decimal("0")
    )
    max_weight: Mapped[Decimal] = mapped_column(
        Numeric(12, 10), nullable=False, default=Decimal("1")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    policy: Mapped[ClientPolicy] = relationship(back_populates="asset_rules")


class PolicyClassRule(UUIDPrimaryKeyMixin, Base):
    """Asset-class permission and allocation boundaries."""

    __tablename__ = "policy_class_rules"
    __table_args__ = (
        UniqueConstraint("policy_id", "asset_class", name="uq_policy_class_rules_policy_class"),
        CheckConstraint("min_weight >= 0", name="class_min_weight_non_negative"),
        CheckConstraint("max_weight <= 1", name="class_max_weight_lte_one"),
        CheckConstraint("min_weight <= max_weight", name="class_min_lte_max"),
    )

    policy_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("client_policies.id"), nullable=False, index=True
    )
    asset_class: Mapped[str] = mapped_column(String(40), nullable=False)
    permission: Mapped[str] = mapped_column(String(20), nullable=False)
    min_weight: Mapped[Decimal] = mapped_column(
        Numeric(12, 10), nullable=False, default=Decimal("0")
    )
    max_weight: Mapped[Decimal] = mapped_column(
        Numeric(12, 10), nullable=False, default=Decimal("1")
    )

    policy: Mapped[ClientPolicy] = relationship(back_populates="class_rules")
