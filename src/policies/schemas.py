"""Pydantic schemas for versioned client investment policies."""

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from src.core.constants import (
    AssetClass,
    InvestmentObjective,
    PermissionType,
    RiskTolerance,
)


class PolicyAssetRuleInput(BaseModel):
    """Asset-level permission and allocation boundary input."""

    asset_id: UUID
    permission: PermissionType
    min_weight: Decimal = Field(default=Decimal("0"), ge=Decimal("0"), le=Decimal("1"))
    max_weight: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("1"))

    @model_validator(mode="after")
    def _default_max_weight(self) -> "PolicyAssetRuleInput":
        if self.max_weight is None:
            self.max_weight = (
                Decimal("0") if self.permission == PermissionType.RESTRICTED else Decimal("1")
            )
        return self


class PolicyClassRuleInput(BaseModel):
    """Asset-class permission and allocation boundary input."""

    asset_class: AssetClass
    permission: PermissionType
    min_weight: Decimal = Field(default=Decimal("0"), ge=Decimal("0"), le=Decimal("1"))
    max_weight: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("1"))

    @model_validator(mode="after")
    def _default_max_weight(self) -> "PolicyClassRuleInput":
        if self.max_weight is None:
            self.max_weight = (
                Decimal("0") if self.permission == PermissionType.RESTRICTED else Decimal("1")
            )
        return self


class PolicyCreateRequest(BaseModel):
    """Request payload to create a new immutable policy version."""

    objective: InvestmentObjective
    risk_tolerance: RiskTolerance
    max_portfolio_volatility: Decimal | None = Field(
        default=None, gt=Decimal("0"), le=Decimal("9999.9999")
    )
    max_drawdown: Decimal | None = Field(default=None, gt=Decimal("0"), le=Decimal("1"))
    min_liquidity_weight: Decimal = Field(ge=Decimal("0"), le=Decimal("1"))
    max_portfolio_turnover: Decimal | None = Field(
        default=None, ge=Decimal("0"), le=Decimal("9999.9999")
    )
    max_asset_concentration: Decimal = Field(gt=Decimal("0"), le=Decimal("1"))
    asset_rules: list[PolicyAssetRuleInput] = Field(default_factory=list)
    class_rules: list[PolicyClassRuleInput] = Field(default_factory=list)


class PolicyAssetRuleResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    asset_id: UUID
    permission: PermissionType
    min_weight: Decimal
    max_weight: Decimal
    created_at: datetime


class PolicyClassRuleResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    asset_class: AssetClass
    permission: PermissionType
    min_weight: Decimal
    max_weight: Decimal


class PolicyResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    client_id: UUID
    version: int
    objective: InvestmentObjective
    risk_tolerance: RiskTolerance
    max_portfolio_volatility: Decimal | None
    max_drawdown: Decimal | None
    min_liquidity_weight: Decimal
    max_portfolio_turnover: Decimal | None
    max_asset_concentration: Decimal
    effective_from: datetime
    effective_until: datetime | None
    is_active: bool
    created_at: datetime
    asset_rules: list[PolicyAssetRuleResponse] = Field(default_factory=list)
    class_rules: list[PolicyClassRuleResponse] = Field(default_factory=list)


class EffectiveAssetConstraint(BaseModel):
    """Resolved per-asset constraint honoring Backend Schema Sec. 6.3 precedence."""

    asset_id: UUID
    symbol: str
    asset_class: AssetClass
    is_allowed: bool
    min_weight: Decimal
    max_weight: Decimal
    restriction_reason: str | None = None
