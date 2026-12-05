"""Trade proposal and proposed trade item models."""

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Numeric, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.core.constants import ProposalStatus, ProposalType
from src.persistence.base import Base, JSONVariant, UUIDPrimaryKeyMixin, utc_now

_PROPOSAL_TYPE_LIST = ", ".join(f"'{s.value}'" for s in ProposalType)
_PROPOSAL_STATUS_LIST = ", ".join(f"'{s.value}'" for s in ProposalStatus)


class TradeProposal(UUIDPrimaryKeyMixin, Base):
    """Strategy-generated portfolio adjustment proposal awaiting risk & compliance validation."""

    __tablename__ = "trade_proposals"
    __table_args__ = (
        Index("ix_trade_proposals_account_created", "account_id", "created_at"),
        CheckConstraint(f"proposal_type IN ({_PROPOSAL_TYPE_LIST})", name="proposal_type_valid"),
        CheckConstraint(f"status IN ({_PROPOSAL_STATUS_LIST})", name="proposal_status_valid"),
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
    strategy_execution_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("agent_executions.id"), nullable=False
    )
    policy_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("client_policies.id"), nullable=False
    )
    market_snapshot_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("market_snapshots.id"), nullable=False
    )
    proposal_type: Mapped[str] = mapped_column(String(30), nullable=False)
    status: Mapped[str] = mapped_column(
        String(30), nullable=False, default=ProposalStatus.GENERATED.value
    )
    rationale: Mapped[dict] = mapped_column(JSONVariant, nullable=False)
    target_allocation: Mapped[dict | None] = mapped_column(JSONVariant, nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    proposed_trades: Mapped[list["ProposedTrade"]] = relationship(
        back_populates="proposal", cascade="all, delete-orphan"
    )


class ProposedTrade(UUIDPrimaryKeyMixin, Base):
    """Individual proposed order inside a trade proposal."""

    __tablename__ = "proposed_trades"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="proposed_trade_qty_positive"),
        CheckConstraint("reference_price > 0", name="proposed_trade_price_positive"),
        CheckConstraint("estimated_value > 0", name="proposed_trade_value_positive"),
        CheckConstraint("estimated_fees >= 0", name="proposed_trade_fees_non_negative"),
    )

    proposal_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("trade_proposals.id"), nullable=False, index=True
    )
    asset_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("assets.id"), nullable=False
    )
    side: Mapped[str] = mapped_column(String(10), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(24, 8), nullable=False)
    reference_price: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    estimated_value: Mapped[Decimal] = mapped_column(Numeric(20, 4), nullable=False)
    estimated_fees: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    proposal: Mapped["TradeProposal"] = relationship(back_populates="proposed_trades")
