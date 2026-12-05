import { useQuery } from "@tanstack/react-query";
import {
  Activity,
  Bot,
  Briefcase,
  ShieldAlert,
  ShieldCheck,
  TrendingUp,
} from "lucide-react";
import { Link } from "react-router-dom";
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { api } from "../api/client";
import {
  Card,
  EmptyState,
  ErrorBanner,
  KpiCard,
  LoadingState,
  StatusBadge,
} from "../components/ui/Primitives";
import { useSimulationContext } from "../context/SimulationContext";
import { formatCurrency, formatPercent, formatShortId, formatTimestamp } from "../utils/format";

export function DashboardPage() {
  const { activeSimulation } = useSimulationContext();
  const simId = activeSimulation?.id;

  const clientsQ = useQuery({
    queryKey: ["clients-all"],
    queryFn: () => api.listClients({ limit: 500 }),
  });
  const agentsQ = useQuery({
    queryKey: ["agents-list"],
    queryFn: api.listAgents,
  });
  const analyticsQ = useQuery({
    queryKey: ["simulation-analytics", simId],
    queryFn: () => api.getSimulationAnalytics(simId!),
    enabled: Boolean(simId),
  });
  const auditsQ = useQuery({
    queryKey: ["audit-events", simId],
    queryFn: () => api.listAuditEvents({ simulation_id: simId, limit: 8 }),
  });

  if (clientsQ.isLoading || agentsQ.isLoading) {
    return <LoadingState label="Loading portfolio command center..." />;
  }
  if (clientsQ.error) return <ErrorBanner message={(clientsQ.error as Error).message} />;
  if (agentsQ.error) return <ErrorBanner message={(agentsQ.error as Error).message} />;

  const clients = clientsQ.data?.items ?? [];
  const totalBaselineAum = clients.reduce(
    (sum, c) => sum + Number(c.primary_account?.initial_capital ?? 0),
    0,
  );

  const riskCounts = {
    CONSERVATIVE: clients.filter((c) => c.profile?.risk_tolerance === "CONSERVATIVE").length,
    MODERATE: clients.filter((c) => c.profile?.risk_tolerance === "MODERATE").length,
    AGGRESSIVE: clients.filter((c) => c.profile?.risk_tolerance === "AGGRESSIVE").length,
  };

  const analytics = analyticsQ.data;
  const equityCurve = analytics?.equity_curve ?? [];
  const latestCurvePoint = equityCurve.length > 0 ? equityCurve[equityCurve.length - 1] : null;
  const displayedAum = latestCurvePoint ? latestCurvePoint.total_value : totalBaselineAum;

  const aggReturn = analytics?.aggregate_metrics?.total_return ?? null;
  const bmReturn = analytics?.aggregate_metrics?.benchmark_return ?? null;
  const compSummary = analytics?.compliance_summary;
  const breaches = compSummary?.confirmed_breaches ?? 0;
  const executedOrders = compSummary?.executed_orders ?? 0;
  const prevented = compSummary?.prevented_rejections ?? 0;

  const agents = agentsQ.data ?? [];
  const avgAgentLatency =
    agents.length > 0
      ? (
          agents.reduce((acc, a) => acc + (a.stats.avg_ms || 0), 0) / agents.length
        ).toFixed(1)
      : "0.0";

  const chartData = equityCurve.map((pt) => {
    const startVal = equityCurve[0]?.total_value || totalBaselineAum || 1;
    return {
      cycle: `C${String(pt.cycle_number).padStart(2, "0")}`,
      marketDate: pt.market_date,
      portfolioNav: pt.total_value,
      portfolioReturnPct: Number((((pt.total_value - startVal) / startVal) * 100).toFixed(2)),
    };
  });

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-headline text-2xl font-bold text-espresso tracking-tight">
            Portfolio &amp; Governance Overview
          </h1>
          <p className="text-xs text-espresso-mid mt-0.5">
            Institutional autonomous mandate supervision across {clients.length} isolated client accounts.
          </p>
        </div>
        <div className="flex items-center gap-3">
          {activeSimulation && (
            <span className="font-mono text-xs text-espresso-mid tabular-nums">
              Horizon: {activeSimulation.start_date} to {activeSimulation.end_date}
            </span>
          )}
          <Link
            to="/simulations/create"
            className="px-3 py-1.5 rounded bg-sage text-panel font-headline text-xs font-semibold hover:bg-sage-deep transition-colors"
          >
            New Simulation
          </Link>
        </div>
      </div>

      {/* Top Row: 5 KPI Summary Cards */}
      <section aria-label="Key Performance Indicators" className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-4">
        <KpiCard
          label="Total Managed AUM"
          value={formatCurrency(displayedAum)}
          sublabel={`${clients.length} Client Accounts`}
          icon={<Briefcase className="w-4 h-4" />}
          tone="espresso"
        />
        <KpiCard
          label="Cumulative Portfolio Return"
          value={formatPercent(aggReturn, 2, true)}
          sublabel={bmReturn !== null ? `vs ${formatPercent(bmReturn, 2, true)} SPY` : "Run simulation"}
          icon={<TrendingUp className="w-4 h-4 text-sage-deep" />}
          tone={aggReturn !== null && aggReturn >= 0 ? "sage" : "amber"}
        />
        <KpiCard
          label="Confirmed Breaches"
          value={String(breaches)}
          sublabel={breaches === 0 ? "100% COMPLIANT" : "ACTION REQUIRED"}
          icon={<ShieldCheck className="w-4 h-4 text-sage-deep" />}
          tone={breaches === 0 ? "sage" : "amber"}
        />
        <KpiCard
          label="Executed Orders"
          value={executedOrders.toLocaleString()}
          sublabel={
            analytics
              ? `${analytics.compliance_summary.total_proposals} Proposals`
              : "Awaiting run"
          }
          icon={<Activity className="w-4 h-4" />}
          tone="espresso"
        />
        <KpiCard
          label="Prevented Rejections"
          value={prevented.toLocaleString()}
          sublabel="PRE-TRADE BLOCKED"
          icon={<ShieldAlert className="w-4 h-4 text-amberwarn" />}
          tone="amber"
        />
      </section>

      {/* Middle Row: 8-Col Equity Curve + 4-Col Compliance & Agent Health */}
      <section className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        <Card
          className="lg:col-span-8"
          title="Aggregate Portfolio Valuation Curve"
          subtitle={
            activeSimulation
              ? `Real simulated total NAV across ${activeSimulation.name}`
              : "Select or run a simulation to inspect multi-cycle NAV trajectory"
          }
          right={
            bmReturn !== null && (
              <span className="font-mono text-xs text-espresso-mid tabular-nums">
                Benchmark Return: {formatPercent(bmReturn, 2, true)}
              </span>
            )
          }
        >
          {analyticsQ.isLoading ? (
            <LoadingState label="Computing aggregate curve..." />
          ) : analyticsQ.error ? (
            <ErrorBanner message={(analyticsQ.error as Error).message} />
          ) : chartData.length === 0 ? (
            <EmptyState
              title="No Completed Simulation Cycles Yet"
              description="Create and run a simulation from the Simulations console to visualize the 24-month portfolio trajectory."
              action={
                <Link
                  to="/simulations"
                  className="px-3 py-1.5 rounded bg-espresso text-panel text-xs font-semibold hover:bg-espresso-dark"
                >
                  Open Simulations
                </Link>
              }
            />
          ) : (
            <div className="h-72 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={chartData} margin={{ top: 10, right: 16, left: 10, bottom: 0 }}>
                  <CartesianGrid stroke="#DFD7CF" strokeDasharray="3 3" />
                  <XAxis dataKey="cycle" tick={{ fontSize: 11, fill: "#7A6353" }} />
                  <YAxis
                    tickFormatter={(v) => `$${(Number(v) / 1_000_000).toFixed(2)}M`}
                    tick={{ fontSize: 11, fill: "#7A6353" }}
                    domain={["auto", "auto"]}
                  />
                  <Tooltip
                    formatter={(val: number) => [formatCurrency(val), "Total NAV"]}
                    contentStyle={{
                      backgroundColor: "#FFFFFF",
                      borderColor: "#DFD7CF",
                      fontSize: "12px",
                    }}
                  />
                  <Line
                    type="monotone"
                    dataKey="portfolioNav"
                    stroke="#87A96B"
                    strokeWidth={2.5}
                    dot={{ r: 2.5, fill: "#87A96B" }}
                    activeDot={{ r: 5, fill: "#5A3E2B" }}
                  />
                </LineChart>
              </ResponsiveContainer>
            </div>
          )}
        </Card>

        <Card
          className="lg:col-span-4 flex flex-col justify-between"
          title="Compliance & Agent Health"
          subtitle="Specialist execution pipeline status"
          right={<StatusBadge label={`${agents.length} REGISTERED`} tone="sage" />}
        >
          <div className="space-y-4">
            <div className="grid grid-cols-2 gap-3">
              <div className="bg-canvas border border-espresso-border rounded p-2.5">
                <div className="text-[11px] text-espresso-mid">Total Proposals</div>
                <div className="font-mono text-lg font-semibold text-espresso tabular-nums mt-0.5">
                  {compSummary?.total_proposals ?? 0}
                </div>
              </div>
              <div className="bg-canvas border border-espresso-border rounded p-2.5">
                <div className="text-[11px] text-espresso-mid">Mean Latency</div>
                <div className="font-mono text-lg font-semibold text-sage-deep tabular-nums mt-0.5">
                  {avgAgentLatency}ms
                </div>
              </div>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-x-4 gap-y-2 text-xs">
              {agents.map((a) => (
                <div
                  key={a.id}
                  className="flex items-center justify-between py-1 border-b border-espresso-soft"
                >
                  <span className="text-espresso-dark truncate flex items-center gap-1.5">
                    <Bot className="w-3 h-3 text-espresso-mid shrink-0" />
                    {a.name}
                  </span>
                  <span
                    className={`w-2 h-2 rounded-full shrink-0 ${
                      a.stats.failed > 0 ? "bg-amberwarn" : "bg-sage"
                    }`}
                    title={`${a.stats.success} ok / ${a.stats.failed} failed`}
                  />
                </div>
              ))}
            </div>
          </div>

          <div className="mt-4 pt-3 border-t border-espresso-border flex items-center justify-between text-[11px] font-mono text-espresso-mid">
            <span>Breaches: {breaches}</span>
            <Link to="/agents" className="text-sage-deep hover:underline font-semibold">
              Inspect Agent DAG
            </Link>
          </div>
        </Card>
      </section>

      {/* Bottom Row: Risk Profile Distribution + Recent Audit Activity */}
      <section className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        <Card
          className="lg:col-span-4 flex flex-col justify-between"
          title="Client Distribution by Risk Profile"
          subtitle={`${clients.length} institutional mandates across 3 risk tiers`}
        >
          <div className="space-y-4">
            {[
              { label: "Conservative", count: riskCounts.CONSERVATIVE, bar: "bg-sage" },
              { label: "Moderate", count: riskCounts.MODERATE, bar: "bg-espresso" },
              { label: "Aggressive", count: riskCounts.AGGRESSIVE, bar: "bg-amberwarn" },
            ].map((tier) => {
              const pct = clients.length > 0 ? Math.round((tier.count / clients.length) * 100) : 0;
              return (
                <div key={tier.label}>
                  <div className="flex items-center justify-between text-xs mb-1.5">
                    <span className="font-medium text-espresso-dark">{tier.label}</span>
                    <span className="font-mono text-espresso-mid tabular-nums">
                      {tier.count} Clients ({pct}%)
                    </span>
                  </div>
                  <div className="w-full h-2.5 bg-espresso-soft rounded-full overflow-hidden">
                    <div className={`h-full rounded-full ${tier.bar}`} style={{ width: `${pct}%` }} />
                  </div>
                </div>
              );
            })}
          </div>
          <div className="mt-6 pt-3 border-t border-espresso-border flex items-center justify-between text-xs">
            <span className="text-espresso-mid">Baseline Capital Pool</span>
            <span className="font-mono font-semibold text-espresso tabular-nums">
              {formatCurrency(totalBaselineAum)}
            </span>
          </div>
        </Card>

        <Card
          className="lg:col-span-8"
          title="Recent Audit Activity"
          subtitle="Immutable compliance checks, execution events, and simulation milestones"
          right={
            <Link to="/compliance" className="text-xs font-mono text-sage-deep hover:underline">
              Full Compliance View
            </Link>
          }
        >
          {auditsQ.isLoading ? (
            <LoadingState label="Loading audit stream..." />
          ) : auditsQ.error ? (
            <ErrorBanner message={(auditsQ.error as Error).message} />
          ) : (auditsQ.data ?? []).length === 0 ? (
            <EmptyState
              title="No Audit Events Recorded"
              description="Audit events appear here automatically when clients, policies, compliance gates, or simulations run."
            />
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left border-collapse">
                <thead>
                  <tr className="border-b border-espresso/20 text-[11px] font-headline font-semibold text-espresso uppercase tracking-wider">
                    <th className="py-2 pr-4">Timestamp</th>
                    <th className="py-2 pr-4">Actor</th>
                    <th className="py-2 pr-4">Event Type</th>
                    <th className="py-2 pr-4">Entity</th>
                    <th className="py-2 text-right">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-espresso-soft text-xs">
                  {(auditsQ.data ?? []).map((ev) => (
                    <tr key={ev.id} className="hover:bg-canvas transition-colors">
                      <td className="py-2 pr-4 font-mono text-espresso-mid tabular-nums whitespace-nowrap">
                        {formatTimestamp(ev.occurred_at)}
                      </td>
                      <td className="py-2 pr-4 font-medium text-espresso-dark">{ev.actor_type}</td>
                      <td className="py-2 pr-4 font-mono text-espresso-dark">{ev.event_type}</td>
                      <td className="py-2 pr-4 font-mono text-espresso-mid tabular-nums">
                        {ev.entity_type}:{formatShortId(ev.entity_id)}
                      </td>
                      <td className="py-2 text-right">
                        <StatusBadge
                          label={ev.event_type.includes("REJECT") || ev.event_type.includes("FAIL") ? "BLOCKED" : "LOGGED"}
                          tone={
                            ev.event_type.includes("REJECT") || ev.event_type.includes("FAIL")
                              ? "amber"
                              : "sage"
                          }
                        />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      </section>
    </div>
  );
}
