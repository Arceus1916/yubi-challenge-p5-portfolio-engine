"""Market data repository and temporal-safe price queries."""

from datetime import date
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.core.constants import DataQuality
from src.persistence.models.market_data import (
    Asset,
    MarketDataset,
    MarketPrice,
    MarketSnapshot,
)


class MarketDataRepository:
    """Data access layer for assets, datasets, prices, and snapshots."""

    @staticmethod
    def list_assets(
        db: Session, *, asset_class: str | None = None, active_only: bool = False
    ) -> list[Asset]:
        stmt = select(Asset)
        if asset_class:
            stmt = stmt.where(Asset.asset_class == asset_class)
        if active_only:
            stmt = stmt.where(Asset.is_active.is_(True))
        return list(db.scalars(stmt.order_by(Asset.symbol.asc())).all())

    @staticmethod
    def get_assets_by_symbol(db: Session) -> dict[str, Asset]:
        return {a.symbol: a for a in db.scalars(select(Asset)).all()}

    @staticmethod
    def list_datasets(db: Session) -> list[MarketDataset]:
        stmt = select(MarketDataset).order_by(MarketDataset.created_at.desc())
        return list(db.scalars(stmt).all())

    @staticmethod
    def get_dataset(db: Session, dataset_id: UUID) -> MarketDataset | None:
        return db.get(MarketDataset, dataset_id)

    @staticmethod
    def get_dataset_by_checksum(db: Session, checksum: str) -> MarketDataset | None:
        return db.scalar(select(MarketDataset).where(MarketDataset.file_checksum == checksum))

    @staticmethod
    def get_prices_on_date(
        db: Session, dataset_id: UUID, market_date: date
    ) -> list[tuple[MarketPrice, Asset]]:
        stmt = (
            select(MarketPrice, Asset)
            .join(Asset, MarketPrice.asset_id == Asset.id)
            .where(
                MarketPrice.dataset_id == dataset_id,
                MarketPrice.observation_date == market_date,
                MarketPrice.data_quality == DataQuality.VALID.value,
            )
            .order_by(Asset.symbol.asc())
        )
        return list(db.execute(stmt).all())

    @staticmethod
    def get_historical_prices_up_to(
        db: Session,
        dataset_id: UUID,
        as_of_date: date,
        *,
        start_date: date | None = None,
    ) -> list[tuple[MarketPrice, str]]:
        """Strict temporal query: ONLY returns observations with observation_date <= as_of_date."""
        stmt = (
            select(MarketPrice, Asset.symbol)
            .join(Asset, MarketPrice.asset_id == Asset.id)
            .where(
                MarketPrice.dataset_id == dataset_id,
                MarketPrice.observation_date <= as_of_date,
                MarketPrice.data_quality == DataQuality.VALID.value,
            )
        )
        if start_date is not None:
            stmt = stmt.where(MarketPrice.observation_date >= start_date)
        stmt = stmt.order_by(MarketPrice.observation_date.asc(), Asset.symbol.asc())
        return list(db.execute(stmt).all())

    @staticmethod
    def list_distinct_trading_dates(
        db: Session, dataset_id: UUID, start_date: date, end_date: date
    ) -> list[date]:
        stmt = (
            select(MarketPrice.observation_date)
            .where(
                MarketPrice.dataset_id == dataset_id,
                MarketPrice.observation_date >= start_date,
                MarketPrice.observation_date <= end_date,
                MarketPrice.data_quality == DataQuality.VALID.value,
            )
            .distinct()
            .order_by(MarketPrice.observation_date.asc())
        )
        return list(db.scalars(stmt).all())

    @staticmethod
    def get_snapshot_for_cycle(db: Session, cycle_id: UUID) -> MarketSnapshot | None:
        return db.scalar(select(MarketSnapshot).where(MarketSnapshot.cycle_id == cycle_id))
