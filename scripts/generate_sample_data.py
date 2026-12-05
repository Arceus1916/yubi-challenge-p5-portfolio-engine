"""Deterministic synthetic 24-month multi-asset sample market dataset generator.

NOTE: This generates clearly tagged synthetic evaluation data (`SYNTHETIC_SAMPLE_SEED_42`)
using correlated geometric Brownian motion across all 15 baseline assets from
2024-01-02 through 2026-03-31 (~564 weekdays, providing 60 days lookback + 504 trading days).
"""

import csv
import io
from datetime import date, timedelta
from pathlib import Path

import numpy as np

# (symbol, start_price, annual_mu, annual_sigma, beta_to_market, base_volume)
_ASSET_PARAMS: list[tuple[str, float, float, float, float, float]] = [
    ("SPY", 470.0, 0.10, 0.15, 1.00, 75_000_000),
    ("QQQ", 405.0, 0.13, 0.21, 1.25, 45_000_000),
    ("AAPL", 185.0, 0.14, 0.24, 1.18, 52_000_000),
    ("MSFT", 375.0, 0.14, 0.22, 1.12, 24_000_000),
    ("JNJ", 158.0, 0.06, 0.13, 0.55, 7_500_000),
    ("JPM", 170.0, 0.11, 0.20, 1.05, 10_000_000),
    ("XOM", 102.0, 0.08, 0.23, 0.80, 18_000_000),
    ("PG", 148.0, 0.07, 0.12, 0.48, 6_500_000),
    ("TLT", 96.0, 0.035, 0.14, -0.25, 32_000_000),
    ("IEF", 95.0, 0.038, 0.07, -0.15, 8_000_000),
    ("LQD", 109.0, 0.048, 0.08, 0.12, 20_000_000),
    ("HYG", 77.0, 0.062, 0.10, 0.45, 35_000_000),
    ("GLD", 190.0, 0.075, 0.14, 0.05, 8_500_000),
    ("DBC", 22.5, 0.055, 0.17, 0.30, 1_500_000),
    ("BIL", 91.5, 0.045, 0.004, 0.00, 6_000_000),
]


def _trading_weekdays(start: date, end: date) -> list[date]:
    days: list[date] = []
    cur = start
    while cur <= end:
        if cur.weekday() < 5:
            days.append(cur)
        cur += timedelta(days=1)
    return days


def generate_sample_market_csv(
    *,
    start_date: date = date(2024, 1, 2),
    end_date: date = date(2026, 3, 31),
    seed: int = 42,
) -> str:
    """Generate deterministic multi-asset daily OHLCV CSV text."""
    rng = np.random.default_rng(seed)
    dates = _trading_weekdays(start_date, end_date)
    dt = 1.0 / 252.0
    sqrt_dt = float(np.sqrt(dt))

    # Common market factor with mild regime volatility shift mid-horizon
    n_days = len(dates)
    market_shocks = rng.normal(0.0, 1.0, size=n_days)
    vol_regime = np.ones(n_days)
    mid = n_days // 2
    vol_regime[mid : mid + 60] = 1.45  # Stress window inside 24m horizon

    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(
        [
            "symbol",
            "observation_date",
            "open_price",
            "high_price",
            "low_price",
            "close_price",
            "adjusted_close",
            "volume",
            "currency",
        ]
    )

    for sym, p0, mu, sigma, beta, base_vol in _ASSET_PARAMS:
        idio = rng.normal(0.0, 1.0, size=n_days)
        beta_weight = max(-0.85, min(0.85, beta * 0.6))
        idio_weight = float(np.sqrt(max(0.05, 1.0 - beta_weight**2)))

        price = p0
        for t_idx, obs_date in enumerate(dates):
            z = beta_weight * market_shocks[t_idx] + idio_weight * idio[t_idx]
            eff_sigma = sigma * float(vol_regime[t_idx])
            ret = (mu - 0.5 * eff_sigma**2) * dt + eff_sigma * sqrt_dt * z
            open_p = price
            close_p = max(0.01, open_p * float(np.exp(ret)))
            spread = abs(close_p - open_p) * 0.35 + close_p * eff_sigma * 0.012
            high_p = max(open_p, close_p) + spread
            low_p = max(0.01, min(open_p, close_p) - spread * 0.85)
            vol = round(base_vol * (0.8 + 0.4 * float(rng.random())), 2)
            writer.writerow(
                [
                    sym,
                    obs_date.isoformat(),
                    f"{open_p:.4f}",
                    f"{high_p:.4f}",
                    f"{low_p:.4f}",
                    f"{close_p:.4f}",
                    f"{close_p:.4f}",
                    f"{vol:.2f}",
                    "USD",
                ]
            )
            price = close_p

    return buf.getvalue()


def main() -> None:
    """Write deterministic sample market CSV to data/sample/sample_market_24m.csv."""
    out_dir = Path("data/sample")
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / "sample_market_24m.csv"
    out_file.write_text(generate_sample_market_csv(), encoding="utf-8")
    print(f"Generated {out_file} ({out_file.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
