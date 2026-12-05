"""Pydantic schemas for assets, market datasets, prices, and snapshots."""

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from src.core.constants import AssetClass, DataQuality, DatasetFrequency, DatasetStatus


class AssetResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    symbol: str
    name: str
    asset_class: AssetClass
    currency: str
    exchange: str | None
    sector: str | None
    is_tradable: bool
    is_active: bool
    created_at: datetime


class DatasetImportRequest(BaseModel):
    """Import and validate a historical/sample CSV market dataset."""

    name: str = Field(min_length=2, max_length=120)
    source: str = Field(min_length=2, max_length=120)
    source_version: str | None = Field(default=None, max_length=80)
    frequency: DatasetFrequency = DatasetFrequency.DAILY
    base_currency: str = Field(default="USD", min_length=3, max_length=3)
    csv_content: str = Field(min_length=10)
    min_trading_days: int = Field(default=5, ge=1)

    @field_validator("name", "source")
    @classmethod
    def _strip_non_blank(cls, value: str) -> str:
        stripped = value.strip()
        if len(stripped) < 2:
            raise ValueError("Value must contain at least 2 non-whitespace characters")
        return stripped

    @field_validator("base_currency")
    @classmethod
    def _upper_currency(cls, value: str) -> str:
        return value.strip().upper()


class DatasetResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: UUID
    name: str
    source: str
    source_version: str | None
    file_checksum: str
    start_date: date
    end_date: date
    frequency: DatasetFrequency
    base_currency: str
    status: DatasetStatus
    metadata_json: dict | None = Field(default=None, alias="metadata_json")
    created_at: datetime


class MarketPriceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    dataset_id: UUID
    asset_id: UUID
    observation_date: date
    open_price: Decimal | None
    high_price: Decimal | None
    low_price: Decimal | None
    close_price: Decimal
    adjusted_close: Decimal | None
    volume: Decimal | None
    data_quality: DataQuality
    created_at: datetime


class MarketSnapshotResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    simulation_id: UUID
    cycle_id: UUID
    dataset_id: UUID
    market_date: date
    snapshot_hash: str
    created_at: datetime
