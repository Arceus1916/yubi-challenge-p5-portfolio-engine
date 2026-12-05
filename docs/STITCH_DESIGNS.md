# Stitch UI Design Governance & Screen Mapping

Per `GEMINI.md` Sections 4.2 I/J and 19.1–19.4, every screen in `frontend/` is derived strictly from approved **Stitch** designs using the exclusive 3-color earth-toned palette (`#87A96B` Green, `#5A3E2B` Brown, `#D5851F` Amber), restrained gradients, and zero emojis (React SVG icons via `lucide-react` only).

- **Stitch Project:** `projects/10773739949335038736` (*Yubi Autonomous Portfolio Management System*)
- **Stitch Design System:** `assets/9657555335006469160` (*Yubi Institutional Portfolio Palette*)

## Approved Stitch Screens -> React Routes (`Appflow.docx` Sec. 11)

| Stitch Screen ID | Stitch Title | React Pages / Routes Covered | Key Visual & Structural Tokens Applied |
| :--- | :--- | :--- | :--- |
| `0237c90b0d3b4d46b5b14ce8c3265efe` | Yubi Institutional Portfolio Overview Dashboard | App Shell (`SideNavBar` 240px `#5A3E2B`, `TopNavBar` 56px Simulation Context Bar), `/dashboard` | 5 KPI summary cards, Equity Curve vs Benchmark chart (`#87A96B` / `#5A3E2B`), 10-Agent Health panel, Risk Profile Distribution, Audit Activity table |
| `8d065b77a3e34dc9b05d112643620f49` | Client Portfolio Detail & Policy Version Manager | `/clients`, `/clients/:clientId/{portfolio,profile,policy,transactions,performance,decisions}` | Client filterable directory, Client Mandate Header bar, sub-navigation tabs, Target vs Actual allocation bars, Live Simulation Holdings (`tabular-nums`), Immutable Policy Version editor (`#87A96B` publish CTA, `#D5851F` restricted chips) |
| `7a4a2ffa735b4c1c8e028fa380338620` | Simulation Console, Lifecycle Control & Run Comparison | `/simulations`, `/simulations/create`, `/simulations/:simulationId`, `/simulations/compare`, `/market-data` | Deterministic config pills, 24-month checkpoint timeline, Start/Pause/Resume/Stop/Recover controls, Cycle execution table, Side-by-side Run Comparison with comparability badge |
| `3d5382a501164a98b44f99fe3376ea69` | Institutional Compliance Boundary Inspector & Multi-Agent DAG Operations | `/agents`, `/agents/:agentId`, `/agents/executions`, `/decisions`, `/decisions/:proposalId`, `/compliance`, `/execution`, `/analytics`, `/reports` | Compliance safety banner (`0` confirmed breaches), 10-Node Agent DAG flow, Two-Stage Compliance Audit inspector, Prevented vs Confirmed violations (`#D5851F`), Filterable Execution ledger, CSV/PDF/JSON report export |

> **Palette Remediation Note:** Stitch's underlying Material token generator emits a fallback `error: #ba1a1a` CSS variable in unused theme metadata; the React implementation intentionally omits any red hues and routes all warnings, blocked trades, and policy violations strictly through Warm Amber (`#D5851F` / `#A35E0B` / `#FCF3E6`) in compliance with `GEMINI.md` Sec. 19.2.
