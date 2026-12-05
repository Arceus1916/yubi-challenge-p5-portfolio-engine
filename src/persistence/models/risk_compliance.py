"""Risk assessment and deterministic compliance check models."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from src.core.constants import ComplianceDecision, RiskStatus, ValidationStage
from src.persistence.base import Base, JSONVariant, UUIDPrimaryKeyMixin, utc_now

_RISK_STATUS_LIST = ", ".join(f"'{s.value}'" for s in RiskStatus)
_STAGE_LIST = ", ".join(f"'{s.value}'" for s in ValidationStage)
_DECISION_LIST = ", ".join(f"'{s.value}'" for s in ComplianceDecision)


class RiskAssessment(UUIDPrimaryKeyMixin, Base):
    """Independent pre-compliance portfolio and proposed-trade risk evaluation."""

    __tablename__ = "risk_assessments"
    __table_args__ = (
        CheckConstraint(f"risk_status IN ({_RISK_STATUS_LIST})", name="risk_status_valid"),
    )

    proposal_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("trade_proposals.id"), nullable=False, index=True
    )
    agent_execution_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("agent_executions.id"), nullable=True
    )
    portfolio_volatility: Mapped[float | None] = mapped_column(Float, nullable=True)
    maximum_drawdown: Mapped[float | None] = mapped_column(Float, nullable=True)
    value_at_risk: Mapped[float | None] = mapped_column(Float, nullable=True)
    expected_shortfall: Mapped[float | None] = mapped_column(Float, nullable=True)
    concentration_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    liquidity_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    risk_status: Mapped[str] = mapped_column(String(20), nullable=False)
    risk_details: Mapped[dict] = mapped_column(JSONVariant, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )


class ComplianceCheck(UUIDPrimaryKeyMixin, Base):
    """Immutable deterministic compliance validation record (PROPOSAL and PRE_EXECUTION)."""

    __tablename__ = "compliance_checks"
    __table_args__ = (
        Index("ix_compliance_checks_proposal_created", "proposal_id", "created_at"),
        Index("ix_compliance_checks_account_decision", "account_id", "decision"),
        CheckConstraint(
            "order_id IS NULL OR simulation_order_id IS NULL",
            name="compliance_single_order_target",
        ),
        CheckConstraint("rules_evaluated >= 0", name="compliance_rules_non_negative"),
        CheckConstraint("account_version >= 0", name="compliance_acct_ver_non_negative"),
        CheckConstraint(f"validation_stage IN ({_STAGE_LIST})", name="compliance_stage_valid"),
        CheckConstraint(f"decision IN ({_DECISION_LIST})", name="compliance_decision_valid"),
    )

    proposal_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("trade_proposals.id"), nullable=False
    )
    account_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("accounts.id"), nullable=False
    )
    policy_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("client_policies.id"), nullable=False
    )
    order_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("orders.id"), nullable=True
    )
    simulation_order_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("simulation_orders.id"), nullable=True
    )
    validation_stage: Mapped[str] = mapped_column(String(30), nullable=False)
    account_version: Mapped[int] = mapped_column(BigInteger, nullable=False)
    decision: Mapped[str] = mapped_column(String(20), nullable=False)
    rules_evaluated: Mapped[int] = mapped_column(Integer, nullable=False)
    violations: Mapped[list] = mapped_column(JSONVariant, nullable=False, default=list)
    validation_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    authorization_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
