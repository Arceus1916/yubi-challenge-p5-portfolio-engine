import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ArrowRight, Search } from "lucide-react";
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
import { formatCurrency, formatPercent } from "../utils/format";

export function ClientsPage() {
  const [search, setSearch] = useState("");
  const [riskFilter, setRiskFilter] = useState("");
  const [objFilter, setObjFilter] = useState("");

  const clientsQ = useQuery({
    queryKey: ["clients", search, riskFilter, objFilter],
    queryFn: () =>
      api.listClients({
        search: search.trim() || undefined,
        risk_tolerance: riskFilter || undefined,
        investment_objective: objFilter || undefined,
        limit: 100,
      }),
  });

  const items = clientsQ.data?.items ?? [];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-headline text-2xl font-bold text-espresso tracking-tight">
            Institutional Client Mandates
          </h1>
          <p className="text-xs text-espresso-mid mt-0.5">
            Inspect isolated profiles, active immutable policies, holdings, and performance across all clients.
          </p>
        </div>
        <div className="font-mono text-xs text-espresso-mid tabular-nums">
          Showing {items.length} of {clientsQ.data?.total ?? 0} clients
        </div>
      </div>

      <Card>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-3 mb-5">
          <div className="relative">
            <Search className="w-4 h-4 text-espresso-mid absolute left-3 top-2.5" />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search client code or name..."
              className="w-full pl-9 pr-3 py-2 text-xs bg-canvas border border-espresso-border rounded focus:outline-none focus:border-sage"
            />
          </div>
          <select
            value={riskFilter}
            onChange={(e) => setRiskFilter(e.target.value)}
            className="px-3 py-2 text-xs bg-canvas border border-espresso-border rounded focus:outline-none focus:border-sage"
          >
            <option value="">All Risk Tolerances</option>
            <option value="CONSERVATIVE">CONSERVATIVE</option>
            <option value="MODERATE">MODERATE</option>
            <option value="AGGRESSIVE">AGGRESSIVE</option>
          </select>
          <select
            value={objFilter}
            onChange={(e) => setObjFilter(e.target.value)}
            className="px-3 py-2 text-xs bg-canvas border border-espresso-border rounded focus:outline-none focus:border-sage"
          >
            <option value="">All Objectives</option>
            <option value="PRESERVATION">PRESERVATION</option>
            <option value="INCOME">INCOME</option>
            <option value="BALANCED">BALANCED</option>
            <option value="GROWTH">GROWTH</option>
            <option value="AGGRESSIVE_GROWTH">AGGRESSIVE_GROWTH</option>
          </select>
        </div>

        {clientsQ.isLoading ? (
          <LoadingState label="Loading 50 institutional client accounts..." />
        ) : clientsQ.error ? (
          <ErrorBanner message={(clientsQ.error as Error).message} />
        ) : items.length === 0 ? (
          <EmptyState
            title="No Matching Clients Found"
            description="Adjust search filters or ensure database seeding has initialized client records."
          />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="border-b border-espresso/20 text-[11px] font-headline font-semibold text-espresso uppercase tracking-wider">
                  <th className="py-2.5 pr-4">Client Code</th>
                  <th className="py-2.5 pr-4">Mandate Name</th>
                  <th className="py-2.5 pr-4">Risk Tolerance</th>
                  <th className="py-2.5 pr-4">Objective</th>
                  <th className="py-2.5 pr-4 text-right">Liquidity Floor</th>
                  <th className="py-2.5 pr-4 text-right">Initial Capital</th>
                  <th className="py-2.5 pr-4 text-center">Policy Ver</th>
                  <th className="py-2.5 pr-4">Status</th>
                  <th className="py-2.5 text-right">Inspect</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-espresso-soft text-xs">
                {items.map((c) => (
                  <tr key={c.id} className="hover:bg-canvas transition-colors">
                    <td className="py-2.5 pr-4 font-mono font-semibold text-espresso">
                      {c.client_code}
                    </td>
                    <td className="py-2.5 pr-4 text-espresso-dark font-medium">
                      {c.display_name}
                    </td>
                    <td className="py-2.5 pr-4">
                      <StatusBadge
                        label={c.profile?.risk_tolerance ?? "--"}
                        tone={
                          c.profile?.risk_tolerance === "CONSERVATIVE"
                            ? "sage"
                            : c.profile?.risk_tolerance === "AGGRESSIVE"
                              ? "amber"
                              : "espresso"
                        }
                      />
                    </td>
                    <td className="py-2.5 pr-4 font-mono text-espresso-mid">
                      {c.profile?.investment_objective ?? "--"}
                    </td>
                    <td className="py-2.5 pr-4 font-mono text-right tabular-nums">
                      {formatPercent(c.profile?.liquidity_requirement ?? null, 1)}
                    </td>
                    <td className="py-2.5 pr-4 font-mono text-right tabular-nums text-espresso-dark font-medium">
                      {formatCurrency(c.primary_account?.initial_capital)}
                    </td>
                    <td className="py-2.5 pr-4 text-center font-mono">
                      <StatusBadge label={`v${c.active_policy_version ?? 1}`} tone="sage" />
                    </td>
                    <td className="py-2.5 pr-4">
                      <StatusBadge label={c.status} tone={toneForStatus(c.status)} />
                    </td>
                    <td className="py-2.5 text-right">
                      <Link
                        to={`/clients/${c.id}/portfolio`}
                        className="inline-flex items-center gap-1 text-sage-deep hover:underline font-semibold"
                      >
                        Open
                        <ArrowRight className="w-3.5 h-3.5" />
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
  );
}
