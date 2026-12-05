import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Bot, GitBranch, X } from "lucide-react";
import { Link, useParams } from "react-router-dom";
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
import { formatShortId, formatTimestamp } from "../utils/format";

export function AgentsPage() {
  const { agentId } = useParams<{ agentId?: string }>();
  const { activeSimulationId } = useSimulationContext();
  const [statusFilter, setStatusFilter] = useState("");
  const [selectedExecId, setSelectedExecId] = useState<string | null>(null);

  const agentsQ = useQuery({
    queryKey: ["agents-list"],
    queryFn: api.listAgents,
  });
  const execsQ = useQuery({
    queryKey: ["agent-executions", activeSimulationId, statusFilter],
    queryFn: () =>
      api.listAgentExecutions({
        simulation_id: activeSimulationId ?? undefined,
        status: statusFilter || undefined,
        limit: 120,
      }),
  });
  const execDetailQ = useQuery({
    queryKey: ["agent-exec-detail", selectedExecId],
    queryFn: () => api.getAgentExecution(selectedExecId!),
    enabled: Boolean(selectedExecId),
  });

  if (agentsQ.isLoading) return <LoadingState label="Loading multi-agent telemetry..." />;
  if (agentsQ.error) return <ErrorBanner message={(agentsQ.error as Error).message} />;

  const agents = agentsQ.data ?? [];
  const executions = execsQ.data ?? [];
  const filteredExecs = agentId
    ? executions.filter((e) => e.agent_id === agentId || e.agent_code === agentId)
    : executions;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-headline text-2xl font-bold text-espresso tracking-tight">
            Multi-Agent DAG Operations &amp; Telemetry
          </h1>
          <p className="text-xs text-espresso-mid mt-0.5">
            Bounded execution provenance across all 10 specialist agents with acyclic dependency tracking.
          </p>
        </div>
        {agentId && (
          <Link
            to="/agents"
            className="px-3 py-1.5 rounded border border-espresso text-espresso text-xs font-headline font-semibold hover:bg-espresso-soft"
          >
            Show All Agents
          </Link>
        )}
      </div>

      {/* 10 Specialist Agent Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3">
        {agents.map((a) => (
          <Link
            key={a.id}
            to={`/agents/${a.agent_code}`}
            className={`bg-panel border rounded-lg p-3.5 flex flex-col justify-between transition-colors hover:border-sage ${
              agentId === a.agent_code || agentId === a.id
                ? "border-sage bg-sage-soft/30"
                : "border-espresso/15"
            }`}
          >
            <div className="flex items-start justify-between gap-2">
              <div>
                <div className="font-headline text-xs font-bold text-espresso flex items-center gap-1.5">
                  <Bot className="w-3.5 h-3.5 text-sage-deep shrink-0" />
                  {a.name}
                </div>
                <div className="font-mono text-[10px] text-espresso-muted mt-0.5">
                  {a.agent_code}
                </div>
              </div>
              <StatusBadge label={a.agent_type} tone="espresso" />
            </div>
            <p className="text-[11px] text-espresso-mid mt-2 line-clamp-2">{a.responsibility}</p>
            <div className="mt-3 pt-2 border-t border-espresso-soft flex items-center justify-between font-mono text-[11px] tabular-nums">
              <span className="text-sage-deep">OK: {a.stats.success}</span>
              <span className={a.stats.failed > 0 ? "text-amberwarn-deep" : "text-espresso-mid"}>
                FAIL: {a.stats.failed}
              </span>
              <span className="text-espresso-mid">{a.stats.avg_ms}ms</span>
            </div>
          </Link>
        ))}
      </div>

      {/* Executions Table + Payload Drawer */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        <Card
          className={selectedExecId ? "lg:col-span-7" : "lg:col-span-12"}
          title="Agent Task Executions"
          subtitle="Click any row to inspect structured I/O contracts and DAG dependencies"
          right={
            <select
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
              className="rounded border border-espresso-border bg-canvas px-2.5 py-1 text-xs font-mono"
            >
              <option value="">All Statuses</option>
              <option value="SUCCESS">SUCCESS</option>
              <option value="FAILED">FAILED</option>
              <option value="TIMEOUT">TIMEOUT</option>
            </select>
          }
        >
          {execsQ.isLoading ? (
            <LoadingState />
          ) : execsQ.error ? (
            <ErrorBanner message={(execsQ.error as Error).message} />
          ) : filteredExecs.length === 0 ? (
            <EmptyState
              title="No Agent Executions Logged"
              description="Run a simulation to inspect multi-agent DAG task telemetry."
            />
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left border-collapse text-xs font-mono tabular-nums">
                <thead>
                  <tr className="border-b border-espresso/20 text-[11px] font-headline text-espresso uppercase">
                    <th className="py-2 pr-3">Timestamp</th>
                    <th className="py-2 pr-3">Agent</th>
                    <th className="py-2 pr-3">Task</th>
                    <th className="py-2 pr-3 text-right">Latency</th>
                    <th className="py-2 text-right">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-espresso-soft">
                  {filteredExecs.map((ex) => (
                    <tr
                      key={ex.id}
                      onClick={() => setSelectedExecId(ex.id)}
                      className={`cursor-pointer hover:bg-canvas ${
                        selectedExecId === ex.id ? "bg-sage-soft/40" : ""
                      }`}
                    >
                      <td className="py-2 pr-3 text-espresso-mid whitespace-nowrap">
                        {formatTimestamp(ex.started_at)}
                      </td>
                      <td className="py-2 pr-3 font-semibold text-espresso">{ex.agent_code}</td>
                      <td className="py-2 pr-3">{ex.task_type}</td>
                      <td className="py-2 pr-3 text-right">
                        {ex.execution_time_ms !== null ? `${ex.execution_time_ms}ms` : "--"}
                      </td>
                      <td className="py-2 text-right">
                        <StatusBadge label={ex.status} tone={toneForStatus(ex.status)} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>

        {selectedExecId && (
          <Card
            className="lg:col-span-5"
            title="Execution Provenance"
            right={
              <button
                type="button"
                onClick={() => setSelectedExecId(null)}
                className="p-1 rounded hover:bg-espresso-soft text-espresso-mid"
              >
                <X className="w-4 h-4" />
              </button>
            }
          >
            {execDetailQ.isLoading ? (
              <LoadingState />
            ) : execDetailQ.error ? (
              <ErrorBanner message={(execDetailQ.error as Error).message} />
            ) : execDetailQ.data ? (
              <div className="space-y-3 text-xs font-mono">
                <div className="flex items-center justify-between">
                  <span className="font-bold text-espresso">{execDetailQ.data.agent_code}</span>
                  <StatusBadge
                    label={execDetailQ.data.status}
                    tone={toneForStatus(execDetailQ.data.status)}
                  />
                </div>
                <div className="text-[11px] text-espresso-mid flex items-center gap-1.5">
                  <GitBranch className="w-3.5 h-3.5" />
                  <span>
                    Upstream Dependencies ({(execDetailQ.data.depends_on ?? []).length}):{" "}
                    {(execDetailQ.data.depends_on ?? []).map(formatShortId).join(", ") || "ROOT"}
                  </span>
                </div>
                <div>
                  <div className="text-[11px] font-headline font-semibold text-espresso mb-1">
                    Input Contract
                  </div>
                  <pre className="p-2.5 rounded bg-canvas border border-espresso-border overflow-x-auto text-[11px]">
                    {JSON.stringify(execDetailQ.data.input_data, null, 2)}
                  </pre>
                </div>
                {execDetailQ.data.output_data && (
                  <div>
                    <div className="text-[11px] font-headline font-semibold text-espresso mb-1">
                      Validated Output Contract
                    </div>
                    <pre className="p-2.5 rounded bg-canvas border border-espresso-border overflow-x-auto text-[11px]">
                      {JSON.stringify(execDetailQ.data.output_data, null, 2)}
                    </pre>
                  </div>
                )}
                {execDetailQ.data.error_details && (
                  <div>
                    <div className="text-[11px] font-headline font-semibold text-amberwarn-deep mb-1">
                      Error / Timeout Context
                    </div>
                    <pre className="p-2.5 rounded bg-amberwarn-soft border border-amberwarn-border overflow-x-auto text-[11px] text-amberwarn-deep">
                      {JSON.stringify(execDetailQ.data.error_details, null, 2)}
                    </pre>
                  </div>
                )}
              </div>
            ) : null}
          </Card>
        )}
      </div>
    </div>
  );
}
