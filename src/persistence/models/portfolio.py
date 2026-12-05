"""Baseline portfolio holdings, historical snapshots, and baseline cash ledger."""

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Numeric,
    String,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from src.persistence.base import Base, UUIDPrimaryKeyMixin, utc_now


class PortfolioHolding(UUIDPrimaryKeyMixin, Base):
    """Baseline (non-simulation) account asset holding."""

    __tablename__ = "portfolio_holdings"
    __table_args__ = (
        UniqueConstraint("account_id", "asset_id", name="uq_portfolio_holdings_account_asset"),
        CheckConstraint("quantity >= 0", name="holding_qty_non_negative"),
        CheckConstraint("average_cost >= 0", name="holding_avg_cost_non_negative"),
    )

    account_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("accounts.id"), nullable=False
    )
    asset_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("assets.id"), nullable=False
    )
    quantity: Mapped[Decimal] = mapped_column(Numeric(24, 8), nullable=False)
    average_cost: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )


class PortfolioSnapshot(UUIDPrimaryKeyMixin, Base):
    """Point-in-time historical portfolio valuation per account and simulation cycle."""

    __tablename__ = "portfolio_snapshots"
    __table_args__ = (
        UniqueConstraint("account_id", "cycle_id", name="uq_portfolio_snapshots_account_cycle"),
        Index("ix_portfolio_snapshots_account_date", "account_id", "snapshot_date"),
        Index("ix_portfolio_snapshots_sim_cycle", "simulation_id", "cycle_id"),
        CheckConstraint("cash_balance >= 0", name="snapshot_cash_non_negative"),
        CheckConstraint("holdings_value >= 0", name="snapshot_holdings_non_negative"),
        CheckConstraint("total_value >= 0", name="snapshot_total_non_negative"),
    )

    account_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("accounts.id"), nullable=False
    )
    simulation_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("simulations.id"), nullable=False
    )
    cycle_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("simulation_cycles.id"), nullable=False
    )
    snapshot_date: Mapped[date] = mapped_column(Date, nullable=False)
    cash_balance: Mapped[Decimal] = mapped_column(Numeric(20, 4), nullable=False)
    holdings_value: Mapped[Decimal] = mapped_column(Numeric(20, 4), nullable=False)
    total_value: Mapped[Decimal] = mapped_column(Numeric(20, 4), nullable=False)
    portfolio_return: Mapped[float | None] = mapped_column(Float, nullable=True)
    cumulative_return: Mapped[float | None] = mapped_column(Float, nullable=True)
    drawdown: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )


class PortfolioSnapshotHolding(UUIDPrimaryKeyMixin, Base):
    """Asset position detail inside a historical portfolio snapshot."""

    __tablename__ = "portfolio_snapshot_holdings"
    __table_args__ = (
        UniqueConstraint(
            "portfolio_snapshot_id", "asset_id", name="uq_snapshot_holdings_snapshot_asset"
        ),
        CheckConstraint("quantity >= 0", name="snapshot_holding_qty_non_negative"),
        CheckConstraint("market_price > 0", name="snapshot_holding_price_positive"),
        CheckConstraint("market_value >= 0", name="snapshot_holding_value_non_negative"),
        CheckConstraint(
            "allocation_weight >= 0 AND allocation_weight <= 1",
            name="snapshot_holding_weight_range",
        ),
    )

    portfolio_snapshot_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("portfolio_snapshots.id"), nullable=False, index=True
    )
    asset_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("assets.id"), nullable=False
    )
    quantity: Mapped[Decimal] = mapped_column(Numeric(24, 8), nullable=False)
    market_price: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    market_value: Mapped[Decimal] = mapped_column(Numeric(20, 4), nullable=False)
    allocation_weight: Mapped[Decimal] = mapped_column(Numeric(12, 10), nullable=False)


class CashLedger(UUIDPrimaryKeyMixin, Base):
    """Append-only baseline account cash ledger."""

    __tablename__ = "cash_ledger"
    __table_args__ = (
        Index("ix_cash_ledger_account_created", "account_id", "created_at"),
        CheckConstraint("balance_after >= 0", name="cash_ledger_balance_non_negative"),
    )

    account_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("accounts.id"), nullable=False
    )
    transaction_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("transactions.id"), nullable=True
    )
    entry_type: Mapped[str] = mapped_column(String(30), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(20, 4), nullable=False)
    balance_after: Mapped[Decimal] = mapped_column(Numeric(20, 4), nullable=False)
    reference_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
