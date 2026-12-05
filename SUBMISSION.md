# Autonomous Multi-Agent Portfolio Management System

## Submission Header

- Problem Number & Title: Problem 5 — Autonomous Portfolio Management System
- Candidate Name: Amey Vinod Rasekar
- Institution & Roll Identifier: 23BCE8587 VIT AP 
- GitHub Repository Link : https://github.com/Arceus1916/yubi-challenge-p5-portfolio-engine.git
- Target Commit Hash: Uncommitted (host lacks `git` CLI; pending commit at freeze)

## 1. Problem Definition

Managing **50 distinct client accounts across a 24-month simulated horizon** autonomously requires balancing portfolio returns with non-negotiable fiduciary suitability. The engine must honor heterogeneous mandates, liquidity reserves, asset/class restrictions, risk caps, and policy versioning without cross-client leakage, look-ahead bias, duplicate fills, or compliance bypasses under full ledger reconciliation and a 3-minute budget.

## 2. Solution Approach with Use Case

Evaluators run one unified command (`uv run python -m scripts.launch_app` or `docker compose up --build`) that initializes 50 clients, executes the 24-month simulation, and launches the FastAPI + React UI. Each monthly cycle advances deterministically through a 10-node acyclic DAG: `ORCHESTRATOR` creates an isolated `MarketSnapshot`; `MARKET_INTELLIGENCE` computes trailing statistics strictly up to `market_date`; per-account agents (`CLIENT_PROFILE`, `PORTFOLIO_ANALYST`, `STRATEGY`, `OPTIMIZER`, `RISK_ASSESSMENT`, `COMPLIANCE`, `EXECUTION`, `PERFORMANCE_AUDIT`) propose, validate, settle, and reconcile trades inside isolated per-account transactions. Client policies (`PRESERVATION` to `AGGRESSIVE`, restricted tickers, volatility/liquidity bounds) govern optimization and deterministic rejection rules. We paired structured agent contracts with SciPy MVO and deterministic gates over free-form LLM execution to guarantee reproducibility, `<3 min` runtime, and zero breaches.

## 3. User Interface Design

Designed in **Stitch** (`projects/10773739949335038736`) first and built in React 18 + TypeScript + Tailwind CSS + Recharts + `lucide-react` SVG icons using exclusively `#87A96B` Green, `#5A3E2B` Brown, and `#D5851F` Amber (zero emojis). A persistent 240px Espresso sidebar and 56px Simulation Context bar connect Dashboard KPIs & Equity Curve (`/dashboard`), 50-Client Directory & Policy Version Publisher (`/clients/:id/*`), Market Data (`/market-data`), Simulation Lifecycle & Comparison Console (`/simulations/*`), Agent DAG Telemetry (`/agents`), Compliance Inspector (`/compliance`, `/decisions/:id`), Execution Ledger (`/execution`), and Analytics/Reports (`/analytics`, `/reports`).

## 4. System Architecture & Technical Approach

Stochastic recommendations are strictly decoupled from deterministic financial and compliance enforcement. Monetary amounts (`Numeric(18,4)`), prices/quantities (`Numeric(20,8)`), and weights (`Numeric(12,10)`) use Python `Decimal` (`ROUND_HALF_UP`). The optimizer minimizes $w^\top \Sigma w - \lambda \mu^\top w$ via SciPy SLSQP over `OptimizationPolicySnapshot`s with a class-rule-aware fallback, followed by `SELL`-first / `BUY`-second rebalancing with 20 bps post-fee headroom. State persists across 34 SQLAlchemy 2.0 / Alembic tables separating baseline `accounts` from isolated `simulation_*` tables. FastAPI serves typed REST endpoints (`uv`-pinned Python 3.12).

## 5. Invariants, Concurrency & Edge Conditions

Fourteen invariants protect execution integrity:
- **Two-Stage Compliance:** Stage 1 (`PROPOSAL`) validates risk pass status, restrictions, concentration, and liquidity, issuing a SHA-256 `validation_hash` + 60s TTL. Stage 2 (`PRE_EXECUTION`) re-verifies proposal binding, `state_version` freshness, live cash/holdings, and post-batch compliance inside a `with_for_update()` lock.
- **Atomic Batch Settlement & Isolation:** Multi-trade proposals settle inside nested savepoints so mid-batch rejections roll back partial fills while persisting `REJECTED` audit records; cash ledgers reconcile to `0.0000`.
- **Verification:** 26 automated tests cover Decimal precision, precedence, `<= t` look-ahead immunity, -35% crash stress, expired/cross-account tampering, concurrent `idempotency_key` threads, `RUNNING` lock rejection, and compute-pool rotation after timeouts.

## 6. Empirical Benchmarks & Performance Metrics

Measured on Windows 11 (16 CPUs, Python 3.12.14, file-backed SQLite; Docker/PostgreSQL 16 untested on host):
- **50 Clients × 24 Months (`1,200` account-cycles):** Completed in **`101.213 s`** (`99.052 s` standalone CLI; budget `< 180 s`), settling **`4,426` orders** with **`0` confirmed breaches**, `53` prevented rejections, and **`50/50` accounts reconciled (`0.0000` discrepancy)**.
- **Scaling:** `10` clients `23.316 s` (`97.15 ms/acct-cycle`) -> `25` clients `49.215 s` (`82.03 ms`) -> `50` clients `101.213 s` (`84.34 ms`), confirming linear $O(N \times T)$ scaling.
- **Portfolio Metrics:** Capital-weighted return `+0.70%` vs SPY `+8.83%`, volatility `5.08%`, max drawdown `3.63%`, 95% VaR `2.05%`.
- **API Latencies (p50):** `/health` `5.8 ms`, `/clients` `11.9 ms`, portfolio `13.9 ms`, `/decisions` `18.6 ms`, `/compliance/summary` `196.7 ms`, `/analytics/simulations/{id}` `430.2 ms`.

## 7. Trade-Off Analysis & Scalability Limits

Sequential per-account processing avoids SQLite write contention (`84.34 ms/acct-cycle`) but projects sequentially to `~1,012 s` at `10x` (`500` clients). Remediation: shard independent per-account cycle work across PostgreSQL 16 + Celery workers (`pgbouncer`). In-memory aggregation in `AnalyticsService` (`430 ms`) scales linearly and should move to SQL `GROUP BY` / precomputed cycle rollups.

## 8. AI Assistance Audit Log

Built with Antigravity (Gemini) + Stitch MCP + specialist sub-agent reviewers (`architecture-reviewer`, `backend-compliance-reviewer`, `orchestration-reviewer`, `qa-adversarial-verifier`, `ui-ux-reviewer`). Real recorded defects diagnosed and fixed:
1. **`BUG-001` (Deadlock):** `get_session_factory()` acquired a non-reentrant `threading.Lock()` while calling `get_engine()`. Cold-start test hung; fixed with `RLock`.
2. **`BUG-004` (Batch Abort):** Single-order Stage 2 checks aborted valid multi-trade de-risking batches when secondary `SELL`s preceded overweight `SELL`s (`830` rejections). Added `remaining_batch_specs` post-batch check + nested savepoint rollback, reducing rejections `830 -> 53` (`4,426` orders, `0` breaches).
3. **Frontend/ORM Contracts:** Caught `policy.objective` attribute typo and React `SimulationCompareResponse` / `depends_on` mismatches; fixed and verified (`pytest` 26/26, `vite build` pass).
