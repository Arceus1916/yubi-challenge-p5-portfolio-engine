"""Pydantic schemas for client accounts, profiles, and client detail responses."""

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from src.core.constants import (
    AccountStatus,
    ClientStatus,
    InvestmentObjective,
    RiskTolerance,
)
from src.policies.schemas import PolicyCreateRequest, PolicyResponse


class ClientProfileInput(BaseModel):
    """Descriptive investment profile input."""

    investment_objective: InvestmentObjective
    risk_tolerance: RiskTolerance
    investment_horizon_months: int = Field(gt=0, le=600)
    liquidity_requirement: Decimal = Field(ge=Decimal("0"), le=Decimal("1"))
    investment_experience: str | None = Field(default=None, max_length=30)


class ClientCreateRequest(BaseModel):
    """Create a client, descriptive profile, funded account, and initial policy v1."""

    client_code: str = Field(min_length=2, max_length=32)
    display_name: str = Field(min_length=2, max_length=120)
    email: str | None = Field(default=None, max_length=255)
    account_code: str = Field(min_length=2, max_length=32)
    account_type: str = Field(default="DISCRETIONARY", max_length=30)
    base_currency: str = Field(default="USD", min_length=3, max_length=3)
    initial_capital: Decimal = Field(ge=Decimal("0"))
    profile: ClientProfileInput
    initial_policy: PolicyCreateRequest

    @field_validator("client_code", "display_name", "account_code", "account_type")
    @classmethod
    def _strip_and_validate_non_blank(cls, value: str) -> str:
        stripped = value.strip()
        if len(stripped) < 2:
            raise ValueError("Value must contain at least 2 non-whitespace characters")
        return stripped


class ClientProfileResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    client_id: UUID
    investment_objective: InvestmentObjective
    risk_tolerance: RiskTolerance
    investment_horizon_months: int
    liquidity_requirement: Decimal
    investment_experience: str | None
    created_at: datetime
    updated_at: datetime


class AccountResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    client_id: UUID
    account_code: str
    account_type: str
    base_currency: str
    initial_capital: Decimal
    cash_balance: Decimal
    account_version: int
    status: AccountStatus
    created_at: datetime
    updated_at: datetime


class ClientSummaryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    client_code: str
    display_name: str
    status: ClientStatus
    created_at: datetime
    updated_at: datetime
    profile: ClientProfileResponse | None = None
    primary_account: AccountResponse | None = None
    active_policy_version: int | None = None


class ClientDetailResponse(BaseModel):
    client: ClientSummaryResponse
    accounts: list[AccountResponse]
    active_policy: PolicyResponse | None
    policy_versions_count: int


class ClientListResponse(BaseModel):
    total: int
    items: list[ClientSummaryResponse]
