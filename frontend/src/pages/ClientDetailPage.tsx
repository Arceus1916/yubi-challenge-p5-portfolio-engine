import { useEffect, useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, CheckCircle2, History, Shield } from "lucide-react";
import { Link, NavLink, useParams } from "react-router-dom";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { api, ApiError } from "../api/client";
import {
  Card,
  EmptyState,
  ErrorBanner,
  LoadingState,
  StatusBadge,
  toneForStatus,
} from "../components/ui/Primitives";
import { useSimulationContext } from "../context/SimulationContext";
import type { InvestmentObjective, RiskTolerance } from "../types/api";
import {
  formatCurrencyPrecise,
  formatNumber,
  formatPercent,
  formatShortId,
  formatTimestamp,
} from "../utils/format";

const CLIENT_TABS = [
  { key: "portfolio", label: "Portfolio" },
  { key: "profile", label: "Profile" },
  { key: "policy", label: "Policy Rules" },
  { key: "transactions", label: "Transactions" },
  { key: "performance", label: "Performance" },
  { key: "decisions", label: "Decisions" },
];

export function ClientDetailPage({ activeTab }: { activeTab: string }) {
  const { clientId = "" } = useParams<{ clientId: string }>();
  const { activeSimulationId, activeSimulation } = useSimulationContext();
  const queryClient = useQueryClient();

  const clientQ = useQuery({
    queryKey: ["client-detail", clientId],
    queryFn: () => api.getClient(clientId),
    enabled: Boolean(clientId),
  });
  const policiesQ = useQuery({
    queryKey: ["client-policies", clientId],
    queryFn: () => api.listClientPolicies(clientId),
    enabled: Boolean(clientId),
  });
  const assetsQ = useQuery({
    queryKey: ["market-assets"],
    queryFn: () => api.listAssets(),
  });
  const simPortfolioQ = useQuery({
    queryKey: ["sim-client-portfolio", activeSimulationId, clientId],
    queryFn: () => api.getSimulationClientPortfolio(activeSimulationId!, clientId),
    enabled: Boolean(activeSimulationId && clientId),
  });

  const primaryAccountId = clientQ.data?.accounts[0]?.id;
  const decisionsQ = useQuery({
    queryKey: ["client-decisions", activeSimulationId, primaryAccountId],
    queryFn: () =>
      api.listDecisions({
        simulation_id: activeSimulationId ?? undefined,
        account_id: primaryAccountId,
        limit: 100,
      }),
    enabled: Boolean(primaryAccountId && activeTab === "decisions"),
  });

  const detail = clientQ.data;
  const activePolicy = detail?.active_policy ?? null;
  const policies = policiesQ.data ?? [];
  const assets = assetsQ.data ?? [];
  const assetById = new Map(assets.map((a) => [a.id, a]));

  // Policy update form state (synced lazily when editing)
  const [selectedHistoryId, setSelectedHistoryId] = useState<string | null>(null);
  const [objective, setObjective] = useState<InvestmentObjective | "">("");
  const [riskTol, setRiskTol] = useState<RiskTolerance | "">("");
  const [minLiq, setMinLiq] = useState("");
  const [maxConc, setMaxConc] = useState("");
  const [maxVol, setMaxVol] = useState("");
  const [maxDd, setMaxDd] = useState("");
  const [policyError, setPolicyError] = useState<string | null>(null);
  const [policySavedMsg, setPolicySavedMsg] = useState<string | null>(null);

  useEffect(() => {
    setSelectedHistoryId(null);
    setObjective("");
    setRiskTol("");
    setMinLiq("");
    setMaxConc("");
    setMaxVol("");
    setMaxDd("");
    setPolicyError(null);
    setPolicySavedMsg(null);
  }, [clientId]);

  const policyMutation = useMutation({
    mutationFn: (payload: Record<string, unknown>) => api.updateClientPolicy(clientId, payload),
    onSuccess: async (newVer) => {
      setPolicyError(null);
      setPolicySavedMsg(`Published immutable Policy v${newVer.version}`);
      setObjective("");
      setRiskTol("");
      setMinLiq("");
      setMaxConc("");
      setMaxVol("");
      setMaxDd("");
      await queryClient.invalidateQueries({ queryKey: ["client-detail", clientId] });
      await queryClient.invalidateQueries({ queryKey: ["client-policies", clientId] });
    },
    onError: (err) => {
      setPolicySavedMsg(null);
      setPolicyError(err instanceof ApiError ? err.message : "Failed to publish policy version");
    },
  });

  if (clientQ.isLoading) return <LoadingState label="Loading client workspace..." />;
  if (clientQ.error) return <ErrorBanner message={(clientQ.error as Error).message} />;
  if (!detail) return <EmptyState title="Client Not Found" description="Invalid client ID." />;

  const { client, accounts } = detail;
  const inspectedPolicy =
    policies.find((p) => p.id === selectedHistoryId) ?? activePolicy ?? policies[0] ?? null;

  const handlePublishPolicy = (e: FormEvent) => {
    e.preventDefault();
    if (!activePolicy) return;
    setPolicyError(null);
    setPolicySavedMsg(null);
    policyMutation.mutate({
      objective: objective || activePolicy.objective,
      risk_tolerance: riskTol || activePolicy.risk_tolerance,
      min_liquidity_weight: minLiq || activePolicy.min_liquidity_weight,
      max_asset_concentration: maxConc || activePolicy.max_asset_concentration,
      max_portfolio_volatility: (maxVol || activePolicy.max_portfolio_volatility) ?? null,
      max_drawdown: (maxDd || activePolicy.max_drawdown) ?? null,
      max_portfolio_turnover: activePolicy.max_portfolio_turnover,
      class_rules: activePolicy.class_rules.map((cr) => ({
        asset_class: cr.asset_class,
        permission: cr.permission,
        min_weight: cr.min_weight,
        max_weight: cr.max_weight,
      })),
      asset_rules: activePolicy.asset_rules.map((ar) => ({
        asset_id: ar.asset_id,
        permission: ar.permission,
        min_weight: ar.min_weight,
        max_weight: ar.max_weight,
      })),
    });
  };

  const simPortfolio = simPortfolioQ.data;
  const classAllocationMap = new Map<string, number>();
  (simPortfolio?.holdings ?? []).forEach((h) => {
    classAllocationMap.set(
      h.asset_class,
      (classAllocationMap.get(h.asset_class) ?? 0) + Number(h.weight) * 100,
    );
  });
  const classChartData = (activePolicy?.class_rules ?? []).map((cr) => ({
    assetClass: cr.asset_class,
    actualPct: Number((classAllocationMap.get(cr.asset_class) ?? 0).toFixed(2)),
    maxCapPct: Number((Number(cr.max_weight) * 100).toFixed(2)),
  }));

  return (
    <div className="space-y-6">
      {/* Breadcrumb + Client Header Bar */}
      <div className="space-y-3">
        <Link
          to="/clients"
          className="inline-flex items-center gap-1.5 text-xs font-mono text-espresso-mid hover:text-espresso"
        >
          <ArrowLeft className="w-3.5 h-3.5" />
          Clients / {client.client_code}
        </Link>

        <div className="bg-panel border border-espresso/15 rounded-lg p-5 flex flex-wrap items-center justify-between gap-4">
          <div>
            <div className="flex items-center gap-3">
              <h1 className="font-headline text-xl font-bold text-espresso">
                {client.client_code} — {client.display_name}
              </h1>
              <StatusBadge
                label={`Policy v${activePolicy?.version ?? 1} Active`}
                tone="sage"
              />
            </div>
            <div className="flex flex-wrap items-center gap-4 mt-2 text-xs text-espresso-mid font-mono">
              <span>Objective: {client.profile?.investment_objective ?? "--"}</span>
              <span>Risk: {client.profile?.risk_tolerance ?? "--"}</span>
              <span>
                Liquidity Reserve: {formatPercent(client.profile?.liquidity_requirement, 1)}
              </span>
              <span>Horizon: {client.profile?.investment_horizon_months ?? "--"}m</span>
            </div>
          </div>

          <div className="text-right">
            <div className="text-[11px] font-mono text-espresso-mid uppercase">
              {activeSimulation ? `Isolated Sim NAV (${activeSimulation.name})` : "Baseline Capital"}
            </div>
            <div className="font-mono text-2xl font-bold text-espresso tabular-nums">
              {formatCurrencyPrecise(
                simPortfolio?.total_value ?? client.primary_account?.initial_capital,
              )}
            </div>
          </div>
        </div>

        {/* Sub-navigation Tabs */}
        <nav className="flex flex-wrap gap-1 border-b border-espresso-border">
          {CLIENT_TABS.map((t) => (
            <NavLink
              key={t.key}
              to={`/clients/${clientId}/${t.key}`}
              className={({ isActive }) =>
                `px-4 py-2 text-xs font-headline font-semibold border-b-2 transition-colors ${
                  isActive || activeTab === t.key
                    ? "border-sage text-espresso"
                    : "border-transparent text-espresso-mid hover:text-espresso"
                }`
              }
            >
              {t.label}
            </NavLink>
          ))}
        </nav>
      </div>

      {/* TAB: PORTFOLIO */}
      {activeTab === "portfolio" && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
          <div className="lg:col-span-7 space-y-6">
            <Card
              title="Asset Class Actual Exposure vs Policy Cap (%)"
              subtitle="Isolated simulation holdings compared against active policy bounds"
            >
              {classChartData.length === 0 ? (
                <EmptyState
                  title="No Policy Class Rules"
                  description="No asset-class limits defined on active policy."
                />
              ) : (
                <div className="h-60">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={classChartData}>
                      <CartesianGrid stroke="#DFD7CF" strokeDasharray="3 3" />
                      <XAxis dataKey="assetClass" tick={{ fontSize: 11, fill: "#5A3E2B" }} />
                      <YAxis
                        tickFormatter={(v) => `${v}%`}
                        tick={{ fontSize: 11, fill: "#7A6353" }}
                      />
                      <Tooltip />
                      <Bar dataKey="actualPct" name="Actual %" fill="#5A3E2B" radius={[4, 4, 0, 0]} />
                      <Bar dataKey="maxCapPct" name="Policy Max %" fill="#87A96B" radius={[4, 4, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              )}
            </Card>

            <Card
              title="Live Simulation Holdings"
              subtitle={
                simPortfolio
                  ? `Cash: ${formatCurrencyPrecise(simPortfolio.cash_balance)} | Holdings: ${formatCurrencyPrecise(simPortfolio.holdings_value)}`
                  : "Select an active simulation to inspect holdings"
              }
            >
              {simPortfolioQ.isLoading ? (
                <LoadingState label="Loading simulation holdings..." />
              ) : simPortfolioQ.error ? (
                <ErrorBanner message={(simPortfolioQ.error as Error).message} />
              ) : (simPortfolio?.holdings ?? []).length === 0 ? (
                <EmptyState
                  title="100% Cash / No Positions Held"
                  description="Either simulation has not started yet or this account currently holds cash only."
                />
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left border-collapse">
                    <thead>
                      <tr className="border-b border-espresso/20 text-[11px] font-headline font-semibold text-espresso uppercase">
                        <th className="py-2 pr-3">Ticker</th>
                        <th className="py-2 pr-3">Class</th>
                        <th className="py-2 pr-3 text-right">Qty</th>
                        <th className="py-2 pr-3 text-right">Avg Cost</th>
                        <th className="py-2 pr-3 text-right">Mkt Price</th>
                        <th className="py-2 pr-3 text-right">Market Value</th>
                        <th className="py-2 text-right">Weight</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-espresso-soft text-xs font-mono tabular-nums">
                      {simPortfolio!.holdings.map((h) => (
                        <tr key={h.asset_id} className="hover:bg-canvas">
                          <td className="py-2 pr-3 font-semibold text-espresso">{h.symbol}</td>
                          <td className="py-2 pr-3 text-espresso-mid">{h.asset_class}</td>
                          <td className="py-2 pr-3 text-right">{formatNumber(h.quantity, 4)}</td>
                          <td className="py-2 pr-3 text-right">
                            {formatCurrencyPrecise(h.average_cost)}
                          </td>
                          <td className="py-2 pr-3 text-right">
                            {h.market_price ? formatCurrencyPrecise(h.market_price) : "--"}
                          </td>
                          <td className="py-2 pr-3 text-right font-semibold text-espresso-dark">
                            {formatCurrencyPrecise(h.market_value)}
                          </td>
                          <td className="py-2 text-right text-sage-deep font-semibold">
                            {formatPercent(h.weight, 2)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </Card>
          </div>

          <div className="lg:col-span-5">
            <Card
              title={`Active Policy v${activePolicy?.version ?? 1} Summary`}
              subtitle="Non-bypassable compliance boundaries enforced by ComplianceEngine"
              right={
                <Link
                  to={`/clients/${clientId}/policy`}
                  className="text-xs font-mono text-sage-deep hover:underline font-semibold"
                >
                  Edit / Publish v{(activePolicy?.version ?? 1) + 1}
                </Link>
              }
            >
              {activePolicy ? (
                <div className="space-y-4 text-xs">
                  <div className="grid grid-cols-2 gap-3 font-mono">
                    <div className="p-2.5 rounded bg-canvas border border-espresso-border">
                      <div className="text-[11px] text-espresso-mid">Min Liquidity</div>
                      <div className="text-sm font-semibold text-espresso mt-0.5">
                        {formatPercent(activePolicy.min_liquidity_weight, 1)}
                      </div>
                    </div>
                    <div className="p-2.5 rounded bg-canvas border border-espresso-border">
                      <div className="text-[11px] text-espresso-mid">Max Concentration</div>
                      <div className="text-sm font-semibold text-espresso mt-0.5">
                        {formatPercent(activePolicy.max_asset_concentration, 1)}
                      </div>
                    </div>
                    <div className="p-2.5 rounded bg-canvas border border-espresso-border">
                      <div className="text-[11px] text-espresso-mid">Max Volatility</div>
                      <div className="text-sm font-semibold text-espresso mt-0.5">
                        {formatPercent(activePolicy.max_portfolio_volatility, 1)}
                      </div>
                    </div>
                    <div className="p-2.5 rounded bg-canvas border border-espresso-border">
                      <div className="text-[11px] text-espresso-mid">Max Drawdown</div>
                      <div className="text-sm font-semibold text-espresso mt-0.5">
                        {formatPercent(activePolicy.max_drawdown, 1)}
                      </div>
                    </div>
                  </div>

                  <div>
                    <div className="font-headline font-semibold text-espresso mb-2">
                      Asset Class Rules
                    </div>
                    <div className="space-y-1.5 font-mono">
                      {activePolicy.class_rules.map((cr) => (
                        <div
                          key={cr.id}
                          className="flex items-center justify-between py-1.5 px-2.5 rounded bg-canvas border border-espresso-soft"
                        >
                          <span className="font-semibold text-espresso-dark">{cr.asset_class}</span>
                          <div className="flex items-center gap-2">
                            <span className="text-espresso-mid">
                              {formatPercent(cr.min_weight, 0)} – {formatPercent(cr.max_weight, 0)}
                            </span>
                            <StatusBadge label={cr.permission} tone={toneForStatus(cr.permission)} />
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>

                  {activePolicy.asset_rules.length > 0 && (
                    <div>
                      <div className="font-headline font-semibold text-espresso mb-2">
                        Asset-Specific Restrictions / Overrides
                      </div>
                      <div className="flex flex-wrap gap-2">
                        {activePolicy.asset_rules.map((ar) => {
                          const sym = assetById.get(ar.asset_id)?.symbol ?? formatShortId(ar.asset_id);
                          return (
                            <StatusBadge
                              key={ar.id}
                              label={`${sym}: ${ar.permission} (${formatPercent(ar.max_weight, 0)})`}
                              tone={toneForStatus(ar.permission)}
                            />
                          );
                        })}
                      </div>
                    </div>
                  )}
                </div>
              ) : (
                <EmptyState title="No Active Policy" description="No policy found for this client." />
              )}
            </Card>
          </div>
        </div>
      )}

      {/* TAB: PROFILE */}
      {activeTab === "profile" && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          <Card title="Investment Profile" subtitle="Client mandate & horizon parameters">
            <dl className="grid grid-cols-2 gap-4 text-xs">
              <div>
                <dt className="text-espresso-mid">Client Code</dt>
                <dd className="font-mono font-semibold text-espresso mt-0.5">{client.client_code}</dd>
              </div>
              <div>
                <dt className="text-espresso-mid">Status</dt>
                <dd className="mt-0.5">
                  <StatusBadge label={client.status} tone={toneForStatus(client.status)} />
                </dd>
              </div>
              <div>
                <dt className="text-espresso-mid">Investment Objective</dt>
                <dd className="font-mono font-semibold mt-0.5">
                  {client.profile?.investment_objective ?? "--"}
                </dd>
              </div>
              <div>
                <dt className="text-espresso-mid">Risk Tolerance</dt>
                <dd className="font-mono font-semibold mt-0.5">
                  {client.profile?.risk_tolerance ?? "--"}
                </dd>
              </div>
              <div>
                <dt className="text-espresso-mid">Horizon</dt>
                <dd className="font-mono mt-0.5">
                  {client.profile?.investment_horizon_months ?? "--"} months
                </dd>
              </div>
              <div>
                <dt className="text-espresso-mid">Experience</dt>
                <dd className="font-mono mt-0.5">
                  {client.profile?.investment_experience ?? "INSTITUTIONAL"}
                </dd>
              </div>
            </dl>
          </Card>

          <Card
            title="Baseline Accounts (Immutable During Simulation)"
            subtitle="INV-09: Simulation runs operate strictly on isolated copies"
          >
            <div className="space-y-3">
              {accounts.map((a) => (
                <div
                  key={a.id}
                  className="p-3 rounded border border-espresso-border bg-canvas flex items-center justify-between text-xs font-mono"
                >
                  <div>
                    <div className="font-semibold text-espresso">{a.account_code}</div>
                    <div className="text-espresso-mid">
                      v{a.account_version} | {a.account_type} | {a.base_currency}
                    </div>
                  </div>
                  <div className="text-right">
                    <div className="font-semibold text-espresso-dark">
                      {formatCurrencyPrecise(a.cash_balance)}
                    </div>
                    <StatusBadge label={a.status} tone={toneForStatus(a.status)} />
                  </div>
                </div>
              ))}
            </div>
          </Card>
        </div>
      )}

      {/* TAB: POLICY VERSIONING */}
      {activeTab === "policy" && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
          <Card
            className="lg:col-span-5"
            title="Immutable Policy Version History"
            subtitle={`${policies.length} version(s) recorded — historical versions are never overwritten`}
            right={<History className="w-4 h-4 text-espresso-mid" />}
          >
            <div className="space-y-2">
              {policiesQ.isLoading ? (
                <LoadingState label="Loading policy versions..." />
              ) : policiesQ.error ? (
                <ErrorBanner message={(policiesQ.error as Error).message} />
              ) : (
                policies.map((p) => (
                  <button
                    key={p.id}
                    type="button"
                    onClick={() => setSelectedHistoryId(p.id)}
                    className={`w-full text-left p-3 rounded border transition-colors text-xs ${
                      inspectedPolicy?.id === p.id
                        ? "border-sage bg-sage-soft/50"
                        : "border-espresso-border bg-canvas hover:bg-espresso-soft/50"
                    }`}
                  >
                    <div className="flex items-center justify-between">
                      <span className="font-mono font-bold text-espresso">Policy v{p.version}</span>
                      <StatusBadge
                        label={p.is_active ? "ACTIVE" : "SUPERSEDED"}
                        tone={p.is_active ? "sage" : "neutral"}
                      />
                    </div>
                    <div className="font-mono text-espresso-mid mt-1">
                      {p.objective} | {p.risk_tolerance} | Liq {formatPercent(p.min_liquidity_weight, 1)}
                    </div>
                    <div className="font-mono text-[11px] text-espresso-muted mt-0.5">
                      Effective: {formatTimestamp(p.effective_from)}
                    </div>
                  </button>
                ))
              )}
            </div>

            {inspectedPolicy && (
              <div className="mt-4 pt-4 border-t border-espresso-border text-xs space-y-2 font-mono">
                <div className="font-headline font-semibold text-espresso">
                  Inspected Rules (v{inspectedPolicy.version})
                </div>
                {inspectedPolicy.class_rules.map((cr) => (
                  <div key={cr.id} className="flex justify-between">
                    <span>{cr.asset_class}</span>
                    <span>
                      {cr.permission} [{formatPercent(cr.min_weight, 0)} - {formatPercent(cr.max_weight, 0)}]
                    </span>
                  </div>
                ))}
              </div>
            )}
          </Card>

          <Card
            className="lg:col-span-7"
            title={`Publish New Policy Version v${(activePolicy?.version ?? 1) + 1}`}
            subtitle="Creates an immutable new version while preserving class & asset overrides"
            right={<Shield className="w-4 h-4 text-sage-deep" />}
          >
            <form onSubmit={handlePublishPolicy} className="space-y-4 text-xs">
              {policyError && <ErrorBanner message={policyError} />}
              {policySavedMsg && (
                <div className="flex items-center gap-2 rounded border border-sage-border bg-sage-soft px-3 py-2 text-sage-deep font-mono">
                  <CheckCircle2 className="w-4 h-4" />
                  <span>{policySavedMsg}</span>
                </div>
              )}

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <label className="block">
                  <span className="font-medium text-espresso">Objective</span>
                  <select
                    value={objective || activePolicy?.objective || "BALANCED"}
                    onChange={(e) => setObjective(e.target.value as InvestmentObjective)}
                    className="mt-1 w-full rounded border border-espresso-border bg-canvas px-3 py-2 font-mono"
                  >
                    <option value="PRESERVATION">PRESERVATION</option>
                    <option value="INCOME">INCOME</option>
                    <option value="BALANCED">BALANCED</option>
                    <option value="GROWTH">GROWTH</option>
                    <option value="AGGRESSIVE_GROWTH">AGGRESSIVE_GROWTH</option>
                  </select>
                </label>

                <label className="block">
                  <span className="font-medium text-espresso">Risk Tolerance</span>
                  <select
                    value={riskTol || activePolicy?.risk_tolerance || "MODERATE"}
                    onChange={(e) => setRiskTol(e.target.value as RiskTolerance)}
                    className="mt-1 w-full rounded border border-espresso-border bg-canvas px-3 py-2 font-mono"
                  >
                    <option value="CONSERVATIVE">CONSERVATIVE</option>
                    <option value="MODERATE">MODERATE</option>
                    <option value="AGGRESSIVE">AGGRESSIVE</option>
                  </select>
                </label>

                <label className="block">
                  <span className="font-medium text-espresso">Min Liquidity Weight (0–1)</span>
                  <input
                    type="text"
                    value={minLiq || activePolicy?.min_liquidity_weight || "0.05"}
                    onChange={(e) => setMinLiq(e.target.value)}
                    className="mt-1 w-full rounded border border-espresso-border bg-canvas px-3 py-2 font-mono tabular-nums"
                  />
                </label>

                <label className="block">
                  <span className="font-medium text-espresso">Max Asset Concentration (0–1)</span>
                  <input
                    type="text"
                    value={maxConc || activePolicy?.max_asset_concentration || "0.25"}
                    onChange={(e) => setMaxConc(e.target.value)}
                    className="mt-1 w-full rounded border border-espresso-border bg-canvas px-3 py-2 font-mono tabular-nums"
                  />
                </label>

                <label className="block">
                  <span className="font-medium text-espresso">Max Volatility (0–1)</span>
                  <input
                    type="text"
                    value={maxVol || activePolicy?.max_portfolio_volatility || ""}
                    onChange={(e) => setMaxVol(e.target.value)}
                    placeholder="e.g. 0.15"
                    className="mt-1 w-full rounded border border-espresso-border bg-canvas px-3 py-2 font-mono tabular-nums"
                  />
                </label>

                <label className="block">
                  <span className="font-medium text-espresso">Max Drawdown (0–1)</span>
                  <input
                    type="text"
                    value={maxDd || activePolicy?.max_drawdown || ""}
                    onChange={(e) => setMaxDd(e.target.value)}
                    placeholder="e.g. 0.15"
                    className="mt-1 w-full rounded border border-espresso-border bg-canvas px-3 py-2 font-mono tabular-nums"
                  />
                </label>
              </div>

              <div className="pt-2 flex justify-end">
                <button
                  type="submit"
                  disabled={policyMutation.isPending}
                  className="px-4 py-2 rounded bg-sage text-panel font-headline font-semibold hover:bg-sage-deep disabled:opacity-50"
                >
                  {policyMutation.isPending
                    ? "Validating Policy..."
                    : `Publish Immutable Policy v${(activePolicy?.version ?? 1) + 1}`}
                </button>
              </div>
            </form>
          </Card>
        </div>
      )}

      {/* TAB: TRANSACTIONS */}
      {activeTab === "transactions" && (
        <Card
          title="Isolated Simulation Transactions"
          subtitle="All settled executions for this account inside the selected simulation"
        >
          {simPortfolioQ.isLoading ? (
            <LoadingState />
          ) : simPortfolioQ.error ? (
            <ErrorBanner message={(simPortfolioQ.error as Error).message} />
          ) : (simPortfolio?.transactions ?? []).length === 0 ? (
            <EmptyState
              title="No Executed Transactions"
              description="No executed simulation orders exist for this account in the selected simulation."
            />
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left border-collapse text-xs font-mono tabular-nums">
                <thead>
                  <tr className="border-b border-espresso/20 text-[11px] font-headline text-espresso uppercase">
                    <th className="py-2 pr-3">Date</th>
                    <th className="py-2 pr-3">Ticker</th>
                    <th className="py-2 pr-3">Side</th>
                    <th className="py-2 pr-3 text-right">Qty</th>
                    <th className="py-2 pr-3 text-right">Exec Price</th>
                    <th className="py-2 pr-3 text-right">Gross</th>
                    <th className="py-2 pr-3 text-right">Fees</th>
                    <th className="py-2 pr-3 text-right">Net Cash</th>
                    <th className="py-2 text-right">Proposal</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-espresso-soft">
                  {simPortfolio!.transactions.map((tx) => (
                    <tr key={tx.id} className="hover:bg-canvas">
                      <td className="py-2 pr-3 text-espresso-mid">{tx.simulation_date}</td>
                      <td className="py-2 pr-3 font-semibold text-espresso">{tx.symbol}</td>
                      <td className="py-2 pr-3">
                        <StatusBadge
                          label={tx.side}
                          tone={tx.side === "BUY" ? "sage" : "espresso"}
                        />
                      </td>
                      <td className="py-2 pr-3 text-right">{formatNumber(tx.quantity, 4)}</td>
                      <td className="py-2 pr-3 text-right">
                        {formatCurrencyPrecise(tx.execution_price)}
                      </td>
                      <td className="py-2 pr-3 text-right">{formatCurrencyPrecise(tx.gross_value)}</td>
                      <td className="py-2 pr-3 text-right text-espresso-mid">
                        {formatCurrencyPrecise(tx.fees)}
                      </td>
                      <td className="py-2 pr-3 text-right font-semibold">
                        {formatCurrencyPrecise(tx.net_cash_change)}
                      </td>
                      <td className="py-2 text-right">
                        {tx.proposal_id ? (
                          <Link
                            to={`/decisions/${tx.proposal_id}`}
                            className="text-sage-deep hover:underline"
                          >
                            {formatShortId(tx.proposal_id)}
                          </Link>
                        ) : (
                          "--"
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      )}

      {/* TAB: PERFORMANCE */}
      {activeTab === "performance" && (
        <Card
          title="Cycle-by-Cycle Portfolio NAV Trajectory"
          subtitle="Portfolio valuation snapshots across completed simulation cycles"
        >
          {simPortfolioQ.isLoading ? (
            <LoadingState />
          ) : simPortfolioQ.error ? (
            <ErrorBanner message={(simPortfolioQ.error as Error).message} />
          ) : (simPortfolio?.snapshots ?? []).length === 0 ? (
            <EmptyState
              title="No Performance Snapshots"
              description="Run the active simulation to record cycle snapshots for this account."
            />
          ) : (
            <div className="h-72">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart
                  data={simPortfolio!.snapshots.map((s) => ({
                    date: s.snapshot_date,
                    nav: Number(s.total_value),
                    cumPct: Number(((s.cumulative_return ?? 0) * 100).toFixed(2)),
                  }))}
                >
                  <CartesianGrid stroke="#DFD7CF" strokeDasharray="3 3" />
                  <XAxis dataKey="date" tick={{ fontSize: 11, fill: "#7A6353" }} />
                  <YAxis
                    tickFormatter={(v) => formatCurrencyPrecise(v)}
                    tick={{ fontSize: 11, fill: "#7A6353" }}
                    domain={["auto", "auto"]}
                  />
                  <Tooltip />
                  <Line type="monotone" dataKey="nav" name="Total NAV" stroke="#87A96B" strokeWidth={2.5} />
                </LineChart>
              </ResponsiveContainer>
            </div>
          )}
        </Card>
      )}

      {/* TAB: DECISIONS */}
      {activeTab === "decisions" && (
        <Card
          title="Strategy Proposals & Compliance Decisions"
          subtitle="Inspect proposal lineage, risk assessments, and two-stage compliance checks"
        >
          {decisionsQ.isLoading ? (
            <LoadingState />
          ) : decisionsQ.error ? (
            <ErrorBanner message={(decisionsQ.error as Error).message} />
          ) : (decisionsQ.data ?? []).length === 0 ? (
            <EmptyState
              title="No Decisions Recorded"
              description="No proposals exist for this account in the selected simulation."
            />
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left border-collapse text-xs font-mono">
                <thead>
                  <tr className="border-b border-espresso/20 text-[11px] font-headline text-espresso uppercase">
                    <th className="py-2 pr-4">Created</th>
                    <th className="py-2 pr-4">Proposal ID</th>
                    <th className="py-2 pr-4">Type</th>
                    <th className="py-2 pr-4">Status</th>
                    <th className="py-2 text-right">Audit Chain</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-espresso-soft">
                  {decisionsQ.data!.map((d) => (
                    <tr key={d.id} className="hover:bg-canvas">
                      <td className="py-2 pr-4 text-espresso-mid">{formatTimestamp(d.created_at)}</td>
                      <td className="py-2 pr-4 text-espresso-dark">{formatShortId(d.id)}</td>
                      <td className="py-2 pr-4">{d.proposal_type}</td>
                      <td className="py-2 pr-4">
                        <StatusBadge label={d.status} tone={toneForStatus(d.status)} />
                      </td>
                      <td className="py-2 text-right">
                        <Link
                          to={`/decisions/${d.id}`}
                          className="text-sage-deep hover:underline font-semibold"
                        >
                          Inspect Chain
                        </Link>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      )}
    </div>
  );
}
