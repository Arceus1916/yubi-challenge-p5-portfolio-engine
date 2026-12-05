# Technical Defense & Architecture Decisions

## 1. System Architecture & Safety Boundaries

The Autonomous Portfolio Management System enforces a strict separation between **stochastic/agentic reasoning** (`src/agents/`, `src/orchestration/`) and **deterministic financial/compliance enforcement** (`src/financial/`, `src/risk/`, `src/compliance/`, `src/execution/`, `src/accounting/`):

1. **Agents Cannot Mutate Balances:** Every specialist agent emits versioned Pydantic contracts (`MarketIntelligenceOutput`, `PortfolioAnalysisOutput`, `StrategyRecommendationOutput`) or proposed order specs (`ProposedOrderSpec`). No agent writes directly to holdings, orders, transactions, or cash ledgers.
2. **Non-Bypassable Two-Stage Compliance Boundary:**
   - **Stage 1 (`PROPOSAL`):** `ComplianceEngine.validate_proposal` validates risk pass status, client/account activity, policy ownership, asset/class restrictions, concentration, liquidity floor, and binds the approved proposal with a SHA-256 `validation_hash` (`proposal_id:account_id:policy_id:account_version:stage:canonical_trades`) and 60s TTL.
   - **Stage 2 (`PRE_EXECUTION`):** Inside `execute_single_simulation_order`, after acquiring a row lock (`with_for_update()` on `SimulationAccountState`), `ComplianceEngine.authorize_pre_execution` re-verifies ownership, simulation isolation, non-`HOLD` status, policy version match, `account_version` freshness, hash integrity, immediate live buying power, and post-batch portfolio compliance across `[live_spec] + remaining_batch_specs`.
3. **Atomic All-or-Nothing Batch Settlement:** `execute_approved_proposal` runs inside `transaction_scope(db)` with an inner `db.begin_nested()` savepoint. If any order fails Stage 2 or optimistic locking, earlier fills in that batch roll back completely while durably persisting `SimulationOrder(REJECTED)`, `ComplianceCheck(REJECTED)`, and `AuditEvent(ORDER_REJECTED)`.

---

## 2. Quantitative Formulation & Numerical Conventions

- **Authoritative Precision:** All monetary quantities (`Numeric(18, 4)`), asset quantities (`Numeric(20, 8)`), market prices (`Numeric(20, 8)`), and portfolio weights (`Numeric(12, 10)`) execute in Python `Decimal` (`ROUND_HALF_UP`) via `src/core/decimal_math.py`.
- **Constrained MVO (`src/financial/optimizer.py`):** Minimizes $w^\top \Sigma w - \lambda \mu^\top w$ via SciPy SLSQP over ledoit/shrunk annualized sample covariance $\Sigma$ and annualized mean return $\mu$, with risk aversion $\lambda$ parameterized by `RiskTolerance` and `InvestmentObjective`. Policy bounds enforce per-asset `[min_w, max_w]`, per-class `[class_min, class_max]`, restricted zero-locks, and `sum(w) <= 1 - min_liquidity_weight`. When history is insufficient (`< 5` observations) or SLSQP diverges, a class-rule-aware deterministic equal-weight fallback clamps cleanly inside Decimal bounds.
- **Rebalancing (`src/financial/rebalancer.py`):** Processes forced liquidations of restricted assets and overweight trims first (`priority_sells`), followed by above-threshold sells and fee-scaled buys that respect cash reserve floors (`min_liquidity_weight`), turnover ceilings (`max_portfolio_turnover`), and 20 bps post-fee NAV headroom.

---

## 3. Identified Bottlenecks & 10x Scalability Roadmap

1. **Measured Bottleneck #1 — Sequential Per-Account Cycle Loop (`~84.34 ms / account-cycle`):**
   - Today's loop processes 50 accounts sequentially per cycle (`101.2s` for 1,200 account-cycles on local SQLite), scaling linearly ($10\times \approx 500$ accounts $\approx 1,012\text{s}$ sequentially).
   - **10x Remediation:** Because `SimulationAccountState` rows are strictly isolated across accounts and cycles synchronize only on the shared read-only `MarketSnapshot`, per-account optimization + execution within a cycle can be sharded across a Celery/RQ worker pool backed by PostgreSQL 16 connection pooling (`pgbouncer`) and row-level `FOR UPDATE`. With 10 workers, 500 clients × 24 months drops back to `~105s`.
2. **Measured Bottleneck #2 — Read-Path In-Memory Aggregation (`AnalyticsService` `430ms`, `compliance/summary` `197ms`):**
   - At 50 clients × 24 cycles (~12,000 `AgentExecution` rows, ~6,000 `ComplianceCheck` rows), Python loops load ORM rows into memory.
   - **10x Remediation:** Push counts/sums/averages into SQL `GROUP BY` / CTE queries (matching our count-weighted query in `/api/v1/agents`) and precompute summary columns per completed `SimulationCycle`.

---

## 4. Notable Defect Diagnoses During Engineering

- **`BUG-001` (Cold-Start Lock Re-Entrancy):** `get_session_factory()` acquired a non-reentrant `threading.Lock()` and called `get_engine()`, which tried to acquire the same lock -> instant deadlock on cold start. Resolved with `RLock` + pre-fetching `get_engine()` before locking.
- **`BUG-004` (Sequential Batch False Rejections):** When an approved multi-trade de-risking proposal ordered a secondary `SELL` ahead of an overweight trim `SELL`, Stage 2 single-order checks rejected trade #1 against the still-overweight position, aborting the valid de-risking trade. Resolved via `remaining_batch_specs` post-batch evaluation paired with an atomic savepoint rollback if any trade fails.
