"""Market data import, snapshot immutability, and evaluation calendar services."""

import hashlib
from datetime import date
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from src.core.constants import ActorType, DatasetFrequency, DatasetStatus
from src.core.exceptions import EntityNotFoundError, MarketDataValidationError
from src.market_data.repository import MarketDataRepository
from src.market_data.schemas import DatasetImportRequest
from src.market_data.validator import validate_market_csv
from src.persistence.base import utc_now
from src.persistence.models.audit_performance import AuditEvent
from src.persistence.models.market_data import (
    MarketDataset,
    MarketPrice,
    MarketSnapshot,
)
from src.persistence.session import transaction_scope


class MarketDataService:
    """Manages validated market datasets and immutable cycle market snapshots."""

    @staticmethod
    def import_dataset_csv(
        db: Session,
        payload: DatasetImportRequest,
        *,
        correlation_id: UUID | None = None,
    ) -> MarketDataset:
        """Validate CSV content, store dataset metadata with checksum, and bulk-insert prices."""
        assets_by_symbol = MarketDataRepository.get_assets_by_symbol(db)
        validated = validate_market_csv(
            payload.csv_content,
            assets_by_symbol,
            payload.base_currency,
            min_trading_days=payload.min_trading_days,
        )

        with transaction_scope(db):
            existing_dup = MarketDataRepository.get_dataset_by_checksum(db, validated.file_checksum)
            if existing_dup is not None:
                raise MarketDataValidationError(
                    "Duplicate dataset checksum already imported",
                    details={
                        "file_checksum": validated.file_checksum,
                        "existing_dataset_id": str(existing_dup.id),
                    },
                )

            now = utc_now()
            dataset = MarketDataset(
                name=payload.name,
                source=payload.source,
                source_version=payload.source_version,
                file_checksum=validated.file_checksum,
                start_date=validated.start_date,
                end_date=validated.end_date,
                frequency=payload.frequency.value,
                base_currency=payload.base_currency,
                status=DatasetStatus.VALIDATED.value,
                metadata_json={
                    "asset_count": validated.asset_count,
                    "trading_days": validated.trading_days_count,
                    "row_count": len(validated.rows),
                    "outlier_warnings": validated.outlier_warnings,
                },
                created_at=now,
            )
            db.add(dataset)
            db.flush()

            price_objects = [
                MarketPrice(
                    dataset_id=dataset.id,
                    asset_id=row.asset_id,
                    observation_date=row.observation_date,
                    open_price=row.open_price,
                    high_price=row.high_price,
                    low_price=row.low_price,
                    close_price=row.close_price,
                    adjusted_close=row.adjusted_close,
                    volume=row.volume,
                    data_quality=row.data_quality,
                    created_at=now,
                )
                for row in validated.rows
            ]
            db.bulk_save_objects(price_objects)

            db.add(
                AuditEvent(
                    actor_type=ActorType.USER.value,
                    event_type="MARKET_DATASET_IMPORTED",
                    entity_type="market_dataset",
                    entity_id=dataset.id,
                    event_data={
                        "name": dataset.name,
                        "source": dataset.source,
                        "checksum": dataset.file_checksum,
                        "rows": len(validated.rows),
                    },
                    correlation_id=correlation_id or uuid4(),
                    occurred_at=now,
                )
            )
            db.flush()
            return dataset

    @staticmethod
    def get_evaluation_dates(
        db: Session,
        dataset_id: UUID,
        start_date: date,
        end_date: date,
        frequency: DatasetFrequency,
    ) -> list[date]:
        """Select chronological evaluation dates within [start_date, end_date] from dataset."""
        all_dates = MarketDataRepository.list_distinct_trading_dates(
            db, dataset_id, start_date, end_date
        )
        if not all_dates:
            raise MarketDataValidationError(
                "No valid trading observations in selected simulation date range",
                details={
                    "dataset_id": str(dataset_id),
                    "start_date": start_date.isoformat(),
                    "end_date": end_date.isoformat(),
                },
            )
        if frequency == DatasetFrequency.DAILY:
            return all_dates

        if frequency == DatasetFrequency.WEEKLY:
            buckets: dict[tuple[int, int], date] = {}
            for d in all_dates:
                iso = d.isocalendar()
                buckets[(iso.year, iso.week)] = d
            return [buckets[k] for k in sorted(buckets)]

        # MONTHLY: last available trading date of each calendar month
        month_buckets: dict[tuple[int, int], date] = {}
        for d in all_dates:
            month_buckets[(d.year, d.month)] = d
        return [month_buckets[k] for k in sorted(month_buckets)]

    @staticmethod
    def get_or_create_snapshot(
        db: Session,
        *,
        simulation_id: UUID,
        cycle_id: UUID,
        dataset_id: UUID,
        market_date: date,
    ) -> MarketSnapshot:
        """Create (or return existing immutable) market snapshot for a simulation cycle."""
        existing = MarketDataRepository.get_snapshot_for_cycle(db, cycle_id)
        if existing is not None:
            return existing

        prices = MarketDataRepository.get_prices_on_date(db, dataset_id, market_date)
        if not prices:
            raise MarketDataValidationError(
                f"No valid market prices available on {market_date.isoformat()}",
                details={"dataset_id": str(dataset_id), "market_date": market_date.isoformat()},
            )

        canonical = "|".join(
            f"{asset.symbol}:{price.close_price}:{price.data_quality}"
            for price, asset in prices
        )
        snap_hash = hashlib.sha256(
            f"{dataset_id}:{market_date.isoformat()}:{canonical}".encode()
        ).hexdigest()

        snapshot = MarketSnapshot(
            simulation_id=simulation_id,
            cycle_id=cycle_id,
            dataset_id=dataset_id,
            market_date=market_date,
            snapshot_hash=snap_hash,
            created_at=utc_now(),
        )
        db.add(snapshot)
        db.flush()
        return snapshot

    @staticmethod
    def get_dataset_or_404(db: Session, dataset_id: UUID) -> MarketDataset:
        dataset = MarketDataRepository.get_dataset(db, dataset_id)
        if dataset is None:
            raise EntityNotFoundError(
                f"MarketDataset {dataset_id} not found",
                details={"dataset_id": str(dataset_id)},
            )
        return dataset
