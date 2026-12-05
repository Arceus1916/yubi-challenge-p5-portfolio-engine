import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowRight,
  GitCompare,
  Pause,
  Play,
  Plus,
  RotateCcw,
  Square,
} from "lucide-react";
import { Link, useNavigate, useParams } from "react-router-dom";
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
import { formatPercent, formatShortId, formatTimestamp } from "../utils/format";

export function SimulationsListPage() {
  const { simulations, activeSimulationId, setActiveSimulationId, isLoading } =
    useSimulationContext();

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-headline text-2xl font-bold text-espresso tracking-tight">
            Simulation Runs &amp; Checkpoints
          </h1>
          <p className="text-xs text-espresso-mid mt-0.5">
            Isolated 24-month evaluation environments with reproducible seeds and policy snapshots.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Link
            to="/simulations/compare"
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded border border-espresso text-espresso font-headline text-xs font-semibold hover:bg-espresso-soft"
          >
            <GitCompare className="w-3.5 h-3.5" />
            Compare Runs
          </Link>
          <Link
            to="/simulations/create"
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded bg-sage text-panel font-headline text-xs font-semibold hover:bg-sage-deep"
          >
            <Plus className="w-3.5 h-3.5" />
            New Simulation
          </Link>
        </div>
      </div>

      <Card>
        {isLoading ? (
          <LoadingState />
        ) : simulations.length === 0 ? (
          <EmptyState
            title="No Simulation Runs Created"
            description="Launch a new isolated 24-month simulation against a validated market dataset."
            action={
              <Link
                to="/simulations/create"
                className="px-4 py-2 rounded bg-sage text-panel text-xs font-semibold hover:bg-sage-deep"
              >
                Configure Simulation
              </Link>
            }
          />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse text-xs">
              <thead>
                <tr className="border-b border-espresso/20 text-[11px] font-headline font-semibold text-espresso uppercase">
                  <th className="py-2.5 pr-4">Simulation Name</th>
                  <th className="py-2.5 pr-4">Horizon</th>
                  <th className="py-2.5 pr-4">Freq</th>
                  <th className="py-2.5 pr-4 text-right">Accounts</th>
                  <th className="py-2.5 pr-4 text-right">Cycles</th>
                  <th className="py-2.5 pr-4 text-right">Seed</th>
                  <th className="py-2.5 pr-4">Status</th>
                  <th className="py-2.5 text-right">Console</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-espresso-soft font-mono tabular-nums">
                {simulations.map((s) => (
                  <tr
                    key={s.id}
                    className={`hover:bg-canvas ${
                      s.id === activeSimulationId ? "bg-sage-soft/30" : ""
                    }`}
                  >
                    <td className="py-2.5 pr-4 font-sans font-semibold text-espresso">
                      <button
                        type="button"
                        onClick={() => setActiveSimulationId(s.id)}
                        className="hover:underline text-left"
                      >
                        {s.name}
                      </button>
                    </td>
                    <td className="py-2.5 pr-4 text-espresso-mid">
                      {s.start_date} to {s.end_date}
                    </td>
                    <td className="py-2.5 pr-4">{s.evaluation_frequency}</td>
                    <td className="py-2.5 pr-4 text-right">{s.account_count}</td>
                    <td className="py-2.5 pr-4 text-right">{s.total_cycles}</td>
                    <td className="py-2.5 pr-4 text-right">{s.random_seed ?? "--"}</td>
                    <td className="py-2.5 pr-4">
                      <StatusBadge label={s.status} tone={toneForStatus(s.status)} />
                    </td>
                    <td className="py-2.5 text-right font-sans">
                      <Link
                        to={`/simulations/${s.id}`}
                        onClick={() => setActiveSimulationId(s.id)}
                        className="inline-flex items-center gap-1 text-sage-deep hover:underline font-semibold"
                      >
                        Monitor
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

export function SimulationCreatePage() {
  const navigate = useNavigate();
  const qc = useQueryClient();
  const { setActiveSimulationId } = useSimulationContext();

  const datasetsQ = useQuery({
    queryKey: ["market-datasets"],
    queryFn: api.listDatasets,
  });

  const datasets = datasetsQ.data ?? [];
  const [name, setName] = useState("24M Autonomous Rebalance Evaluation");
  const [datasetId, setDatasetId] = useState("");
  const [startDate, setStartDate] = useState("2024-04-01");
  const [endDate, setEndDate] = useState("2026-03-31");
  const [frequency, setFrequency] = useState("MONTHLY");
  const [seed, setSeed] = useState(42);
  const [benchmark, setBenchmark] = useState("SPY");
  const [errMsg, setErrMsg] = useState<string | null>(null);

  const selectedDsId = datasetId || datasets[0]?.id || "";

  const createMut = useMutation({
    mutationFn: () =>
      api.createSimulation({
        name,
        dataset_id: selectedDsId,
        start_date: startDate,
        end_date: endDate,
        evaluation_frequency: frequency,
        base_currency: "USD",
        random_seed: seed,
        benchmark_symbol: benchmark,
      }),
    onSuccess: async (res) => {
      setActiveSimulationId(res.simulation.id);
      await qc.invalidateQueries({ queryKey: ["simulations"] });
      navigate(`/simulations/${res.simulation.id}`);
    },
    onError: (err) => {
      setErrMsg(err instanceof ApiError ? err.message : "Failed to initialize simulation");
    },
  });

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    setErrMsg(null);
    createMut.mutate();
  };

  return (
    <div className="max-w-3xl space-y-6">
      <div>
        <h1 className="font-headline text-2xl font-bold text-espresso tracking-tight">
          Configure Isolated Simulation
        </h1>
        <p className="text-xs text-espresso-mid mt-0.5">
          Snapshots all 50 active client accounts and policies without mutating baseline records (INV-09).
        </p>
      </div>

      <Card title="Simulation Parameters">
        <form onSubmit={handleSubmit} className="space-y-4 text-xs">
          {errMsg && <ErrorBanner message={errMsg} />}
          <label className="block">
            <span className="font-medium text-espresso">Simulation Name</span>
            <input
              required
              value={name}
              onChange={(e) => setName(e.target.value)}
              className="mt-1 w-full rounded border border-espresso-border bg-canvas px-3 py-2 font-mono"
            />
          </label>

          <label className="block">
            <span className="font-medium text-espresso">Validated Market Dataset</span>
            <select
              value={selectedDsId}
              onChange={(e) => setDatasetId(e.target.value)}
              className="mt-1 w-full rounded border border-espresso-border bg-canvas px-3 py-2 font-mono"
            >
              {datasets.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.name} ({d.start_date} to {d.end_date})
                </option>
              ))}
            </select>
          </label>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <label className="block">
              <span className="font-medium text-espresso">Start Date</span>
              <input
                type="date"
                value={startDate}
                onChange={(e) => setStartDate(e.target.value)}
                className="mt-1 w-full rounded border border-espresso-border bg-canvas px-3 py-2 font-mono"
              />
            </label>
            <label className="block">
              <span className="font-medium text-espresso">End Date</span>
              <input
                type="date"
                value={endDate}
                onChange={(e) => setEndDate(e.target.value)}
                className="mt-1 w-full rounded border border-espresso-border bg-canvas px-3 py-2 font-mono"
              />
            </label>
            <label className="block">
              <span className="font-medium text-espresso">Evaluation Frequency</span>
              <select
                value={frequency}
                onChange={(e) => setFrequency(e.target.value)}
                className="mt-1 w-full rounded border border-espresso-border bg-canvas px-3 py-2 font-mono"
              >
                <option value="MONTHLY">MONTHLY (24 Cycles)</option>
                <option value="WEEKLY">WEEKLY</option>
                <option value="DAILY">DAILY</option>
              </select>
            </label>
            <label className="block">
              <span className="font-medium text-espresso">Benchmark Ticker</span>
              <input
                value={benchmark}
                onChange={(e) => setBenchmark(e.target.value.toUpperCase())}
                className="mt-1 w-full rounded border border-espresso-border bg-canvas px-3 py-2 font-mono"
              />
            </label>
            <label className="block">
              <span className="font-medium text-espresso">Deterministic Seed</span>
              <input
                type="number"
                value={seed}
                onChange={(e) => setSeed(Number(e.target.value))}
                className="mt-1 w-full rounded border border-espresso-border bg-canvas px-3 py-2 font-mono tabular-nums"
              />
            </label>
          </div>

          <div className="pt-3 flex items-center justify-end gap-3">
            <Link
              to="/simulations"
              className="px-4 py-2 rounded border border-espresso-border text-espresso hover:bg-espresso-soft"
            >
              Cancel
            </Link>
            <button
              type="submit"
              disabled={createMut.isPending || !selectedDsId}
              className="px-4 py-2 rounded bg-sage text-panel font-headline font-semibold hover:bg-sage-deep disabled:opacity-50"
            >
              {createMut.isPending ? "Initializing Isolated Accounts..." : "Initialize Simulation"}
            </button>
          </div>
        </form>
      </Card>
    </div>
  );
}

export function SimulationDetailPage() {
  const { simulationId = "" } = useParams<{ simulationId: string }>();
  const { activeSimulationId, refetchAll } = useSimulationContext();
  const targetId = simulationId || activeSimulationId || "";
  const [ctrlErr, setCtrlErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const detailQ = useQuery({
    queryKey: ["sim-detail", targetId],
    queryFn: () => api.getSimulation(targetId),
    enabled: Boolean(targetId),
  });
  const progressQ = useQuery({
    queryKey: ["sim-progress-page", targetId],
    queryFn: () => api.getSimulationProgress(targetId),
    enabled: Boolean(targetId),
    refetchInterval: 4000,
  });
  const cyclesQ = useQuery({
    queryKey: ["sim-cycles", targetId],
    queryFn: () => api.listSimulationCycles(targetId),
    enabled: Boolean(targetId),
    refetchInterval: 4000,
  });

  if (!targetId) {
    return (
      <EmptyState
        title="No Simulation Selected"
        description="Select a simulation from the top context bar or create a new simulation."
      />
    );
  }
  if (detailQ.isLoading) return <LoadingState label="Loading simulation console..." />;
  if (detailQ.error) return <ErrorBanner message={(detailQ.error as Error).message} />;

  const sim = detailQ.data!.simulation;
  const prog = progressQ.data;
  const cycles = cyclesQ.data ?? [];

  const runAction = async (
    action: "start" | "pause" | "resume" | "stop" | "recover",
    maxCycles?: number,
  ) => {
    setBusy(true);
    setCtrlErr(null);
    try {
      if (action === "start") await api.startSimulation(sim.id, maxCycles);
      else if (action === "pause") await api.pauseSimulation(sim.id);
      else if (action === "resume") await api.resumeSimulation(sim.id, maxCycles);
      else if (action === "stop") await api.stopSimulation(sim.id);
      else await api.recoverSimulation(sim.id);
      await Promise.all([detailQ.refetch(), progressQ.refetch(), cyclesQ.refetch(), refetchAll()]);
    } catch (err) {
      setCtrlErr(err instanceof ApiError ? err.message : "Lifecycle action failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="bg-panel border border-espresso/15 rounded-lg p-5 flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-3">
            <h1 className="font-headline text-xl font-bold text-espresso">{sim.name}</h1>
            <StatusBadge label={sim.status} tone={toneForStatus(sim.status)} />
          </div>
          <div className="flex flex-wrap gap-3 mt-2 text-xs font-mono text-espresso-mid tabular-nums">
            <span>ID: {formatShortId(sim.id)}</span>
            <span>Accounts: {sim.account_count}</span>
            <span>Seed: {sim.random_seed ?? "--"}</span>
            <span>
              Horizon: {sim.start_date} to {sim.end_date} ({sim.evaluation_frequency})
            </span>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {(sim.status === "CREATED" || sim.status === "READY") && (
            <button
              type="button"
              disabled={busy}
              onClick={() => void runAction("start")}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded bg-sage text-panel text-xs font-semibold hover:bg-sage-deep disabled:opacity-50"
            >
              <Play className="w-3.5 h-3.5" />
              {busy ? "Running Simulation..." : "Run Full 24M Simulation"}
            </button>
          )}
          {(sim.status === "PAUSED" || sim.status === "RECOVERABLE") && (
            <button
              type="button"
              disabled={busy}
              onClick={() => void runAction("resume")}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded bg-sage text-panel text-xs font-semibold hover:bg-sage-deep disabled:opacity-50"
            >
              <Play className="w-3.5 h-3.5" />
              Resume Simulation
            </button>
          )}
          {sim.status === "RUNNING" && (
            <button
              type="button"
              disabled={busy}
              onClick={() => void runAction("pause")}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded bg-amberwarn text-panel text-xs font-semibold hover:bg-amberwarn-deep disabled:opacity-50"
            >
              <Pause className="w-3.5 h-3.5" />
              Pause
            </button>
          )}
          {sim.status === "FAILED" && (
            <button
              type="button"
              disabled={busy}
              onClick={() => void runAction("recover")}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded bg-amberwarn text-panel text-xs font-semibold hover:bg-amberwarn-deep disabled:opacity-50"
            >
              <RotateCcw className="w-3.5 h-3.5" />
              Recover Checkpoint
            </button>
          )}
          {["CREATED", "READY", "RUNNING", "PAUSED", "RECOVERABLE"].includes(sim.status) && (
            <button
              type="button"
              disabled={busy}
              onClick={() => void runAction("stop")}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded border border-espresso text-espresso text-xs font-semibold hover:bg-espresso-soft disabled:opacity-50"
            >
              <Square className="w-3.5 h-3.5" />
              Stop
            </button>
          )}
        </div>
      </div>

      {ctrlErr && <ErrorBanner message={ctrlErr} />}

      {/* 24-Month Checkpoint Timeline */}
      <Card
        title="Cycle Progress Timeline"
        subtitle={
          prog
            ? `${prog.completed_cycles}/${prog.total_cycles} Cycles Completed (${prog.completion_percentage}%)`
            : undefined
        }
      >
        <div className="flex flex-wrap gap-2">
          {cycles.map((c) => (
            <div
              key={c.id}
              title={`Cycle ${c.cycle_number}: ${c.market_date} (${c.status})`}
              className={`px-2.5 py-1.5 rounded border font-mono text-[11px] tabular-nums ${
                c.status === "COMPLETED"
                  ? "bg-sage-soft border-sage-border text-sage-deep"
                  : c.status === "FAILED"
                    ? "bg-amberwarn-soft border-amberwarn-border text-amberwarn-deep"
                    : "bg-canvas border-espresso-border text-espresso-mid"
              }`}
            >
              M{String(c.cycle_number).padStart(2, "0")}
            </div>
          ))}
        </div>
      </Card>

      {/* Cycle-by-Cycle Execution Log */}
      <Card title="Cycle-by-Cycle Execution Log">
        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse text-xs font-mono tabular-nums">
            <thead>
              <tr className="border-b border-espresso/20 text-[11px] font-headline text-espresso uppercase">
                <th className="py-2 pr-4">Cycle</th>
                <th className="py-2 pr-4">Market Date</th>
                <th className="py-2 pr-4 text-right">Accounts Processed</th>
                <th className="py-2 pr-4 text-right">Accounts Failed</th>
                <th className="py-2 pr-4">Completed At</th>
                <th className="py-2 text-right">Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-espresso-soft">
              {cycles.map((c) => (
                <tr key={c.id} className="hover:bg-canvas">
                  <td className="py-2 pr-4 font-semibold text-espresso">
                    #{String(c.cycle_number).padStart(2, "0")}
                  </td>
                  <td className="py-2 pr-4">{c.market_date}</td>
                  <td className="py-2 pr-4 text-right">{c.accounts_processed}</td>
                  <td className="py-2 pr-4 text-right text-amberwarn-deep">{c.accounts_failed}</td>
                  <td className="py-2 pr-4 text-espresso-mid">{formatTimestamp(c.completed_at)}</td>
                  <td className="py-2 text-right">
                    <StatusBadge label={c.status} tone={toneForStatus(c.status)} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
    </div>
  );
}

export function SimulationComparePage() {
  const { simulations } = useSimulationContext();
  const [selectedIds, setSelectedIds] = useState<string[]>([]);

  const toggleId = (id: string) => {
    setSelectedIds((prev) =>
      prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id],
    );
  };

  const compareQ = useQuery({
    queryKey: ["sim-compare", selectedIds],
    queryFn: () => api.compareSimulations(selectedIds),
    enabled: selectedIds.length >= 2,
  });

  return (
    <div className="space-y-6">
      <div>
        <h1 className="font-headline text-2xl font-bold text-espresso tracking-tight">
          Side-by-Side Simulation Comparison
        </h1>
        <p className="text-xs text-espresso-mid mt-0.5">
          Select two or more simulation runs to inspect performance differences and configuration comparability.
        </p>
      </div>

      <Card title="Select Simulations to Compare">
        {simulations.length < 2 ? (
          <EmptyState
            title="Need At Least Two Simulations"
            description="Create a second simulation run to compare strategies, horizons, or seeds side-by-side."
          />
        ) : (
          <div className="flex flex-wrap gap-2">
            {simulations.map((s) => {
              const checked = selectedIds.includes(s.id);
              return (
                <button
                  key={s.id}
                  type="button"
                  onClick={() => toggleId(s.id)}
                  className={`px-3 py-2 rounded border text-xs font-mono transition-colors ${
                    checked
                      ? "border-sage bg-sage-soft text-sage-deep font-semibold"
                      : "border-espresso-border bg-canvas text-espresso-dark hover:bg-espresso-soft"
                  }`}
                >
                  {s.name} ({s.status})
                </button>
              );
            })}
          </div>
        )}
      </Card>

      {selectedIds.length >= 2 && (
        <Card
          title="Comparison Matrix"
          right={
            compareQ.data && (
              <StatusBadge
                label={compareQ.data.comparable ? "COMPARABLE" : "CONFIG MISMATCH"}
                tone={compareQ.data.comparable ? "sage" : "amber"}
              />
            )
          }
        >
          {compareQ.isLoading ? (
            <LoadingState />
          ) : compareQ.error ? (
            <ErrorBanner message={(compareQ.error as Error).message} />
          ) : compareQ.data ? (
            <div className="space-y-4">
              {(compareQ.data.configuration_differences ?? []).length > 0 && (
                <ErrorBanner message={compareQ.data.configuration_differences.join(" | ")} />
              )}
              <div className="overflow-x-auto">
                <table className="w-full text-left border-collapse text-xs font-mono tabular-nums">
                  <thead>
                    <tr className="border-b border-espresso/20 text-[11px] font-headline text-espresso uppercase">
                      <th className="py-2 pr-4">Simulation</th>
                      <th className="py-2 pr-4">Range</th>
                      <th className="py-2 pr-4 text-right">Return</th>
                      <th className="py-2 pr-4 text-right">Volatility</th>
                      <th className="py-2 pr-4 text-right">Sharpe</th>
                      <th className="py-2 pr-4 text-right">Max DD</th>
                      <th className="py-2 text-right">Breaches</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-espresso-soft">
                    {compareQ.data.simulations.map((row) => {
                      const simMeta = simulations.find((s) => s.id === row.simulation_id);
                      const m = row.aggregate_metrics;
                      const breaches = row.compliance_summary?.confirmed_breaches ?? 0;
                      return (
                        <tr key={row.simulation_id} className="hover:bg-canvas">
                          <td className="py-2 pr-4 font-sans font-semibold text-espresso">
                            {simMeta?.name ?? formatShortId(row.simulation_id)}
                          </td>
                          <td className="py-2 pr-4 text-espresso-mid">
                            {simMeta ? `${simMeta.start_date} to ${simMeta.end_date}` : row.status}
                          </td>
                          <td className="py-2 pr-4 text-right text-sage-deep font-semibold">
                            {formatPercent(m?.total_return, 2, true)}
                          </td>
                          <td className="py-2 pr-4 text-right">{formatPercent(m?.volatility, 2)}</td>
                          <td className="py-2 pr-4 text-right">
                            {m?.sharpe_ratio !== null && m?.sharpe_ratio !== undefined
                              ? m.sharpe_ratio.toFixed(2)
                              : "--"}
                          </td>
                          <td className="py-2 pr-4 text-right">
                            {formatPercent(m?.maximum_drawdown, 2)}
                          </td>
                          <td className="py-2 text-right">
                            <StatusBadge
                              label={String(breaches)}
                              tone={breaches === 0 ? "sage" : "amber"}
                            />
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>
          ) : null}
        </Card>
      )}
    </div>
  );
}
