"""Pydantic schemas for simulation configuration, initialization, and status."""

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from src.core.constants import (
    DatasetFrequency,
    SimulationAccountStatus,
    SimulationStatus,
)


class SimulationCreateRequest(BaseModel):
    """Configuration payload to create and initialize an isolated simulation run."""

    name: str = Field(min_length=2, max_length=120)
    dataset_id: UUID
    start_date: date
    end_date: date
    evaluation_frequency: DatasetFrequency = DatasetFrequency.MONTHLY
    base_currency: str = Field(default="USD", min_length=3, max_length=3)
    random_seed: int | None = Field(default=42)
    account_ids: list[UUID] | None = Field(
        default=None,
        description=(
            "Specific account IDs to include; if omitted, all ACTIVE accounts are included."
        ),
    )
    benchmark_symbol: str = Field(default="SPY", min_length=1, max_length=32)
    commission_bps: int = Field(default=5, ge=0, le=500)
    slippage_bps: int = Field(default=5, ge=0, le=500)
    lookback_days: int = Field(default=60, ge=10, le=504)
    rebalance_threshold: float = Field(default=0.03, gt=0.0, le=0.5)

    @field_validator("name")
    @classmethod
    def _strip_name(cls, value: str) -> str:
        stripped = value.strip()
        if len(stripped) < 2:
            raise ValueError("Simulation name must contain at least 2 non-whitespace characters")
        return stripped

    @field_validator("benchmark_symbol")
    @classmethod
    def _strip_benchmark(cls, value: str) -> str:
        stripped = value.strip().upper()
        if not stripped:
            raise ValueError("benchmark_symbol cannot be blank")
        return stripped

    @field_validator("base_currency")
    @classmethod
    def _upper_currency(cls, value: str) -> str:
        return value.strip().upper()


class SimulationAccountSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    simulation_id: UUID
    account_id: UUID
    initial_cash: Decimal
    initial_policy_id: UUID
    initial_state_hash: str
    status: SimulationAccountStatus
    created_at: datetime


class SimulationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    dataset_id: UUID
    start_date: date
    end_date: date
    evaluation_frequency: DatasetFrequency
    base_currency: str
    random_seed: int | None
    status: SimulationStatus
    configuration: dict
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime
    account_count: int = 0
    total_cycles: int = 0


class SimulationDetailResponse(BaseModel):
    simulation: SimulationResponse
    accounts: list[SimulationAccountSummary]
