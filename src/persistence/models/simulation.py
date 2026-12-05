"""Simulation runs, cycles, and completely isolated simulation account state/holdings/ledger."""

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from src.core.constants import CycleStatus, SimulationAccountStatus, SimulationStatus
from src.persistence.base import Base, JSONVariant, UUIDPrimaryKeyMixin, utc_now

_SIM_STATUS_LIST = ", ".join(f"'{s.value}'" for s in SimulationStatus)


class Simulation(UUIDPrimaryKeyMixin, Base):
    """Simulation configuration and lifecycle state."""

    __tablename__ = "simulations"
    __table_args__ = (
        CheckConstraint("end_date > start_date", name="simulation_dates_ordered"),
        CheckConstraint(f"status IN ({_SIM_STATUS_LIST})", name="simulation_status_valid"),
    )

    name: Mapped[str] = mapped_column(String(120), nullable=False)
    dataset_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("market_datasets.id"), nullable=False
    )
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    evaluation_frequency: Mapped[str] = mapped_column(String(20), nullable=False)
    base_currency: Mapped[str] = mapped_column(String(3), nullable=False, default="USD")
    random_seed: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=SimulationStatus.CREATED.value
    )
    configuration: Mapped[dict] = mapped_column(JSONVariant, nullable=False, default=dict)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )


class SimulationAccount(UUIDPrimaryKeyMixin, Base):
    """Account participation binding within a specific simulation run."""

    __tablename__ = "simulation_accounts"
    __table_args__ = (
        UniqueConstraint("simulation_id", "account_id", name="uq_simulation_accounts_sim_acct"),
        CheckConstraint("initial_cash >= 0", name="sim_initial_cash_non_negative"),
    )

    simulation_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("simulations.id"), nullable=False
    )
    account_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("accounts.id"), nullable=False
    )
    initial_cash: Mapped[Decimal] = mapped_column(Numeric(20, 4), nullable=False)
    initial_policy_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("client_policies.id"), nullable=False
    )
    initial_state_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=SimulationAccountStatus.PENDING.value
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )


class SimulationCycle(UUIDPrimaryKeyMixin, Base):
    """Single chronological evaluation cycle within a simulation."""

    __tablename__ = "simulation_cycles"
    __table_args__ = (
        UniqueConstraint("simulation_id", "cycle_number", name="uq_sim_cycles_number"),
        UniqueConstraint("simulation_id", "market_date", name="uq_sim_cycles_date"),
        Index("ix_simulation_cycles_sim_num", "simulation_id", "cycle_number"),
        CheckConstraint("cycle_number >= 1", name="cycle_number_positive"),
        CheckConstraint("accounts_processed >= 0", name="accounts_processed_non_negative"),
        CheckConstraint("accounts_failed >= 0", name="accounts_failed_non_negative"),
    )

    simulation_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("simulations.id"), nullable=False
    )
    cycle_number: Mapped[int] = mapped_column(Integer, nullable=False)
    market_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=CycleStatus.PENDING.value
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    accounts_processed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    accounts_failed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )


class SimulationAccountState(UUIDPrimaryKeyMixin, Base):
    """Isolated mutable cash & checkpoint state for an account inside one simulation."""

    __tablename__ = "simulation_account_states"
    __table_args__ = (
        CheckConstraint("cash_balance >= 0", name="sim_state_cash_non_negative"),
        CheckConstraint("state_version >= 0", name="sim_state_version_non_negative"),
        CheckConstraint("last_completed_cycle >= 0", name="sim_last_cycle_non_negative"),
    )

    simulation_account_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("simulation_accounts.id"),
        unique=True,
        nullable=False,
        index=True,
    )
    cash_balance: Mapped[Decimal] = mapped_column(Numeric(20, 4), nullable=False)
    state_version: Mapped[int] = mapped_column(BigInteger, nullable=False, default=1)
    last_completed_cycle: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )


class SimulationHolding(UUIDPrimaryKeyMixin, Base):
    """Isolated simulation asset holding keyed by simulation_account_id."""

    __tablename__ = "simulation_holdings"
    __table_args__ = (
        UniqueConstraint("simulation_account_id", "asset_id", name="uq_sim_holdings_acct_asset"),
        CheckConstraint("quantity >= 0", name="sim_holding_qty_non_negative"),
        CheckConstraint("average_cost >= 0", name="sim_holding_avg_cost_non_negative"),
    )

    simulation_account_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("simulation_accounts.id"), nullable=False, index=True
    )
    asset_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("assets.id"), nullable=False
    )
    quantity: Mapped[Decimal] = mapped_column(Numeric(24, 8), nullable=False)
    average_cost: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )


class SimulationCashLedger(UUIDPrimaryKeyMixin, Base):
    """Append-only cash ledger scoped strictly to an isolated simulation account."""

    __tablename__ = "simulation_cash_ledger"
    __table_args__ = (
        Index("ix_sim_cash_ledger_acct_created", "simulation_account_id", "created_at"),
        CheckConstraint("balance_after >= 0", name="sim_ledger_balance_non_negative"),
    )

    simulation_account_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("simulation_accounts.id"), nullable=False
    )
    simulation_transaction_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("simulation_transactions.id"), nullable=True
    )
    entry_type: Mapped[str] = mapped_column(String(30), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(20, 4), nullable=False)
    balance_after: Mapped[Decimal] = mapped_column(Numeric(20, 4), nullable=False)
    reference_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
