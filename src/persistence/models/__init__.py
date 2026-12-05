"""Re-export all ORM models so Alembic and SQLAlchemy metadata register every table."""

from src.persistence.models.account import Account
from src.persistence.models.agent import AgentDefinition, AgentExecution, AgentTaskDependency
from src.persistence.models.audit_performance import (
    AuditEvent,
    BenchmarkResult,
    PerformanceMetric,
)
from src.persistence.models.client import Client, ClientProfile
from src.persistence.models.client_policy import ClientPolicy, PolicyAssetRule, PolicyClassRule
from src.persistence.models.execution import (
    Order,
    SimulationOrder,
    SimulationTransaction,
    Transaction,
)
from src.persistence.models.market_data import Asset, MarketDataset, MarketPrice, MarketSnapshot
from src.persistence.models.portfolio import (
    CashLedger,
    PortfolioHolding,
    PortfolioSnapshot,
    PortfolioSnapshotHolding,
)
from src.persistence.models.proposal import ProposedTrade, TradeProposal
from src.persistence.models.risk_compliance import ComplianceCheck, RiskAssessment
from src.persistence.models.simulation import (
    Simulation,
    SimulationAccount,
    SimulationAccountState,
    SimulationCashLedger,
    SimulationCycle,
    SimulationHolding,
)

__all__ = [
    "Account",
    "AgentDefinition",
    "AgentExecution",
    "AgentTaskDependency",
    "Asset",
    "AuditEvent",
    "BenchmarkResult",
    "CashLedger",
    "Client",
    "ClientPolicy",
    "ClientProfile",
    "ComplianceCheck",
    "MarketDataset",
    "MarketPrice",
    "MarketSnapshot",
    "Order",
    "PerformanceMetric",
    "PolicyAssetRule",
    "PolicyClassRule",
    "PortfolioHolding",
    "PortfolioSnapshot",
    "PortfolioSnapshotHolding",
    "ProposedTrade",
    "RiskAssessment",
    "Simulation",
    "SimulationAccount",
    "SimulationAccountState",
    "SimulationCashLedger",
    "SimulationCycle",
    "SimulationHolding",
    "SimulationOrder",
    "SimulationTransaction",
    "TradeProposal",
    "Transaction",
]
