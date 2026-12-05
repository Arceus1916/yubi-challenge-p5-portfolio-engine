import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, ShieldAlert, ShieldCheck } from "lucide-react";
import { Link, useParams } from "react-router-dom";
import { api } from "../api/client";
import {
  Card,
  ComplianceVerifiedBanner,
  EmptyState,
  ErrorBanner,
  LoadingState,
  StatusBadge,
  toneForStatus,
} from "../components/ui/Primitives";
import { useSimulationContext } from "../context/SimulationContext";
import {
  formatCurrencyPrecise,
  formatNumber,
  formatShortId,
  formatTimestamp,
} from "../utils/format";

export function ComplianceDecisionsPage() {
  const { activeSimulationId } = useSimulationContext();
  const [decisionFilter, setDecisionFilter] = useState<string>("");
  const [proposalFilter, setProposalFilter] = useState<string>("");

  const compSummaryQ = useQuery({
    queryKey: ["comp-summary", activeSimulationId],
    queryFn: () => api.getComplianceSummary(activeSimulationId ?? undefined),
  });
  const analyticsQ = useQuery({
    queryKey: ["comp-analytics", activeSimulationId],
    queryFn: () => api.getSimulationAnalytics(activeSimulationId!),
    enabled: Boolean(activeSimulationId),
  });
  const checksQ = useQuery({
    queryKey: ["comp-checks", activeSimulationId, decisionFilter],
    queryFn: () =>
      api.listComplianceChecks({
        simulation_id: activeSimulationId ?? undefined,
        decision: decisionFilter || undefined,
        limit: 100,
      }),
  });
  const decisionsQ = useQuery({
    queryKey: ["decisions-list", activeSimulationId, proposalFilter],
    queryFn: () =>
      api.listDecisions({
        simulation_id: activeSimulationId ?? undefined,
        status: proposalFilter || undefined,
        limit: 100,
      }),
  });

  const summary = compSummaryQ.data;
  const executedCount = analyticsQ.data?.compliance_summary.executed_orders ?? 0;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="font-headline text-2xl font-bold text-espresso tracking-tight">
          Compliance Boundary &amp; Decision Provenance
        </h1>
        <p className="text-xs text-espresso-mid mt-0.5">
          Deterministic Stage 1 (Proposal) &amp; Stage 2 (Pre-Execution) checks enforcing zero unsuitable trades.
        </p>
      </div>

      {compSummaryQ.error && <ErrorBanner message={(compSummaryQ.error as Error).message} />}

      <ComplianceVerifiedBanner
        confirmedBreaches={summary?.confirmed_breaches ?? 0}
        executedOrders={executedCount}
        preventedRejections={summary?.prevented_rejections ?? 0}
      />

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        {/* Compliance Checks & Prevented Rejections */}
        <Card
          className="lg:col-span-6"
          title="Compliance Validation Checks"
          subtitle={`${summary?.approved_checks ?? 0} approved | ${summary?.prevented_rejections ?? 0} blocked pre-trade`}
          right={
            <select
              value={decisionFilter}
              onChange={(e) => setDecisionFilter(e.target.value)}
              className="rounded border border-espresso-border bg-canvas px-2.5 py-1 text-xs font-mono"
            >
              <option value="">All Decisions</option>
              <option value="APPROVED">APPROVED</option>
              <option value="REJECTED">PREVENTED (REJECTED)</option>
            </select>
          }
        >
          {checksQ.isLoading ? (
            <LoadingState />
          ) : checksQ.error ? (
            <ErrorBanner message={(checksQ.error as Error).message} />
          ) : (checksQ.data ?? []).length === 0 ? (
            <EmptyState
              title="No Compliance Checks Found"
              description="Run a simulation to inspect Stage 1 and Stage 2 compliance evaluations."
            />
          ) : (
            <div className="space-y-2.5 max-h-[520px] overflow-y-auto pr-1">
              {checksQ.data!.map((c) => (
                <div
                  key={c.id}
                  className="p-3 rounded border border-espresso-border bg-canvas text-xs font-mono space-y-1.5"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-semibold text-espresso flex items-center gap-1.5">
                      {c.decision === "APPROVED" ? (
                        <ShieldCheck className="w-3.5 h-3.5 text-sage-deep" />
                      ) : (
                        <ShieldAlert className="w-3.5 h-3.5 text-amberwarn-deep" />
                      )}
                      {c.validation_stage} (v{c.account_version})
                    </span>
                    <StatusBadge label={c.decision} tone={toneForStatus(c.decision)} />
                  </div>
                  <div className="flex items-center justify-between text-[11px] text-espresso-mid">
                    <Link
                      to={`/decisions/${c.proposal_id}`}
                      className="text-sage-deep hover:underline"
                    >
                      Proposal {formatShortId(c.proposal_id)}
                    </Link>
                    <span>{c.rules_evaluated} rules evaluated</span>
                  </div>
                  {c.violations.length > 0 && (
                    <div className="mt-1 p-2 rounded bg-amberwarn-soft border border-amberwarn-border text-[11px] text-amberwarn-deep space-y-0.5">
                      {c.violations.map((v, idx) => (
                        <div key={idx}>
                          <span className="font-bold">{v.rule_id}:</span> {v.reason}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </Card>

        {/* Trade Proposals Audit Table */}
        <Card
          className="lg:col-span-6"
          title="Strategy Proposals & Lifecycle"
          subtitle="Trace any proposal through Risk, Compliance, Order, and Settlement"
          right={
            <select
              value={proposalFilter}
              onChange={(e) => setProposalFilter(e.target.value)}
              className="rounded border border-espresso-border bg-canvas px-2.5 py-1 text-xs font-mono"
            >
              <option value="">All Proposals</option>
              <option value="EXECUTED">EXECUTED</option>
              <option value="COMPLIANCE_REJECTED">COMPLIANCE_REJECTED</option>
              <option value="RISK_REJECTED">RISK_REJECTED</option>
              <option value="GENERATED">GENERATED (HOLD)</option>
            </select>
          }
        >
          {decisionsQ.isLoading ? (
            <LoadingState />
          ) : decisionsQ.error ? (
            <ErrorBanner message={(decisionsQ.error as Error).message} />
          ) : (decisionsQ.data ?? []).length === 0 ? (
            <EmptyState
              title="No Proposals Recorded"
              description="Proposals appear here once cycles execute."
            />
          ) : (
            <div className="overflow-x-auto max-h-[520px]">
              <table className="w-full text-left border-collapse text-xs font-mono tabular-nums">
                <thead className="sticky top-0 bg-panel">
                  <tr className="border-b border-espresso/20 text-[11px] font-headline text-espresso uppercase">
                    <th className="py-2 pr-3">Proposal</th>
                    <th className="py-2 pr-3">Type</th>
                    <th className="py-2 pr-3">Status</th>
                    <th className="py-2 text-right">Chain</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-espresso-soft">
                  {decisionsQ.data!.map((d) => (
                    <tr key={d.id} className="hover:bg-canvas">
                      <td className="py-2 pr-3">
                        <div className="font-semibold text-espresso">{formatShortId(d.id)}</div>
                        <div className="text-[10px] text-espresso-mid">
                          {formatTimestamp(d.created_at)}
                        </div>
                      </td>
                      <td className="py-2 pr-3">{d.proposal_type}</td>
                      <td className="py-2 pr-3">
                        <StatusBadge label={d.status} tone={toneForStatus(d.status)} />
                      </td>
                      <td className="py-2 text-right">
                        <Link
                          to={`/decisions/${d.id}`}
                          className="text-sage-deep hover:underline font-semibold"
                        >
                          Inspect
                        </Link>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      </div>
    </div>
  );
}

export function DecisionDetailPage() {
  const { proposalId = "" } = useParams<{ proposalId: string }>();

  const detailQ = useQuery({
    queryKey: ["decision-detail", proposalId],
    queryFn: () => api.getDecisionDetail(proposalId),
    enabled: Boolean(proposalId),
  });

  if (detailQ.isLoading) return <LoadingState label="Loading proposal provenance chain..." />;
  if (detailQ.error) return <ErrorBanner message={(detailQ.error as Error).message} />;
  if (!detailQ.data) return <EmptyState title="Not Found" description="Proposal missing." />;

  const { proposal, proposed_trades, risk_assessment, compliance_checks, orders, transactions } =
    detailQ.data;

  return (
    <div className="space-y-6">
      <div>
        <Link
          to="/compliance"
          className="inline-flex items-center gap-1.5 text-xs font-mono text-espresso-mid hover:text-espresso mb-2"
        >
          <ArrowLeft className="w-3.5 h-3.5" />
          Back to Compliance &amp; Decisions
        </Link>
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="font-headline text-xl font-bold text-espresso">
            Decision Provenance: {formatShortId(proposal.id)}
          </h1>
          <StatusBadge label={proposal.proposal_type} tone="espresso" />
          <StatusBadge label={proposal.status} tone={toneForStatus(proposal.status)} />
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <Card title="1. Proposed Trades">
          {proposed_trades.length === 0 ? (
            <EmptyState
              title="No Executable Trades (HOLD)"
              description="HOLD decisions record rationale without submitting executable orders."
            />
          ) : (
            <table className="w-full text-left border-collapse text-xs font-mono tabular-nums">
              <thead>
                <tr className="border-b border-espresso/20 text-[11px] font-headline text-espresso uppercase">
                  <th className="py-2 pr-3">Ticker</th>
                  <th className="py-2 pr-3">Side</th>
                  <th className="py-2 pr-3 text-right">Qty</th>
                  <th className="py-2 pr-3 text-right">Ref Price</th>
                  <th className="py-2 text-right">Est Value</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-espresso-soft">
                {proposed_trades.map((t) => (
                  <tr key={t.id}>
                    <td className="py-2 pr-3 font-semibold text-espresso">{t.symbol}</td>
                    <td className="py-2 pr-3">
                      <StatusBadge label={t.side} tone={t.side === "BUY" ? "sage" : "espresso"} />
                    </td>
                    <td className="py-2 pr-3 text-right">{formatNumber(t.quantity, 4)}</td>
                    <td className="py-2 pr-3 text-right">
                      {formatCurrencyPrecise(t.reference_price)}
                    </td>
                    <td className="py-2 text-right">{formatCurrencyPrecise(t.estimated_value)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>

        <Card title="2. Independent Post-Trade Risk Assessment">
          {risk_assessment ? (
            <div className="grid grid-cols-2 gap-3 text-xs font-mono tabular-nums">
              <div className="p-2.5 rounded bg-canvas border border-espresso-border">
                <div className="text-[11px] text-espresso-mid">Risk Status</div>
                <div className="mt-1">
                  <StatusBadge
                    label={risk_assessment.risk_status}
                    tone={toneForStatus(risk_assessment.risk_status)}
                  />
                </div>
              </div>
              <div className="p-2.5 rounded bg-canvas border border-espresso-border">
                <div className="text-[11px] text-espresso-mid">Volatility</div>
                <div className="font-semibold mt-1">
                  {risk_assessment.portfolio_volatility !== null
                    ? `${(risk_assessment.portfolio_volatility * 100).toFixed(2)}%`
                    : "--"}
                </div>
              </div>
              <div className="p-2.5 rounded bg-canvas border border-espresso-border">
                <div className="text-[11px] text-espresso-mid">95% VaR</div>
                <div className="font-semibold mt-1">
                  {risk_assessment.value_at_risk !== null
                    ? `${(risk_assessment.value_at_risk * 100).toFixed(2)}%`
                    : "--"}
                </div>
              </div>
              <div className="p-2.5 rounded bg-canvas border border-espresso-border">
                <div className="text-[11px] text-espresso-mid">Concentration Score</div>
                <div className="font-semibold mt-1">
                  {risk_assessment.concentration_score?.toFixed(3) ?? "--"}
                </div>
              </div>
            </div>
          ) : (
            <EmptyState title="Not Evaluated" description="HOLD proposal required no risk assessment." />
          )}
        </Card>
      </div>

      <Card title="3. Two-Stage Compliance Audit Trail">
        {compliance_checks.length === 0 ? (
          <EmptyState title="No Compliance Checks" description="Risk failure halted proposal before compliance." />
        ) : (
          <div className="space-y-3 text-xs font-mono">
            {compliance_checks.map((c) => (
              <div key={c.id} className="p-3 rounded border border-espresso-border bg-canvas">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-bold text-espresso">
                    {c.validation_stage} | Account v{c.account_version}
                  </span>
                  <StatusBadge label={c.decision} tone={toneForStatus(c.decision)} />
                </div>
                <div className="text-[11px] text-espresso-mid mt-1">
                  SHA-256 Binding: {c.validation_hash}
                </div>
                {c.violations.length > 0 && (
                  <div className="mt-2 p-2 rounded bg-amberwarn-soft border border-amberwarn-border text-amberwarn-deep">
                    {c.violations.map((v, i) => (
                      <div key={i}>
                        {v.rule_id}: {v.reason}
                      </div>
                    ))}
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </Card>

      <Card title="4. Orders &amp; Settled Ledger Transactions">
        {transactions.length === 0 ? (
          <EmptyState
            title="No Settled Transactions"
            description={`Orders tracked: ${orders.length} (${orders.map((o) => `${o.symbol}:${o.status}`).join(", ") || "none"})`}
          />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse text-xs font-mono tabular-nums">
              <thead>
                <tr className="border-b border-espresso/20 text-[11px] font-headline text-espresso uppercase">
                  <th className="py-2 pr-3">Ticker</th>
                  <th className="py-2 pr-3">Side</th>
                  <th className="py-2 pr-3 text-right">Qty</th>
                  <th className="py-2 pr-3 text-right">Price</th>
                  <th className="py-2 pr-3 text-right">Fees</th>
                  <th className="py-2 text-right">Net Cash Change</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-espresso-soft">
                {transactions.map((tx) => (
                  <tr key={tx.id}>
                    <td className="py-2 pr-3 font-semibold text-espresso">{tx.symbol}</td>
                    <td className="py-2 pr-3">
                      <StatusBadge label={tx.side} tone={tx.side === "BUY" ? "sage" : "espresso"} />
                    </td>
                    <td className="py-2 pr-3 text-right">{formatNumber(tx.quantity, 4)}</td>
                    <td className="py-2 pr-3 text-right">
                      {formatCurrencyPrecise(tx.execution_price)}
                    </td>
                    <td className="py-2 pr-3 text-right">{formatCurrencyPrecise(tx.fees)}</td>
                    <td className="py-2 text-right font-semibold">
                      {formatCurrencyPrecise(tx.net_cash_change)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
}
