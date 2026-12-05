import { useQuery } from "@tanstack/react-query";
import { BarChart3, Download, FileSpreadsheet, ShieldCheck, TrendingUp } from "lucide-react";
import {
  Bar,
  BarChart,
  CartesianGrid,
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
import { formatPercent, formatShortId } from "../utils/format";

export function AnalyticsPage() {
  const { activeSimulationId, activeSimulation } = useSimulationContext();

  const analyticsQ = useQuery({
    queryKey: ["simulation-analytics", activeSimulationId],
    queryFn: () => api.getSimulationAnalytics(activeSimulationId!),
    enabled: Boolean(activeSimulationId),
  });

  if (!activeSimulationId) {
    return (
      <EmptyState
        title="No Simulation Selected"
        description="Select a completed simulation from the top context bar to inspect quantitative analytics."
      />
    );
  }
  if (analyticsQ.isLoading) return <LoadingState label="Computing portfolio analytics..." />;
  if (analyticsQ.error) return <ErrorBanner message={(analyticsQ.error as Error).message} />;

  const data = analyticsQ.data;
  if (!data || !data.aggregate_metrics) {
    return (
      <EmptyState
        title="Analytics Pending Simulation Completion"
        description={`Current simulation "${activeSimulation?.name ?? ""}" has status ${data?.status ?? "UNKNOWN"}. Run all cycles to generate full risk/return attribution.`}
      />
    );
  }

  const m = data.aggregate_metrics;
  const distData = data.client_metrics.map((cm, idx) => ({
    label: `A${String(idx + 1).padStart(2, "0")}`,
    returnPct: Number(((cm.total_return ?? 0) * 100).toFixed(2)),
    drawdownPct: Number(((cm.maximum_drawdown ?? 0) * 100).toFixed(2)),
  }));

  return (
    <div className="space-y-6">
      <div>
        <h1 className="font-headline text-2xl font-bold text-espresso tracking-tight">
          Portfolio Analytics &amp; Risk Attribution
        </h1>
        <p className="text-xs text-espresso-mid mt-0.5">
          Capital-weighted portfolio returns, tail risk (95% VaR / Expected Shortfall), and per-client dispersion.
        </p>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <KpiCard
          label="Annualized Return"
          value={formatPercent(m.annualized_return, 2, true)}
          sublabel={`Total: ${formatPercent(m.total_return, 2, true)}`}
          icon={<TrendingUp className="w-4 h-4 text-sage-deep" />}
          tone={m.annualized_return !== null && m.annualized_return >= 0 ? "sage" : "amber"}
        />
        <KpiCard
          label="Annualized Volatility"
          value={formatPercent(m.volatility, 2)}
          sublabel={`Sharpe: ${m.sharpe_ratio !== null ? m.sharpe_ratio.toFixed(2) : "--"}`}
          icon={<BarChart3 className="w-4 h-4" />}
          tone="espresso"
        />
        <KpiCard
          label="Maximum Drawdown"
          value={formatPercent(m.maximum_drawdown, 2)}
          sublabel={`95% VaR: ${formatPercent(m.value_at_risk, 2)}`}
          icon={<ShieldCheck className="w-4 h-4 text-amberwarn" />}
          tone="amber"
        />
        <KpiCard
          label="Benchmark Return"
          value={formatPercent(m.benchmark_return, 2, true)}
          sublabel="SPY Reference"
          icon={<TrendingUp className="w-4 h-4" />}
          tone="espresso"
        />
      </div>

      <Card
        title="Client Return vs Max Drawdown Dispersion (%)"
        subtitle="Individual mandate return & drawdown computed strictly under each client's risk constraints"
      >
        <div className="h-72">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={distData}>
              <CartesianGrid stroke="#DFD7CF" strokeDasharray="3 3" />
              <XAxis dataKey="label" tick={{ fontSize: 10, fill: "#7A6353" }} />
              <YAxis tickFormatter={(v) => `${v}%`} tick={{ fontSize: 11, fill: "#7A6353" }} />
              <Tooltip />
              <Bar dataKey="returnPct" name="Total Return %" fill="#87A96B" radius={[3, 3, 0, 0]} />
              <Bar dataKey="drawdownPct" name="Max Drawdown %" fill="#5A3E2B" radius={[3, 3, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </Card>

      <Card title="Agent Effectiveness Breakdown">
        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse text-xs font-mono tabular-nums">
            <thead>
              <tr className="border-b border-espresso/20 text-[11px] font-headline text-espresso uppercase">
                <th className="py-2 pr-4">Agent Code</th>
                <th className="py-2 pr-4 text-right">Total Calls</th>
                <th className="py-2 pr-4 text-right">Succeeded</th>
                <th className="py-2 pr-4 text-right">Failed</th>
                <th className="py-2 text-right">Avg Latency (ms)</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-espresso-soft">
              {data.agent_effectiveness.map((ag) => (
                <tr key={ag.agent_code} className="hover:bg-canvas">
                  <td className="py-2 pr-4 font-semibold text-espresso">{ag.agent_code}</td>
                  <td className="py-2 pr-4 text-right">{ag.total}</td>
                  <td className="py-2 pr-4 text-right text-sage-deep">{ag.success}</td>
                  <td className="py-2 pr-4 text-right text-amberwarn-deep">{ag.failed}</td>
                  <td className="py-2 text-right">{ag.avg_ms.toFixed(2)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
    </div>
  );
}

export function ReportsPage() {
  const { activeSimulationId, activeSimulation } = useSimulationContext();

  const reportQ = useQuery({
    queryKey: ["simulation-report", activeSimulationId],
    queryFn: () => api.getSimulationReport(activeSimulationId!),
    enabled: Boolean(activeSimulationId),
  });

  if (!activeSimulationId) {
    return (
      <EmptyState
        title="No Simulation Selected"
        description="Select a simulation to preview and export evaluation reports."
      />
    );
  }
  if (reportQ.isLoading) return <LoadingState label="Compiling institutional audit report..." />;
  if (reportQ.error) return <ErrorBanner message={(reportQ.error as Error).message} />;

  const rep = reportQ.data ?? {};
  const meta = (rep.simulation as Record<string, unknown>) ?? {};
  const dsProv = (rep.dataset_provenance as Record<string, unknown>) ?? {};

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-headline text-2xl font-bold text-espresso tracking-tight">
            Evaluation Reports &amp; Audit Export
          </h1>
          <p className="text-xs text-espresso-mid mt-0.5">
            Download verifiable CSV, PDF, and JSON evaluation packages tied to dataset SHA checksums.
          </p>
        </div>

        <div className="flex items-center gap-2">
          {(["csv", "pdf", "json"] as const).map((fmt) => (
            <a
              key={fmt}
              href={api.exportReportUrl(activeSimulationId, fmt)}
              target="_blank"
              rel="noreferrer"
              className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded text-xs font-headline font-semibold transition-colors ${
                fmt === "pdf"
                  ? "bg-sage text-panel hover:bg-sage-deep"
                  : "border border-espresso text-espresso hover:bg-espresso-soft"
              }`}
            >
              <Download className="w-3.5 h-3.5" />
              Export {fmt.toUpperCase()}
            </a>
          ))}
        </div>
      </div>

      <Card
        title={activeSimulation?.name ?? "Simulation Report"}
        subtitle={`Dataset: ${String(dsProv.source ?? "--")} | Checksum: ${formatShortId(String(dsProv.file_checksum ?? ""))}`}
        right={<StatusBadge label={String(meta.status ?? "READY")} tone="sage" />}
      >
        <div className="flex items-center gap-2 text-xs text-espresso-mid mb-3 font-mono">
          <FileSpreadsheet className="w-4 h-4 text-sage-deep" />
          <span>Full Structured Report Payload (Live API Output)</span>
        </div>
        <pre className="p-4 rounded bg-canvas border border-espresso-border overflow-x-auto max-h-[540px] text-[11px] font-mono tabular-nums">
          {JSON.stringify(rep, null, 2)}
        </pre>
      </Card>
    </div>
  );
}
