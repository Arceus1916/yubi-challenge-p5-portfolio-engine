"""Deterministic CSV market data parser and strict quality validator."""

import csv
import hashlib
import io
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from src.core.constants import DataQuality
from src.core.decimal_math import quantize_money, quantize_price, to_decimal
from src.core.exceptions import MarketDataValidationError
from src.persistence.models.market_data import Asset

REQUIRED_COLUMNS = {"symbol", "observation_date", "close_price"}


@dataclass(frozen=True)
class ValidatedPriceRow:
    """Validated market price row ready for bulk persistence."""

    asset_id: object
    symbol: str
    observation_date: date
    open_price: Decimal | None
    high_price: Decimal | None
    low_price: Decimal | None
    close_price: Decimal
    adjusted_close: Decimal | None
    volume: Decimal | None
    data_quality: str


@dataclass(frozen=True)
class ValidatedDatasetResult:
    """Complete validated dataset output with checksum and provenance metrics."""

    file_checksum: str
    start_date: date
    end_date: date
    rows: list[ValidatedPriceRow]
    asset_count: int
    trading_days_count: int
    outlier_warnings: list[dict]


MAX_PRICE_20_8 = Decimal("999999999999.99999999")


def _parse_optional_price(raw: str | None, field_name: str, row_num: int) -> Decimal | None:
    if raw is None or raw.strip() == "":
        return None
    val = quantize_price(to_decimal(raw.strip()))
    if val <= Decimal("0"):
        raise ValueError(f"Row {row_num}: {field_name} must be positive, got {val}")
    if val > MAX_PRICE_20_8:
        raise ValueError(
            f"Row {row_num}: {field_name} ({val}) exceeds NUMERIC(20,8) bound {MAX_PRICE_20_8}"
        )
    return val


