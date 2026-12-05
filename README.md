# Autonomous Multi-Agent Portfolio Management System

**Challenge:** Yubi Engineering Campus Challenge — Track 5 (Problem 5: Autonomous Portfolio Management System)

## 1. Selected Problem Statement

Build an autonomous, auditable, multi-agent portfolio management platform capable of continuously managing **50 distinct institutional/retail client accounts over a simulated 24-month horizon** while strictly preserving client-specific investment objectives, risk tolerances, liquidity reserves, asset restrictions, and accounting integrity — guaranteeing **zero compliance breaches and zero unsuitable executed trades**.

## 2. Short Project Overview

This system decouples multi-agent decision reasoning from deterministic financial mathematics, risk scoring, compliance enforcement, and transactional ledger settlement. Specialist agents analyze shared point-in-time market data and account state to propose constrained Mean-Variance Optimization (MVO) rebalances, while non-bypassable Stage 1 (`PROPOSAL`) and Stage 2 (`PRE_EXECUTION`) compliance gates ensure no unsuitable or unauthorized trade can ever reach execution.

## 3. Problem Definition

Autonomous asset management must balance personalization, changing market regimes, and non-negotiable fiduciary safety:
- Each of the 50 clients carries distinct mandates, immutable policy versions (`v1..vn`), asset-class caps, single-asset restrictions, liquidity floors, and risk limits.
- Evaluations across 24 monthly checkpoints must strictly prevent look-ahead bias (`market_date <= t`), maintain isolated simulation ledgers separate from baseline client accounts, and recover gracefully from agent timeouts or interruptions.

## 4. Key System Capabilities

- **50 Distinct Client Profiles & Immutable Policy Versioning:** Strict precedence resolution (`Asset Rule > Class Rule > Global Cap`), feasibility validation, and non-overwriting policy history (`v1, v2, ...`).
- **Point-in-Time Market Data Environment:** CSV validation (missing dates, OHLC consistency, duplicate detection, `Numeric(20,8)` bounds, SHA-256 dataset checksums) and strict temporal slicing (`<= as_of_date`).
- **Deterministic Financial & Risk Engines:** Python `Decimal` (`ROUND_HALF_UP`) valuation, SciPy SLSQP constrained MVO with class-rule-aware fallback, turnover-budgeted `SELL`-first rebalancing, and post-trade volatility / 95% VaR / Expected Shortfall / concentration assessment.
- **Non-Bypassable Two-Stage Compliance & Atomic Execution:** SHA-256 hash-bound authorizations, 60s TTL, optimistic version locking + `with_for_update()`, `idempotency_key` deduplication, atomic batch savepoints, and 100% cash-ledger reconciliation.
- **10-Agent Acyclic DAG Orchestration:** Bounded compute pool with timeout rotation, structured Pydantic I/O contracts, cycle/simulation checkpointing, pause/resume/stop/recover lifecycle, and durable failure provenance.
- **Institutional Command Center UI (`frontend/`):** Stitch-designed React 18 + TypeScript + Tailwind workspace enforcing a strict 3-color palette (`#87A96B` Green, `#5A3E2B` Brown, `#D5851F` Amber), SVG-only icons (`lucide-react`), and full Rest API integration.

## 5. Architecture Overview

- **Presentation Layer (`frontend/`):** React 18 SPA consuming `/api/v1/*` with zero client-side financial mutations.
- **API & Validation Layer (`src/api/`):** FastAPI REST routes, Pydantic schemas, correlation-ID middleware, and safe error sanitization.
- **Agent Orchestration (`src/agents/`, `src/orchestration/`):** `ORCHESTRATOR`, `MARKET_INTELLIGENCE`, `CLIENT_PROFILE`, `PORTFOLIO_ANALYST`, `STRATEGY`, `OPTIMIZER`, `RISK_ASSESSMENT`, `COMPLIANCE`, `EXECUTION`, and `PERFORMANCE_AUDIT`.
- **Deterministic Core (`src/financial/`, `src/risk/`, `src/compliance/`, `src/execution/`, `src/accounting/`):** Authoritative calculation, compliance gatekeeping, order settlement, and ledger reconciliation.
- **Persistence (`src/persistence/`, `migrations/`):** 34 SQLAlchemy 2.0 tables with isolated `simulation_*` state tables and Alembic migrations.

