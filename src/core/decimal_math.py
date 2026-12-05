"""Deterministic Decimal arithmetic and rounding boundaries.

Database precision specification (Backend Schema Sec. 2.2):
- Account capital / cash / transaction value: NUMERIC(20, 4)
- Asset price / transaction fees: NUMERIC(20, 8)
- Asset quantity: NUMERIC(24, 8)
- Portfolio weights: NUMERIC(12, 10)
"""

from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation

MONEY_QUANT = Decimal("0.0001")
PRICE_QUANT = Decimal("0.00000001")
QUANTITY_QUANT = Decimal("0.00000001")
FEE_QUANT = Decimal("0.00000001")
WEIGHT_QUANT = Decimal("0.0000000001")
PROFILE_LIQ_QUANT = Decimal("0.000001")
POLICY_LIMIT_QUANT = Decimal("0.00000001")
BPS_DIVISOR = Decimal("10000")
SOLVER_NEGATIVE_TOLERANCE = Decimal("-0.0000001")


def to_decimal(value: Decimal | int | float | str) -> Decimal:
    """Convert finite numeric input to Decimal cleanly."""
    if isinstance(value, bool):
        raise ValueError(f"Boolean value cannot be converted to Decimal: {value!r}")
    if isinstance(value, Decimal):
        result = value
    elif isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            raise ValueError(f"Non-finite float cannot be converted to Decimal: {value}")
        result = Decimal(str(value))
    else:
        try:
            result = Decimal(value)
        except (InvalidOperation, TypeError, ValueError) as exc:
            raise ValueError(f"Invalid Decimal input: {value!r}") from exc

    if not result.is_finite():
        raise ValueError(f"Non-finite value cannot be converted to Decimal: {value!r}")
    return result


def quantize_money(value: Decimal | int | float | str) -> Decimal:
    """Round monetary amount to 4 decimal places using banker's rounding."""
    return to_decimal(value).quantize(MONEY_QUANT, rounding=ROUND_HALF_EVEN)


def quantize_price(value: Decimal | int | float | str) -> Decimal:
    """Round asset price to 8 decimal places."""
    return to_decimal(value).quantize(PRICE_QUANT, rounding=ROUND_HALF_EVEN)


def quantize_quantity(value: Decimal | int | float | str) -> Decimal:
    """Round asset quantity to 8 decimal places."""
    return to_decimal(value).quantize(QUANTITY_QUANT, rounding=ROUND_HALF_EVEN)


def quantize_fee(value: Decimal | int | float | str) -> Decimal:
    """Round transaction fee to 8 decimal places."""
    return to_decimal(value).quantize(FEE_QUANT, rounding=ROUND_HALF_EVEN)


def quantize_weight(value: Decimal | int | float | str) -> Decimal:
    """Round portfolio allocation weight to 10 decimal places."""
    return to_decimal(value).quantize(WEIGHT_QUANT, rounding=ROUND_HALF_EVEN)


def compute_fee_from_bps(gross_value: Decimal, commission_bps: int, slippage_bps: int) -> Decimal:
    """Compute deterministic transaction fees from basis points on gross trade value."""
    total_bps = Decimal(commission_bps + slippage_bps)
    return quantize_fee((to_decimal(gross_value) * total_bps) / BPS_DIVISOR)


def float_weights_to_decimal(weights: dict[str, float]) -> dict[str, Decimal]:
    """Explicit rounding boundary converting optimizer float weights into Decimal weights."""
    result: dict[str, Decimal] = {}
    for symbol, weight in weights.items():
        dec = to_decimal(weight)
        if dec < SOLVER_NEGATIVE_TOLERANCE:
            raise ValueError(f"Invalid negative portfolio weight for {symbol}: {weight}")
        clamped = max(Decimal("0"), dec)
        result[symbol] = quantize_weight(clamped)
    return result
