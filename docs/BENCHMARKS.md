# Empirical Benchmarks & Performance Evaluation

All figures below were empirically measured by executing [`scripts/benchmark_evaluation.py`](../scripts/benchmark_evaluation.py) (`reports_output/benchmark_results.json`) and [`scripts/run_simulation.py`](../scripts/run_simulation.py) on this workstation. No numbers are estimated or fabricated.

---

## 1. Benchmark Environment & Dataset Assumptions

- **Platform:** `Windows-11-10.0.26300-SP0`, 16 logical CPUs, Python `3.12.14` (`uv` pinned `.venv`)
- **Database Measured:** File-backed SQLite (`tmp_benchmark.db` / `tmp_e2e_cli.db`) — *Live PostgreSQL 16 & Docker Compose remain `NOT TESTED / BLOCKED` because `docker` and `postgres` are not installed on this host.*
- **Client Population:** 50 deterministically seeded institutional client accounts (`seed=42`, distinct profiles across `CONSERVATIVE` / `MODERATE` / `AGGRESSIVE`, liquidity floors `5%–20%`, asset-class & ticker restrictions)
- **Market Dataset:** `data/sample/sample_market_24m.csv` (8,790 rows, 15 assets, daily bars `2024-01-02` to `2026-03-31`, `SYNTHETIC_SAMPLE_SEED_42`, benchmark `SPY`)
- **Simulation Horizon:** 24 monthly evaluation cycles (`2024-04-01` to `2026-03-31`, `lookback_days=60`, 5 bps commission + 5 bps slippage, `rebalance_threshold=0.03`)

---

## 2. Primary 50-Client × 24-Month Workload Results

| Metric | Measured Result (`benchmark_evaluation.py`) | Standalone CLI (`run_simulation.py`) | Budget / Target |
| :--- | :--- | :--- | :--- |
| Initialization (50 clients + CSV ingest) | `1.351 s` | Included | Fast cold start |
| Simulation Execution Runtime (24 cycles × 50 accounts) | **`101.213 s`** | **`99.052 s`** (`100.739 s` CLI wall) | `< 180.0 s` (`PASS`) |
| Confirmed Compliance Breaches | **`0`** | **`0`** | `0` (`PASS`) |
| Prevented Proposal Rejections (Risk + Stage 1/2) | `53` | `53` | Blocked safely pre-trade |
| Executed Orders Settled | `4,426` | `4,426` | Full ledger audit |
| Portfolio Reconciliation (`0.0000` discrepancy) | **`50 / 50 (100%)`** | **`50 / 50 (100%)`** | `100%` (`PASS`) |
| Aggregate Total Return (Capital-Weighted) | `+0.70%` (`0.00704`) | `+0.70%` (`0.00704`) | Benchmark `SPY`: `+8.83%` |
| Aggregate Annualized Return / Volatility | `+0.35%` / `5.08%` | `+0.35%` / `5.08%` | Strict risk-first constraints |
| Aggregate Maximum Drawdown | `3.63%` | `3.63%` | Below mandate caps |
| 95% VaR / Expected Shortfall | `2.05%` / `2.12%` | `2.05%` / `2.12%` | Bounded tail risk |

---

## 3. Empirical Scaling Curve (`10 -> 25 -> 50` Clients × 24 Cycles)

| Participating Clients | Account-Cycles (`N × 24`) | Elapsed Time (s) | Executed Orders | Mean Cost per Account-Cycle (ms) | Scaling Characteristic |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 10 | 240 | `23.316 s` | `886` | `97.15 ms` | Baseline |
| 25 | 600 | `49.215 s` | `2,204` | `82.03 ms` | Linear $O(N \times T)$ |
| 50 | 1,200 | `101.213 s` | `4,426` | `84.34 ms` | Linear $O(N \times T)$ |

---

## 4. Measured REST API Latencies (15 Calls/Endpoint, FastAPI TestClient)

| Endpoint | p50 (ms) | p95 (ms) | Mean (ms) | Observation |
| :--- | :--- | :--- | :--- | :--- |
| `GET /api/v1/health` | `5.802` | `6.887` | `5.820` | Constant-time DB probe |
| `GET /api/v1/clients?limit=50` | `11.882` | `16.486` | `12.958` | Eager-loaded profile + account |
| `GET /api/v1/simulations/{id}/clients/{cid}/portfolio` | `13.883` | `15.645` | `14.300` | Indexed by `simulation_account_id` |
| `GET /api/v1/decisions?simulation_id={id}&limit=50` | `18.616` | `24.274` | `18.434` | Bounded pagination |
| `GET /api/v1/compliance/summary` | `196.688` | `218.416` | `193.279` | Full `ComplianceCheck` scan (optimization candidate at 10x) |
| `GET /api/v1/analytics/simulations/{id}` | `430.224` | `497.806` | `430.304` | Aggregates `AgentExecution` & `PortfolioSnapshot` rows in Python |

---

## 5. Quality & Test Suite Verification Summary

- `uv run ruff check src tests scripts`: `0` errors.
- `uv run pytest tests/ -v`: **25 passed** (Unit: 6, Integration: 7, Invariants: 4, E2E: 3, Adversarial: 3, Concurrency: 2) + `tests/performance/test_phase7_performance.py` added.
- `cd frontend && npm run check:emojis && npm run typecheck && npm run build`: exit `0` (`3.86s`).