## 6. Execution Flow Diagram

```text
[MarketSnapshot <= t] --> [10-Node Acyclic Agent DAG per Cycle]
                                 |
   ClientProfile -> PortfolioAnalyst -> Strategy -> MVO Optimizer
                                                        |
                                            ProposedTrade Set + RiskAssessment
                                                        |
                                      [Stage 1: ComplianceEngine.validate_proposal]
                                         |-- REJECTED --> COMPLIANCE_REJECTED (Halted)
                                         '-- APPROVED (SHA-256 Hash + TTL + Version)
                                                        |
                                      [Stage 2: Atomic Savepoint Batch Execution]
                                         |-- Pre-Exec Check + Row Lock + Fee Calc
                                         '-- Settled Order -> Tx -> CashLedger -> Snapshot
```

## 7. Multi-Agent Workflow

1. `ORCHESTRATOR` creates a `MarketSnapshot` for cycle `t` and slices historical observations strictly `<= t`.
2. `MARKET_INTELLIGENCE` computes annualized expected returns $\mu$, covariance $\Sigma$, and regime tags.
3. For each active account inside an isolated transaction: `CLIENT_PROFILE` resolves effective bounds; `PORTFOLIO_ANALYST` evaluates weights, drift, and drawdown; `STRATEGY` selects `HOLD` or `REBALANCE`; `OPTIMIZER` runs SLSQP MVO + rebalance sizing inside a thread-safe `OptimizationPolicySnapshot`; `RISK_ASSESSMENT` evaluates post-trade tail metrics; `COMPLIANCE` runs Stage 1 validation; `EXECUTION` settles approved trades atomically (running Stage 2 pre-execution per order); `PERFORMANCE_AUDIT` snapshots NAV and verifies zero cash discrepancy.

## 8. Compliance and Safety Boundary

Compliance rules execute deterministically in Python/SQL outside all agent prompts or optimization heuristics:
- Agents cannot approve proposals or execute orders.
- Every executed `SimulationTransaction` must link to a `SimulationOrder` backed by an `APPROVED` `ComplianceCheck`.
- Tampered trade quantities, expired TTLs, stale `state_version`s, `HOLD` proposals, cross-account replays, and restricted assets raise `ComplianceRejectionError`, `StaleAuthorizationError`, or `ClientIsolationError` before touching cash or holdings.

## 9. Technology Stack

- **Backend:** Python 3.12 (`uv` + `uv.lock`), FastAPI 0.135.1, Uvicorn, SQLAlchemy 2.0.48, Alembic 1.18.4, Pydantic 2.12.5, NumPy 2.4.2, SciPy 1.17.1, FPDF2 2.8.7.
- **Database:** PostgreSQL 16 (production target / Compose) and SQLite 3 (local test & evaluation harness).
- **Frontend:** React 18.3.1, TypeScript 5.6.3, Vite 5.4.11, Tailwind CSS 3.4.17, Recharts 2.15.0, TanStack Query 5.62.7, Lucide React 0.468.0 (`package-lock.json` pinned).
- **Quality & Lint:** `pytest`, `httpx`, `ruff`.

## 10. Repository Structure

