"""Market data REST API routes."""

from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from src.core.constants import AssetClass
from src.market_data.repository import MarketDataRepository
from src.market_data.schemas import (
    AssetResponse,
    DatasetImportRequest,
    DatasetResponse,
    MarketPriceResponse,
)
from src.market_data.service import MarketDataService
from src.persistence.session import get_db

router = APIRouter(prefix="/api/v1/market-data", tags=["Market Data"])


@router.get("/assets", response_model=list[AssetResponse])
def list_assets(
    asset_class: AssetClass | None = Query(default=None),
    active_only: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> list[AssetResponse]:
    """List supported assets in the investment universe."""
    assets = MarketDataRepository.list_assets(
        db,
        asset_class=asset_class.value if asset_class else None,
        active_only=active_only,
    )
    return [AssetResponse.model_validate(a) for a in assets]


@router.get("/datasets", response_model=list[DatasetResponse])
def list_datasets(db: Session = Depends(get_db)) -> list[DatasetResponse]:
    """List imported market datasets and their validation statuses."""
    datasets = MarketDataRepository.list_datasets(db)
    return [DatasetResponse.model_validate(d) for d in datasets]


@router.post(
    "/datasets/import", response_model=DatasetResponse, status_code=status.HTTP_201_CREATED
)
def import_dataset(
    payload: DatasetImportRequest,
    db: Session = Depends(get_db),
) -> DatasetResponse:
    """Validate and import a historical/sample CSV dataset."""
    dataset = MarketDataService.import_dataset_csv(db, payload)
    return DatasetResponse.model_validate(dataset)


@router.get("/datasets/{dataset_id}/prices", response_model=list[MarketPriceResponse])
def get_dataset_prices(
    dataset_id: UUID,
    as_of_date: date = Query(...),
    start_date: date | None = Query(default=None),
    db: Session = Depends(get_db),
) -> list[MarketPriceResponse]:
    """Retrieve validated prices up to as_of_date (strict temporal boundary)."""
    MarketDataService.get_dataset_or_404(db, dataset_id)
    rows = MarketDataRepository.get_historical_prices_up_to(
        db, dataset_id, as_of_date, start_date=start_date
    )
    return [MarketPriceResponse.model_validate(price) for price, _sym in rows]
