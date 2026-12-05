"""Baseline and simulation-isolated order and transaction execution models."""

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, Index, Numeric, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from src.core.constants import OrderSide, OrderStatus, OrderType
from src.persistence.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, utc_now

_ORDER_SIDE_LIST = ", ".join(f"'{s.value}'" for s in OrderSide)
_ORDER_TYPE_LIST = ", ".join(f"'{s.value}'" for s in OrderType)
_ORDER_STATUS_LIST = ", ".join(f"'{s.value}'" for s in OrderStatus)


class Order(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Baseline account order record."""

    __tablename__ = "orders"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="order_qty_positive"),
        CheckConstraint(f"side IN ({_ORDER_SIDE_LIST})", name="order_side_valid"),
        CheckConstraint(f"order_type IN ({_ORDER_TYPE_LIST})", name="order_type_valid"),
        CheckConstraint(f"status IN ({_ORDER_STATUS_LIST})", name="order_status_valid"),
    )

    proposal_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("trade_proposals.id"), nullable=False
    )
    proposed_trade_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("proposed_trades.id"), nullable=True
    )
    account_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("accounts.id"), nullable=False
    )
    asset_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("assets.id"), nullable=False
    )
    side: Mapped[str] = mapped_column(String(10), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(24, 8), nullable=False)
    order_type: Mapped[str] = mapped_column(String(20), nullable=False, default="MARKET")
    limit_price: Mapped[Decimal | None] = mapped_column(Numeric(20, 8), nullable=True)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=OrderStatus.CREATED.value
    )
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)


class Transaction(UUIDPrimaryKeyMixin, Base):
    """Baseline executed transaction record (immutable, one per order)."""

    __tablename__ = "transactions"
    __table_args__ = (
        Index("ix_transactions_account_executed", "account_id", "executed_at"),
        Index("ix_transactions_asset_sim_date", "asset_id", "simulation_date"),
        CheckConstraint("quantity > 0", name="tx_qty_positive"),
        CheckConstraint("execution_price > 0", name="tx_price_positive"),
        CheckConstraint("fees >= 0", name="tx_fees_non_negative"),
    )

    order_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("orders.id"), unique=True, nullable=False
    )
    account_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("accounts.id"), nullable=False
    )
    asset_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("assets.id"), nullable=False
    )
    transaction_type: Mapped[str] = mapped_column(String(10), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(24, 8), nullable=False)
    execution_price: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    gross_value: Mapped[Decimal] = mapped_column(Numeric(20, 4), nullable=False)
    fees: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    net_cash_change: Mapped[Decimal] = mapped_column(Numeric(20, 4), nullable=False)
    simulation_date: Mapped[date] = mapped_column(Date, nullable=False)
    executed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )


class SimulationOrder(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Simulation-isolated order record keyed by simulation_account_id."""

    __tablename__ = "simulation_orders"
    __table_args__ = (
        Index("ix_sim_orders_acct_created", "simulation_account_id", "created_at"),
        CheckConstraint("quantity > 0", name="sim_order_qty_positive"),
        CheckConstraint(f"side IN ({_ORDER_SIDE_LIST})", name="sim_order_side_valid"),
        CheckConstraint(f"order_type IN ({_ORDER_TYPE_LIST})", name="sim_order_type_valid"),
        CheckConstraint(f"status IN ({_ORDER_STATUS_LIST})", name="sim_order_status_valid"),
    )

    simulation_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("simulations.id"), nullable=False
    )
    simulation_account_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("simulation_accounts.id"), nullable=False
    )
    proposal_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("trade_proposals.id"), nullable=False
    )
    proposed_trade_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("proposed_trades.id"), nullable=True
    )
    asset_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("assets.id"), nullable=False
    )
    side: Mapped[str] = mapped_column(String(10), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(24, 8), nullable=False)
    order_type: Mapped[str] = mapped_column(String(20), nullable=False, default="MARKET")
    limit_price: Mapped[Decimal | None] = mapped_column(Numeric(20, 8), nullable=True)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=OrderStatus.CREATED.value
    )
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)


class SimulationTransaction(UUIDPrimaryKeyMixin, Base):
    """Simulation-isolated executed transaction record (immutable, one per simulation order)."""

    __tablename__ = "simulation_transactions"
    __table_args__ = (
        Index("ix_sim_tx_acct_executed", "simulation_account_id", "executed_at"),
        Index("ix_sim_tx_asset_sim_date", "asset_id", "simulation_date"),
        CheckConstraint("quantity > 0", name="sim_tx_qty_positive"),
        CheckConstraint("execution_price > 0", name="sim_tx_price_positive"),
        CheckConstraint("fees >= 0", name="sim_tx_fees_non_negative"),
    )

    simulation_order_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("simulation_orders.id"), unique=True, nullable=False
    )
    simulation_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("simulations.id"), nullable=False
    )
    simulation_account_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("simulation_accounts.id"), nullable=False
    )
    asset_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("assets.id"), nullable=False
    )
    transaction_type: Mapped[str] = mapped_column(String(10), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(24, 8), nullable=False)
    execution_price: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    gross_value: Mapped[Decimal] = mapped_column(Numeric(20, 4), nullable=False)
    fees: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    net_cash_change: Mapped[Decimal] = mapped_column(Numeric(20, 4), nullable=False)
    simulation_date: Mapped[date] = mapped_column(Date, nullable=False)
    executed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
