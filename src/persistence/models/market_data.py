"""Asset universe, historical datasets, market prices, and immutable cycle snapshots."""

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    Boolean,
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

from src.core.constants import DataQuality, DatasetStatus
from src.persistence.base import Base, JSONVariant, UUIDPrimaryKeyMixin, utc_now


class Asset(UUIDPrimaryKeyMixin, Base):
    """Tradable financial instrument metadata."""

    __tablename__ = "assets"

    symbol: Mapped[str] = mapped_column(String(32), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    asset_class: Mapped[str] = mapped_column(String(40), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="USD")
    exchange: Mapped[str | None] = mapped_column(String(50), nullable=True)
    sector: Mapped[str | None] = mapped_column(String(80), nullable=True)
    is_tradable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )


class MarketDataset(UUIDPrimaryKeyMixin, Base):
    """Imported historical or synthetic market dataset metadata."""

    __tablename__ = "market_datasets"
    __table_args__ = (CheckConstraint("end_date >= start_date", name="dataset_dates_ordered"),)

    name: Mapped[str] = mapped_column(String(120), nullable=False)
    source: Mapped[str] = mapped_column(String(120), nullable=False)
    source_version: Mapped[str | None] = mapped_column(String(80), nullable=True)
    file_checksum: Mapped[str] = mapped_column(String(128), nullable=False)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    frequency: Mapped[str] = mapped_column(String(20), nullable=False)
    base_currency: Mapped[str] = mapped_column(String(3), nullable=False, default="USD")
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=DatasetStatus.LOADED.value
    )
    metadata_json: Mapped[dict | None] = mapped_column("metadata", JSONVariant, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )


class MarketPrice(Base):
    """Historical asset price observation."""

    __tablename__ = "market_prices"
    __table_args__ = (
        UniqueConstraint("dataset_id", "asset_id", "observation_date", name="uq_market_price_obs"),
        Index("ix_market_prices_asset_date", "asset_id", "observation_date"),
        Index("ix_market_prices_dataset_date", "dataset_id", "observation_date"),
        CheckConstraint("close_price > 0", name="close_price_positive"),
        CheckConstraint("open_price IS NULL OR open_price > 0", name="open_price_positive"),
        CheckConstraint("high_price IS NULL OR high_price > 0", name="high_price_positive"),
        CheckConstraint("low_price IS NULL OR low_price > 0", name="low_price_positive"),
        CheckConstraint(
            "adjusted_close IS NULL OR adjusted_close > 0", name="adjusted_close_positive"
        ),
        CheckConstraint(
            "high_price IS NULL OR low_price IS NULL OR high_price >= low_price",
            name="high_gte_low",
        ),
        CheckConstraint("volume IS NULL OR volume >= 0", name="volume_non_negative"),
    )

    id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer(), "sqlite"), primary_key=True, autoincrement=True
    )
    dataset_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("market_datasets.id"), nullable=False
    )
    asset_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("assets.id"), nullable=False
    )
    observation_date: Mapped[date] = mapped_column(Date, nullable=False)
    open_price: Mapped[Decimal | None] = mapped_column(Numeric(20, 8), nullable=True)
    high_price: Mapped[Decimal | None] = mapped_column(Numeric(20, 8), nullable=True)
    low_price: Mapped[Decimal | None] = mapped_column(Numeric(20, 8), nullable=True)
    close_price: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    adjusted_close: Mapped[Decimal | None] = mapped_column(Numeric(20, 8), nullable=True)
    volume: Mapped[Decimal | None] = mapped_column(Numeric(24, 4), nullable=True)
    data_quality: Mapped[str] = mapped_column(
        String(20), nullable=False, default=DataQuality.VALID.value
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )


class MarketSnapshot(UUIDPrimaryKeyMixin, Base):
    """Immutable market snapshot bound to a simulation cycle."""

    __tablename__ = "market_snapshots"
    __table_args__ = (
        Index("ix_market_snapshots_sim_date", "simulation_id", "market_date"),
        UniqueConstraint("cycle_id", name="uq_market_snapshots_cycle"),
    )

    simulation_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("simulations.id"), nullable=False
    )
    cycle_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("simulation_cycles.id"), nullable=False
    )
    dataset_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("market_datasets.id"), nullable=False
    )
    market_date: Mapped[date] = mapped_column(Date, nullable=False)
    snapshot_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
