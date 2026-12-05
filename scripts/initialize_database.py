"""Idempotent database initialization: seeds 15 assets, 50 clients, and sample market dataset."""

import hashlib
import logging
from pathlib import Path

from src.clients.seed import seed_clients
from src.core.config import get_settings
from src.core.constants import DatasetFrequency
from src.core.logging import configure_logging
from src.market_data.repository import MarketDataRepository
from src.market_data.schemas import DatasetImportRequest
from src.market_data.service import MarketDataService
from src.persistence.session import dispose_engine, get_session_factory

logger = logging.getLogger(__name__)
DEFAULT_SAMPLE_CSV = Path("data/sample/sample_market_24m.csv")


def main() -> None:
    """Initialize baseline asset universe, 50 clients, and validated sample market dataset."""
    settings = get_settings()
    configure_logging(settings.log_level)
    session_factory = get_session_factory()
    try:
        with session_factory() as db:
            created = seed_clients(db, count=50, seed=settings.simulation_default_seed)
            dataset_id: str | None = None
            if DEFAULT_SAMPLE_CSV.exists():
                csv_text = DEFAULT_SAMPLE_CSV.read_text(encoding="utf-8")
                checksum = hashlib.sha256(csv_text.encode("utf-8")).hexdigest()
                existing_ds = MarketDataRepository.get_dataset_by_checksum(db, checksum)
                if existing_ds is None:
                    ds = MarketDataService.import_dataset_csv(
                        db,
                        DatasetImportRequest(
                            name="Synthetic Sample 24M Multi-Asset Dataset",
                            source="SYNTHETIC_SAMPLE_SEED_42",
                            source_version="1.0",
                            frequency=DatasetFrequency.DAILY,
                            base_currency=settings.simulation_base_currency,
                            csv_content=csv_text,
                            min_trading_days=252,
                        ),
                    )
                    dataset_id = str(ds.id)
                else:
                    dataset_id = str(existing_ds.id)

            logger.info(
                "Database initialization complete",
                extra={"extra_data": {"clients_created": created, "dataset_id": dataset_id}},
            )
    finally:
        dispose_engine()


if __name__ == "__main__":
    main()
