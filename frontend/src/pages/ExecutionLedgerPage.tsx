import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import {
  Card,
  EmptyState,
  ErrorBanner,
  LoadingState,
  StatusBadge,
  toneForStatus,
} from "../components/ui/Primitives";
import { useSimulationContext } from "../context/SimulationContext";
import { formatCurrencyPrecise, formatNumber, formatShortId, formatTimestamp } from "../utils/format";

export function ExecutionLedgerPage() {
  const { activeSimulationId } = useSimulationContext();
  const [orderStatus, setOrderStatus] = useState("");

  const ordersQ = useQuery({
    queryKey: ["exec-orders", activeSimulationId, orderStatus],
    queryFn: () =>
      api.listOrders({
        simulation_id: activeSimulationId ?? undefined,
        status: orderStatus || undefined,
        limit: 150,
      }),
  });
  const txsQ = useQuery({
    queryKey: ["exec-txs", activeSimulationId],
    queryFn: () =>
      api.listTransactions({
        simulation_id: activeSimulationId ?? undefined,
        limit: 150,
      }),
  });

  if (ordersQ.isLoading || txsQ.isLoading) return <LoadingState label="Loading execution ledger..." />;
  if (ordersQ.error) return <ErrorBanner message={(ordersQ.error as Error).message} />;
  if (txsQ.error) return <ErrorBanner message={(txsQ.error as Error).message} />;

  const orders = ordersQ.data ?? [];
  const txs = txsQ.data ?? [];

  return (
    <div className="space-y-6">
      <div>
        <h1 className="font-headline text-2xl font-bold text-espresso tracking-tight">
          Atomic Execution &amp; Settlement Ledger
        </h1>
        <p className="text-xs text-espresso-mid mt-0.5">
          Every order and settled transaction is idempotency-keyed and bound to Stage 2 pre-execution authorization.
        </p>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <Card
          title="Simulation Orders"
          subtitle={`${orders.length} order record(s) displayed`}
          right={
            <select
              value={orderStatus}
              onChange={(e) => setOrderStatus(e.target.value)}
              className="rounded border border-espresso-border bg-canvas px-2.5 py-1 text-xs font-mono"
            >
              <option value="">All Order States</option>
              <option value="EXECUTED">EXECUTED</option>
              <option value="REJECTED">REJECTED</option>
            </select>
          }
        >
          {orders.length === 0 ? (
            <EmptyState title="No Orders Recorded" description="Run a simulation to generate orders." />
          ) : (
            <div className="overflow-x-auto max-h-[540px]">
              <table className="w-full text-left border-collapse text-xs font-mono tabular-nums">
                <thead className="sticky top-0 bg-panel">
                  <tr className="border-b border-espresso/20 text-[11px] font-headline text-espresso uppercase">
                    <th className="py-2 pr-3">Ticker</th>
                    <th className="py-2 pr-3">Side</th>
                    <th className="py-2 pr-3 text-right">Qty</th>
                    <th className="py-2 pr-3">Proposal</th>
                    <th className="py-2 text-right">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-espresso-soft">
                  {orders.map((o) => (
                    <tr key={o.id} className="hover:bg-canvas">
                      <td className="py-2 pr-3 font-semibold text-espresso">
                        {o.symbol}
                        <div className="text-[10px] text-espresso-muted">
                          {formatTimestamp(o.created_at)}
                        </div>
                      </td>
                      <td className="py-2 pr-3">
                        <StatusBadge label={o.side} tone={o.side === "BUY" ? "sage" : "espresso"} />
                      </td>
                      <td className="py-2 pr-3 text-right">{formatNumber(o.quantity, 4)}</td>
                      <td className="py-2 pr-3">
                        <Link
                          to={`/decisions/${o.proposal_id}`}
                          className="text-sage-deep hover:underline"
                        >
                          {formatShortId(o.proposal_id)}
                        </Link>
                      </td>
                      <td className="py-2 text-right">
                        <StatusBadge label={o.status} tone={toneForStatus(o.status)} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>

        <Card
          title="Settled Ledger Transactions"
          subtitle={`${txs.length} cash-reconciled settlement record(s)`}
        >
          {txs.length === 0 ? (
            <EmptyState
              title="No Settled Transactions"
              description="Executed orders generate immutable settlement entries here."
            />
          ) : (
            <div className="overflow-x-auto max-h-[540px]">
              <table className="w-full text-left border-collapse text-xs font-mono tabular-nums">
                <thead className="sticky top-0 bg-panel">
                  <tr className="border-b border-espresso/20 text-[11px] font-headline text-espresso uppercase">
                    <th className="py-2 pr-3">Date</th>
                    <th className="py-2 pr-3">Ticker</th>
                    <th className="py-2 pr-3">Side</th>
                    <th className="py-2 pr-3 text-right">Price</th>
                    <th className="py-2 pr-3 text-right">Fees</th>
                    <th className="py-2 text-right">Net Cash</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-espresso-soft">
                  {txs.map((t) => (
                    <tr key={t.id} className="hover:bg-canvas">
                      <td className="py-2 pr-3 text-espresso-mid">{t.simulation_date}</td>
                      <td className="py-2 pr-3 font-semibold text-espresso">{t.symbol}</td>
                      <td className="py-2 pr-3">
                        <StatusBadge label={t.side} tone={t.side === "BUY" ? "sage" : "espresso"} />
                      </td>
                      <td className="py-2 pr-3 text-right">
                        {formatCurrencyPrecise(t.execution_price)}
                      </td>
                      <td className="py-2 pr-3 text-right text-espresso-mid">
                        {formatCurrencyPrecise(t.fees)}
                      </td>
                      <td className="py-2 text-right font-semibold">
                        {formatCurrencyPrecise(t.net_cash_change)}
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
