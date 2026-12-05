"""Append-only audit events, performance metrics, and benchmark result models."""

from datetime import date, datetime
from uuid import UUID

from sqlalchemy import BigInteger, Date, DateTime, Float, ForeignKey, Index, Integer, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from src.persistence.base import Base, JSONVariant, UUIDPrimaryKeyMixin, utc_now


class AuditEvent(Base):
    """Append-only system and financial decision audit trail."""

    __tablename__ = "audit_events"
    __table_args__ = (
        Index("ix_audit_events_correlation", "correlation_id"),
        Index("ix_audit_events_account_occurred", "account_id", "occurred_at"),
        Index("ix_audit_events_type_occurred", "event_type", "occurred_at"),
    )

    id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer(), "sqlite"), primary_key=True, autoincrement=True
    )
    simulation_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("simulations.id"), nullable=True
    )
    cycle_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("simulation_cycles.id"), nullable=True
    )
    account_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("accounts.id"), nullable=True
    )
    actor_type: Mapped[str] = mapped_column(String(30), nullable=False)
    actor_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    event_type: Mapped[str] = mapped_column(String(80), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(50), nullable=False)
    entity_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    event_data: Mapped[dict] = mapped_column(JSONVariant, nullable=False, default=dict)
    correlation_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )


class PerformanceMetric(UUIDPrimaryKeyMixin, Base):
    """Calculated portfolio and aggregate simulation performance metrics."""

    __tablename__ = "performance_metrics"
    __table_args__ = (
        Index("ix_perf_metrics_sim_acct_date", "simulation_id", "account_id", "metric_date"),
    )

    simulation_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("simulations.id"), nullable=False
    )
    account_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("accounts.id"), nullable=True
    )
    cycle_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("simulation_cycles.id"), nullable=True
    )
    metric_date: Mapped[date] = mapped_column(Date, nullable=False)
    total_return: Mapped[float | None] = mapped_column(Float, nullable=True)
    annualized_return: Mapped[float | None] = mapped_column(Float, nullable=True)
    volatility: Mapped[float | None] = mapped_column(Float, nullable=True)
    sharpe_ratio: Mapped[float | None] = mapped_column(Float, nullable=True)
    maximum_drawdown: Mapped[float | None] = mapped_column(Float, nullable=True)
    value_at_risk: Mapped[float | None] = mapped_column(Float, nullable=True)
    expected_shortfall: Mapped[float | None] = mapped_column(Float, nullable=True)
    turnover: Mapped[float | None] = mapped_column(Float, nullable=True)
    benchmark_return: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )


class BenchmarkResult(UUIDPrimaryKeyMixin, Base):
    """Recorded benchmark execution metrics and hardware metadata."""

    __tablename__ = "benchmark_results"

    simulation_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("simulations.id"), nullable=False
    )
    benchmark_name: Mapped[str] = mapped_column(String(120), nullable=False)
    baseline_configuration: Mapped[dict] = mapped_column(JSONVariant, nullable=False)
    result_metrics: Mapped[dict] = mapped_column(JSONVariant, nullable=False)
    environment_details: Mapped[dict] = mapped_column(JSONVariant, nullable=False)
    execution_time_ms: Mapped[int] = mapped_column(BigInteger, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