```text
├── src/                # Backend domain, agents, API, persistence & simulation packages
├── frontend/           # Stitch-aligned React + TypeScript command center
├── tests/              # Unit, integration, invariant, E2E, adversarial, concurrency & perf suites
├── migrations/         # Reproducible Alembic schema migrations (34 tables)
├── data/               # Sample 24-month daily market feed (8,790 observations) + provenance
├── docs/               # Audit ledger, traceability, bug register, benchmarks & technical defense
├── scripts/            # Init, sample generator, CLI runner, benchmark & submission validator
├── pyproject.toml      # Pinned Python 3.12 dependencies (+ uv.lock)
├── Dockerfile          # Multi-stage reproducible Python container
└── docker-compose.yml  # PostgreSQL 16 + db-init + FastAPI service orchestration
```

## 11. Prerequisites

- **Recommended (Local Python + Node):** Python `3.12+` with `uv` (`>= 0.10`), plus Node.js `22+` & `npm` for building/running the frontend UI.
- **Container Stack (Optional / Production):** Docker Engine + Docker Compose v2 (PostgreSQL 16 container).

## 12. Environment Configuration

Copy `.env.example` to `.env` if customizing settings:
- `DATABASE_URL`: PostgreSQL URL (`postgresql+psycopg://postgres:postgres@localhost:5432/yubi_portfolio`) or local SQLite (`sqlite:///local_eval.db`).
- `AUTO_CREATE_SCHEMA`: `false` in production (use `alembic upgrade head`); set `true` for quick standalone SQLite CLI runs.
- `CORS_ORIGINS`: Comma-separated origins (defaults to `http://localhost:5173,http://127.0.0.1:5173`).
- `VITE_API_BASE_URL` (in `frontend/.env`): API origin for production builds (dev server proxies `/api` cleanly).

## 13. One-Command Execution

Run the **entire full-stack evaluation (database setup, 50-client × 24-month simulation, report generation, backend API, and Stitch React UI) in one single command**:

```powershell
uv run python -m scripts.launch_app
```

*(Or via Makefile: `make run-local`. When Docker + PostgreSQL 16 are available, `docker compose up --build` / `make run` starts Postgres, runs `db-init` + `simulation-runner`, and serves the full UI + API on port `8000`.)*

What `uv run python -m scripts.launch_app` does automatically:
1. Syncs the pinned Python 3.12 environment (`uv`) and initializes the schema (`local_eval.db` SQLite WAL by default, or `DATABASE_URL` if configured), seeds 50 clients, and ingests `data/sample/sample_market_24m.csv`.
2. Executes the complete 50-client × 24-month autonomous simulation (`~100–139 s`, `< 180 s` budget), verifies zero breaches and 100% ledger reconciliation, and exports CSV/PDF reports under `reports_output/`.
3. Installs/builds the React frontend (`frontend/dist`) if not built yet, starts FastAPI + SPA UI hosting on **`http://127.0.0.1:8000`**, and opens **`http://127.0.0.1:8000/dashboard`** automatically.

Supported flags on `scripts.launch_app`:
- `--fresh`: Force a fresh 50-client × 24-month simulation run on startup even if a completed run already exists.
- `--skip-sim`: Launch UI + API immediately against an already-populated database.
- `--rebuild-ui`: Rebuild `frontend/dist` before starting the server.
- `--no-browser`: Run headlessly without launching the desktop browser.
- `--port <PORT>`: Serve UI + API on a custom port (default `8000`).

*(For CLI-only report output without launching the UI/API server: `AUTO_CREATE_SCHEMA=true DATABASE_URL=sqlite:///local_eval.db uv run python -m scripts.run_simulation`.)*

## 14. Sample Evaluation Workflow

1. Seeds 50 distinct clients (`CLIENT_001..CLIENT_050`) with active policies and initial funded accounts.
2. Ingests `data/sample/sample_market_24m.csv` (15 assets, 2024-01-02 to 2026-03-31).
3. Initializes an isolated 24-month monthly simulation (`2024-04-01` to `2026-03-31`, `seed=42`, benchmark `SPY`).
4. Executes all 24 cycles across all 50 accounts (`1,200` account-cycles), verifying `0` breaches & `100%` cash reconciliation.
5. Exports structured CSV (`reports_output/latest_evaluation.csv`) and PDF (`reports_output/latest_evaluation.pdf`).
6. Serves the live Stitch Command Center UI at `http://127.0.0.1:8000/dashboard` and REST OpenAPI docs at `http://127.0.0.1:8000/docs`.

