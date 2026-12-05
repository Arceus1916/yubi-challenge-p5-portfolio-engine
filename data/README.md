# Market & Evaluation Data Directory

## Sample Dataset Provenance

- `data/sample/sample_market_24m.csv`: **Synthetic sample dataset** generated deterministically (`seed=42`) by `scripts/generate_sample_data.py` across 15 multi-asset symbols (`SPY`, `QQQ`, `AAPL`, `MSFT`, `JNJ`, `JPM`, `XOM`, `PG`, `TLT`, `IEF`, `LQD`, `HYG`, `GLD`, `DBC`, `BIL`).
- Date coverage: `2024-01-02` to `2026-03-31` (including a 60+ weekday lookback warm-up window and a 24-month evaluation horizon `2024-04-01` to `2026-03-31`).
- **Disclosure:** This sample dataset is explicitly labeled as synthetic (`source = SYNTHETIC_SAMPLE_SEED_42`) and is never presented as real historical exchange pricing. Custom real historical CSV datasets can be imported through `POST /api/v1/market-data/datasets/import`.
