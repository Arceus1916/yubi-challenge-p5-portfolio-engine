"""Multi-agent registry, execution history, and task dependency models."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from src.core.constants import AgentExecutionStatus
from src.persistence.base import Base, JSONVariant, UUIDPrimaryKeyMixin, utc_now


class AgentDefinition(UUIDPrimaryKeyMixin, Base):
    """Registered specialist agent definition."""

    __tablename__ = "agent_definitions"

    agent_code: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    responsibility: Mapped[str] = mapped_column(Text, nullable=False)
    agent_type: Mapped[str] = mapped_column(String(30), nullable=False)
    version: Mapped[str] = mapped_column(String(40), nullable=False)
    is_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )


class AgentExecution(UUIDPrimaryKeyMixin, Base):
    """Recorded execution of a specialist agent task."""

    __tablename__ = "agent_executions"
    __table_args__ = (
        Index("ix_agent_executions_cycle_status", "cycle_id", "status"),
        Index("ix_agent_executions_account_created", "account_id", "created_at"),
    )

    agent_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("agent_definitions.id"), nullable=False
    )
    simulation_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("simulations.id"), nullable=False
    )
    cycle_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("simulation_cycles.id"), nullable=False
    )
    account_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("accounts.id"), nullable=True
    )
    task_type: Mapped[str] = mapped_column(String(60), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=AgentExecutionStatus.PENDING.value
    )
    input_data: Mapped[dict] = mapped_column(JSONVariant, nullable=False)
    output_data: Mapped[dict | None] = mapped_column(JSONVariant, nullable=True)
    error_details: Mapped[dict | None] = mapped_column(JSONVariant, nullable=True)
    execution_time_ms: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )


class AgentTaskDependency(UUIDPrimaryKeyMixin, Base):
    """Explicit DAG edge between agent task executions."""

    __tablename__ = "agent_task_dependencies"
    __table_args__ = (
        UniqueConstraint(
            "execution_id", "depends_on_execution_id", name="uq_agent_task_deps_pair"
        ),
        CheckConstraint(
            "execution_id <> depends_on_execution_id", name="no_self_dependency"
        ),
    )

    execution_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("agent_executions.id"), nullable=False
    )
    depends_on_execution_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("agent_executions.id"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