def validate_market_csv(
    csv_content: str,
    assets_by_symbol: dict[str, Asset],
    base_currency: str,
    *,
    min_trading_days: int = 5,
) -> ValidatedDatasetResult:
    """Parse and strictly validate CSV market observations without fabricating missing data."""
    errors: list[str] = []
    file_checksum = hashlib.sha256(csv_content.encode("utf-8")).hexdigest()

    reader = csv.DictReader(io.StringIO(csv_content.lstrip("\ufeff").strip()))
    if not reader.fieldnames:
        raise MarketDataValidationError(
            "Market dataset CSV has no header row",
            details={"errors": ["Missing CSV header"]},
        )

    header = {col.strip() for col in reader.fieldnames if col}
    missing_cols = sorted(REQUIRED_COLUMNS - header)
    if missing_cols:
        raise MarketDataValidationError(
            "Market dataset missing required columns",
            details={"errors": [f"Missing required columns: {', '.join(missing_cols)}"]},
        )

    seen_keys: set[tuple[str, date]] = set()
    validated_rows: list[ValidatedPriceRow] = []
    dates_by_symbol: dict[str, set[date]] = {}
    all_dates: set[date] = set()
    prev_close_by_symbol: dict[str, Decimal] = {}
    last_date_by_symbol: dict[str, date] = {}
    outlier_warnings: list[dict] = []

    for row_num, raw_row in enumerate(reader, start=2):
        row = {
            k.strip(): (v.strip() if isinstance(v, str) else "")
            for k, v in raw_row.items()
            if k
        }
        symbol = row.get("symbol", "").upper()
        if not symbol or symbol not in assets_by_symbol:
            errors.append(f"Row {row_num}: unknown or empty asset symbol '{symbol}'")
            continue

        asset = assets_by_symbol[symbol]
        row_currency = (row.get("currency") or asset.currency).upper()
        if row_currency != base_currency or asset.currency != base_currency:
            errors.append(
                f"Row {row_num}: currency mismatch for {symbol} "
                f"(row={row_currency}, asset={asset.currency}, dataset={base_currency})"
            )
            continue

        raw_date = row.get("observation_date", "")
        try:
            obs_date = date.fromisoformat(raw_date)
        except ValueError:
            errors.append(f"Row {row_num}: invalid ISO observation_date '{raw_date}'")
            continue

        key = (symbol, obs_date)
        if key in seen_keys:
            errors.append(f"Row {row_num}: duplicate observation for {symbol} on {obs_date}")
            continue
        seen_keys.add(key)

        last_date = last_date_by_symbol.get(symbol)
        if last_date is not None and obs_date <= last_date:
            errors.append(
                f"Row {row_num}: non-chronological date sequence for {symbol} "
                f"({obs_date} after {last_date})"
            )
            continue
        last_date_by_symbol[symbol] = obs_date

        try:
            close_p = _parse_optional_price(row.get("close_price"), "close_price", row_num)
            if close_p is None:
                raise ValueError(f"Row {row_num}: close_price is required")
            open_p = _parse_optional_price(row.get("open_price"), "open_price", row_num)
            high_p = _parse_optional_price(row.get("high_price"), "high_price", row_num)
            low_p = _parse_optional_price(row.get("low_price"), "low_price", row_num)
            adj_p = _parse_optional_price(row.get("adjusted_close"), "adjusted_close", row_num)

            if high_p is not None and low_p is not None and high_p < low_p:
                raise ValueError(
                    f"Row {row_num}: high_price ({high_p}) < low_price ({low_p})"
                )
            if open_p is not None and high_p is not None and open_p > high_p:
                raise ValueError(
                    f"Row {row_num}: open_price ({open_p}) > high_price ({high_p})"
                )
            if open_p is not None and low_p is not None and open_p < low_p:
                raise ValueError(
                    f"Row {row_num}: open_price ({open_p}) < low_price ({low_p})"
                )
            if high_p is not None and close_p > high_p:
                raise ValueError(
                    f"Row {row_num}: close_price ({close_p}) > high_price ({high_p})"
                )
            if low_p is not None and close_p < low_p:
                raise ValueError(
                    f"Row {row_num}: close_price ({close_p}) < low_price ({low_p})"
                )

            raw_vol = row.get("volume", "")
            vol: Decimal | None = None
            if raw_vol != "":
                vol = quantize_money(to_decimal(raw_vol))
                if vol < Decimal("0"):
                    raise ValueError(f"Row {row_num}: volume cannot be negative ({vol})")
        except ValueError as exc:
            errors.append(str(exc))
            continue

        prev_close = prev_close_by_symbol.get(symbol)
        if prev_close is not None and prev_close > Decimal("0"):
            pct_move = abs(close_p - prev_close) / prev_close
            if pct_move > Decimal("0.50"):
                outlier_warnings.append(
                    {
                        "symbol": symbol,
                        "observation_date": obs_date.isoformat(),
                        "pct_move": float(pct_move),
                    }
                )
        prev_close_by_symbol[symbol] = close_p

        dates_by_symbol.setdefault(symbol, set()).add(obs_date)
        all_dates.add(obs_date)
        validated_rows.append(
            ValidatedPriceRow(
                asset_id=asset.id,
                symbol=symbol,
                observation_date=obs_date,
                open_price=open_p,
                high_price=high_p,
                low_price=low_p,
                close_price=close_p,
                adjusted_close=adj_p,
                volume=vol,
                data_quality=DataQuality.VALID.value,
            )
        )

    if not validated_rows and not errors:
        errors.append("Dataset contains zero price observations")

    if len(all_dates) < min_trading_days:
        errors.append(
            f"Insufficient historical coverage: {len(all_dates)} trading days < "
            f"minimum required {min_trading_days}"
        )

    # Check missing observations across symbols (never fabricate missing prices)
    for sym, sym_dates in dates_by_symbol.items():
        missing_dates = sorted(all_dates - sym_dates)
        if missing_dates:
            sample = ", ".join(d.isoformat() for d in missing_dates[:5])
            errors.append(
                f"Asset {sym} missing {len(missing_dates)} observations (e.g. {sample})"
            )

    if errors:
        raise MarketDataValidationError(
            "Market dataset validation failed",
            details={"errors": errors[:50], "total_errors": len(errors)},
        )

    sorted_dates = sorted(all_dates)
    return ValidatedDatasetResult(
        file_checksum=file_checksum,
        start_date=sorted_dates[0],
        end_date=sorted_dates[-1],
        rows=validated_rows,
        asset_count=len(dates_by_symbol),
        trading_days_count=len(sorted_dates),
        outlier_warnings=outlier_warnings,
    )