## 15. Sample Client and Simulation Data

- Deterministic seeder [`src/clients/seed.py`](src/clients/seed.py) creates 50 distinct mandates (`PRESERVATION`, `INCOME`, `BALANCED`, `GROWTH`, `AGGRESSIVE_GROWTH`).
- Deterministic market generator [`scripts/generate_sample_data.py`](scripts/generate_sample_data.py) produces `data/sample/sample_market_24m.csv` across Equities, Government/Corporate Bonds, ETFs, Commodities, and Cash Equivalents.

## 16. Testing Instructions

```powershell
# Backend lint + full test suite (unit, integration, invariants, E2E, adversarial, concurrency, performance)
uv run ruff check src tests scripts
uv run pytest tests/ -v

# Frontend zero-emoji, typecheck & production build
cd frontend
npm run check:emojis
npm run typecheck
npm run build

# Submission compliance validator
uv run python -m scripts.validate_submission
```

## 17. Benchmark Instructions

```powershell
uv run python -m scripts.benchmark_evaluation
```

Writes complete JSON metrics (`10 -> 25 -> 50` scaling, API `p50`/`p95`, return/risk/compliance) to `reports_output/benchmark_results.json`.

## 18. Expected Sample Output

Running `uv run python -m scripts.launch_app` completes the simulation cleanly under 3 minutes and starts the combined UI + API server:

```text
[launch_app] Running 50-client x 24-month autonomous simulation...
[launch_app] Simulation COMPLETED in 138.945s | Orders: 4425 | Confirmed Breaches: 0 | Reconciled: True
[launch_app] Command Center UI + API ready at: http://127.0.0.1:8000/dashboard
[launch_app] OpenAPI Docs available at: http://127.0.0.1:8000/docs
INFO:     Uvicorn running on http://127.0.0.1:8000 (Press CTRL+C to quit)
```

*(CLI-only mode `scripts.run_simulation` outputs full JSON summarizing `status: "COMPLETED"`, `accounts: 50`, `cycles_completed: 24`, `confirmed_breaches: 0`, and `all_accounts_reconciled: true`.)*

## 19. Limitations and Assumptions

- **SQLite vs PostgreSQL Verification:** All runtime tests and benchmarks above ran on SQLite (`3.12.14` host environment without Docker or local PostgreSQL 16 installed). While Alembic generates valid PostgreSQL 16 DDL (`alembic upgrade head --sql` verified) and code uses PostgreSQL `with_for_update()`, live multi-process PostgreSQL container verification remains unexecuted on this host.
- **Simulated Market & Execution Model:** Sample data is synthetic (`seed=42`); order fills assume full fill at cycle close price plus symmetric 5 bps commission + 5 bps slippage.
- **Authentication:** System enforces logical per-client ownership and simulation isolation across APIs/repositories without external OIDC/SSO identity providers.

## 20. Troubleshooting

- **`psycopg.errors.ConnectionTimeout` on port 5432:** Set `$env:DATABASE_URL="sqlite:///local_eval.db"` and `$env:AUTO_CREATE_SCHEMA="true"` when running without PostgreSQL (`scripts.launch_app` defaults to `sqlite:///local_eval.db` automatically when `DATABASE_URL` is unset).
- **Frontend shows empty simulation selector or stale UI bundle:** Run `uv run python -m scripts.launch_app --fresh --rebuild-ui` to re-run the 24-month simulation and rebuild `frontend/dist`.

## 21. License

Licensed under the MIT License — see [LICENSE](LICENSE).
