"""Domain enums, state machines, and numerical conventions."""

from decimal import Decimal
from enum import StrEnum


class ClientStatus(StrEnum):
    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"


class AccountStatus(StrEnum):
    ACTIVE = "ACTIVE"
    SUSPENDED = "SUSPENDED"
    CLOSED = "CLOSED"


class InvestmentObjective(StrEnum):
    GROWTH = "GROWTH"
    INCOME = "INCOME"
    PRESERVATION = "PRESERVATION"
    BALANCED = "BALANCED"


class RiskTolerance(StrEnum):
    CONSERVATIVE = "CONSERVATIVE"
    MODERATE = "MODERATE"
    AGGRESSIVE = "AGGRESSIVE"


class AssetClass(StrEnum):
    EQUITY = "EQUITY"
    GOVERNMENT_BOND = "GOVERNMENT_BOND"
    CORPORATE_BOND = "CORPORATE_BOND"
    ETF = "ETF"
    COMMODITY = "COMMODITY"
    CASH_EQUIVALENT = "CASH_EQUIVALENT"
    OTHER = "OTHER"


class PermissionType(StrEnum):
    ALLOWED = "ALLOWED"
    RESTRICTED = "RESTRICTED"


class DatasetFrequency(StrEnum):
    DAILY = "DAILY"
    WEEKLY = "WEEKLY"
    MONTHLY = "MONTHLY"


class DatasetStatus(StrEnum):
    LOADED = "LOADED"
    VALIDATED = "VALIDATED"
    REJECTED = "REJECTED"


class DataQuality(StrEnum):
    VALID = "VALID"
    STALE = "STALE"
    INVALID = "INVALID"


class CashEntryType(StrEnum):
    INITIAL_FUNDING = "INITIAL_FUNDING"
    BUY = "BUY"
    SELL = "SELL"
    FEE = "FEE"
    ADJUSTMENT = "ADJUSTMENT"


class SimulationStatus(StrEnum):
    CREATED = "CREATED"
    VALIDATING = "VALIDATING"
    READY = "READY"
    RUNNING = "RUNNING"
    PAUSED = "PAUSED"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    RECOVERABLE = "RECOVERABLE"
    STOPPED = "STOPPED"


class SimulationAccountStatus(StrEnum):
    PENDING = "PENDING"
    ACTIVE = "ACTIVE"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class CycleStatus(StrEnum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class AgentType(StrEnum):
    DETERMINISTIC = "DETERMINISTIC"
    LLM_ASSISTED = "LLM_ASSISTED"
    HYBRID = "HYBRID"


class AgentExecutionStatus(StrEnum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"
    TIMEOUT = "TIMEOUT"


class ProposalType(StrEnum):
    INITIAL = "INITIAL"
    REBALANCE = "REBALANCE"
    HOLD = "HOLD"


class ProposalStatus(StrEnum):
    GENERATED = "GENERATED"
    RISK_REJECTED = "RISK_REJECTED"
    COMPLIANCE_REJECTED = "COMPLIANCE_REJECTED"
    APPROVED = "APPROVED"
    EXECUTED = "EXECUTED"
    EXPIRED = "EXPIRED"


class RiskStatus(StrEnum):
    PASS = "PASS"
    FAIL = "FAIL"
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"


class ValidationStage(StrEnum):
    PROPOSAL = "PROPOSAL"
    PRE_EXECUTION = "PRE_EXECUTION"


class ComplianceDecision(StrEnum):
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class OrderSide(StrEnum):
    BUY = "BUY"
    SELL = "SELL"


class OrderType(StrEnum):
    MARKET = "MARKET"
    LIMIT = "LIMIT"


class OrderStatus(StrEnum):
    CREATED = "CREATED"
    APPROVED = "APPROVED"
    EXECUTED = "EXECUTED"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"


class ActorType(StrEnum):
    AGENT = "AGENT"
    SYSTEM = "SYSTEM"
    USER = "USER"


# Explicit state transition graphs (Appflow Sec. 7 & GEMINI.md Sec. 8.3)
ALLOWED_SIMULATION_TRANSITIONS: dict[SimulationStatus, frozenset[SimulationStatus]] = {
    SimulationStatus.CREATED: frozenset({SimulationStatus.VALIDATING, SimulationStatus.FAILED}),
    SimulationStatus.VALIDATING: frozenset({SimulationStatus.READY, SimulationStatus.FAILED}),
    SimulationStatus.READY: frozenset({SimulationStatus.RUNNING, SimulationStatus.STOPPED}),
    SimulationStatus.RUNNING: frozenset(
        {
            SimulationStatus.PAUSED,
            SimulationStatus.COMPLETED,
            SimulationStatus.FAILED,
            SimulationStatus.STOPPED,
        }
    ),
    SimulationStatus.PAUSED: frozenset({SimulationStatus.RUNNING, SimulationStatus.STOPPED}),
    SimulationStatus.FAILED: frozenset({SimulationStatus.RECOVERABLE}),
    SimulationStatus.RECOVERABLE: frozenset({SimulationStatus.RUNNING, SimulationStatus.STOPPED}),
    SimulationStatus.COMPLETED: frozenset(),
    SimulationStatus.STOPPED: frozenset(),
}

ALLOWED_PROPOSAL_TRANSITIONS: dict[ProposalStatus, frozenset[ProposalStatus]] = {
    ProposalStatus.GENERATED: frozenset(
        {
            ProposalStatus.RISK_REJECTED,
            ProposalStatus.COMPLIANCE_REJECTED,
            ProposalStatus.APPROVED,
            ProposalStatus.EXPIRED,
        }
    ),
    ProposalStatus.APPROVED: frozenset(
        {
            ProposalStatus.EXECUTED,
            ProposalStatus.COMPLIANCE_REJECTED,
            ProposalStatus.EXPIRED,
        }
    ),
    ProposalStatus.RISK_REJECTED: frozenset(),
    ProposalStatus.COMPLIANCE_REJECTED: frozenset(),
    ProposalStatus.EXECUTED: frozenset(),
    ProposalStatus.EXPIRED: frozenset(),
}

ALLOWED_ORDER_TRANSITIONS: dict[OrderStatus, frozenset[OrderStatus]] = {
    OrderStatus.CREATED: frozenset(
        {OrderStatus.APPROVED, OrderStatus.REJECTED, OrderStatus.CANCELLED}
    ),
    OrderStatus.APPROVED: frozenset(
        {OrderStatus.EXECUTED, OrderStatus.REJECTED, OrderStatus.CANCELLED}
    ),
    OrderStatus.EXECUTED: frozenset(),
    OrderStatus.REJECTED: frozenset(),
    OrderStatus.CANCELLED: frozenset(),
}

# Quantitative & Financial Constants
# Note: Analytics constants (annualized rate, trading days) are used only in
# floating-point statistical/risk computations, never for monetary accounting.
TRADING_DAYS_PER_YEAR: int = 252
DEFAULT_RISK_FREE_RATE_ANNUAL: float = 0.02
WEIGHT_SUM_TOLERANCE: Decimal = Decimal("0.0001")
CASH_RECONCILIATION_TOLERANCE: Decimal = Decimal("0.01")
MIN_ORDER_VALUE_DEFAULT: Decimal = Decimal("50.0000")
