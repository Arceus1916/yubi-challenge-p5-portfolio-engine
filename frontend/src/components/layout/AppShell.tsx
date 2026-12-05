import { useState, type ReactNode } from "react";
import { NavLink, useNavigate } from "react-router-dom";
import {
  Activity,
  BarChart3,
  Bot,
  CandlestickChart,
  Cpu,
  FileSpreadsheet,
  FlaskConical,
  Landmark,
  LayoutDashboard,
  Pause,
  Play,
  RefreshCw,
  RotateCcw,
  ShieldCheck,
  Users,
} from "lucide-react";
import { api, ApiError } from "../../api/client";
import { useSimulationContext } from "../../context/SimulationContext";
import { StatusBadge, toneForStatus } from "../ui/Primitives";

const NAV_ITEMS = [
  { to: "/dashboard", label: "Dashboard", icon: LayoutDashboard },
  { to: "/clients", label: "Clients (50)", icon: Users },
  { to: "/market-data", label: "Market Data", icon: CandlestickChart },
  { to: "/simulations", label: "Simulations", icon: FlaskConical },
  { to: "/agents", label: "Agent Ops", icon: Bot },
  { to: "/compliance", label: "Compliance & Decisions", icon: ShieldCheck },
  { to: "/execution", label: "Execution Ledger", icon: Activity },
  { to: "/analytics", label: "Analytics", icon: BarChart3 },
  { to: "/reports", label: "Reports", icon: FileSpreadsheet },
];

export function AppShell({ children }: { children: ReactNode }) {
  const navigate = useNavigate();
  const {
    simulations,
    activeSimulation,
    activeSimulationId,
    setActiveSimulationId,
    progress,
    refetchAll,
  } = useSimulationContext();
  const [actionBusy, setActionBusy] = useState(false);
  const [actionMsg, setActionMsg] = useState<string | null>(null);

  const handleLifecycle = async (action: "start" | "pause" | "resume" | "recover") => {
    if (!activeSimulation) return;
    setActionBusy(true);
    setActionMsg(null);
    try {
      if (action === "start") await api.startSimulation(activeSimulation.id);
      else if (action === "pause") await api.pauseSimulation(activeSimulation.id);
      else if (action === "resume") await api.resumeSimulation(activeSimulation.id);
      else await api.recoverSimulation(activeSimulation.id);
      await refetchAll();
    } catch (err) {
      setActionMsg(err instanceof ApiError ? err.message : "Simulation control failed");
    } finally {
      setActionBusy(false);
    }
  };

  const simStatus = progress?.status ?? activeSimulation?.status ?? "NONE";
  const completedCycles = progress?.completed_cycles ?? 0;
  const totalCycles = progress?.total_cycles ?? activeSimulation?.total_cycles ?? 0;

  return (
    <div className="min-h-screen bg-canvas text-espresso-dark flex">
      {/* Fixed 240px Espresso Brown Navigation Sidebar */}
      <aside className="fixed left-0 top-0 bottom-0 w-60 bg-espresso text-canvas z-40 border-r border-espresso-dark flex flex-col justify-between py-4 px-3">
        <div>
          <div className="flex items-center gap-3 px-3 pb-4 mb-3 border-b border-canvas/15">
            <div className="w-8 h-8 rounded bg-sage flex items-center justify-center text-espresso-dark shrink-0">
              <Landmark className="w-4 h-4 stroke-[2.2]" />
            </div>
            <div className="min-w-0">
              <div className="font-headline text-lg font-bold text-canvas tracking-tight leading-tight">
                Yubi
              </div>
              <div className="text-[11px] text-canvas/75 truncate">
                Autonomous Portfolio
              </div>
            </div>
          </div>

          <nav aria-label="Main Navigation" className="space-y-1">
            {NAV_ITEMS.map(({ to, label, icon: Icon }) => (
              <NavLink
                key={to}
                to={to}
                className={({ isActive }) =>
                  `flex items-center gap-3 py-2.5 px-3 rounded text-sm font-headline transition-colors duration-150 ${
                    isActive
                      ? "bg-espresso-sidebar text-panel font-bold border-l-4 border-sage pl-2"
                      : "text-canvas/80 font-medium hover:bg-espresso-sidebar/70 hover:text-panel"
                  }`
                }
              >
                <Icon className="w-4 h-4 shrink-0" />
                <span className="truncate">{label}</span>
              </NavLink>
            ))}
          </nav>
        </div>

        <div className="px-3 pt-4 border-t border-canvas/15 text-xs">
          <div className="flex items-center justify-between text-canvas/80">
            <span className="flex items-center gap-1.5">
              <Cpu className="w-3.5 h-3.5" />
              Engine Core
            </span>
            <span className="flex items-center gap-1.5 font-mono text-sage-soft text-[11px]">
              <span className="w-1.5 h-1.5 rounded-full bg-sage" />
              ACTIVE
            </span>
          </div>
          <div className="mt-1 font-mono text-[11px] text-canvas/65 tabular-nums">
            {activeSimulation ? `${completedCycles}/${totalCycles} Cycles` : "No Simulation Selected"}
          </div>
        </div>
      </aside>

      {/* Main Content Area */}
      <div className="pl-60 flex-1 min-h-screen flex flex-col">
        {/* Top 56px Simulation Context Bar */}
        <header className="sticky top-0 z-30 h-14 bg-panel border-b border-espresso-border px-6 flex items-center justify-between gap-4">
          <div className="flex items-center gap-3 min-w-0">
            <span className="font-headline text-sm font-bold text-espresso whitespace-nowrap">
              Simulation Context
            </span>
            <div className="h-4 w-px bg-espresso-border" />
            {simulations.length > 0 ? (
              <select
                aria-label="Active Simulation Run"
                value={activeSimulationId ?? ""}
                onChange={(e) => setActiveSimulationId(e.target.value || null)}
                className="font-mono text-xs tabular-nums bg-canvas border border-espresso-border rounded px-2.5 py-1.5 text-espresso-dark max-w-xs focus:outline-none focus:border-sage"
              >
                {simulations.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.name} ({s.start_date} to {s.end_date})
                  </option>
                ))}
              </select>
            ) : (
              <button
                type="button"
                onClick={() => navigate("/simulations/create")}
                className="text-xs font-mono px-2.5 py-1 rounded bg-sage-soft text-sage-deep border border-sage-border hover:bg-sage/20"
              >
                + Create Simulation Run
              </button>
            )}

            {activeSimulation && (
              <StatusBadge
                label={`${simStatus} | Cycle ${completedCycles}/${totalCycles}`}
                tone={toneForStatus(simStatus)}
              />
            )}
          </div>

          <div className="flex items-center gap-2 shrink-0">
            {actionMsg && (
              <span className="text-[11px] font-mono text-amberwarn-deep bg-amberwarn-soft border border-amberwarn-border rounded px-2 py-0.5 max-w-xs truncate">
                {actionMsg}
              </span>
            )}
            <span className="text-xs font-medium text-espresso-mid hidden xl:inline">
              Run Control
            </span>
            <div className="flex items-center border border-espresso-border rounded bg-canvas p-0.5">
              {(simStatus === "CREATED" || simStatus === "READY") && (
                <button
                  type="button"
                  disabled={actionBusy}
                  onClick={() => void handleLifecycle("start")}
                  title="Start Simulation"
                  className="p-1.5 rounded text-sage-deep hover:bg-sage-soft disabled:opacity-40"
                >
                  <Play className="w-3.5 h-3.5" />
                </button>
              )}
              {(simStatus === "PAUSED" || simStatus === "RECOVERABLE") && (
                <button
                  type="button"
                  disabled={actionBusy}
                  onClick={() => void handleLifecycle("resume")}
                  title="Resume Simulation"
                  className="p-1.5 rounded text-sage-deep hover:bg-sage-soft disabled:opacity-40"
                >
                  <Play className="w-3.5 h-3.5" />
                </button>
              )}
              {simStatus === "RUNNING" && (
                <button
                  type="button"
                  disabled={actionBusy}
                  onClick={() => void handleLifecycle("pause")}
                  title="Pause Simulation"
                  className="p-1.5 rounded text-amberwarn-deep hover:bg-amberwarn-soft disabled:opacity-40"
                >
                  <Pause className="w-3.5 h-3.5" />
                </button>
              )}
              {simStatus === "FAILED" && (
                <button
                  type="button"
                  disabled={actionBusy}
                  onClick={() => void handleLifecycle("recover")}
                  title="Recover Failed Simulation"
                  className="p-1.5 rounded text-amberwarn-deep hover:bg-amberwarn-soft disabled:opacity-40"
                >
                  <RotateCcw className="w-3.5 h-3.5" />
                </button>
              )}
              <button
                type="button"
                disabled={actionBusy}
                onClick={() => void refetchAll()}
                title="Refresh State"
                className="p-1.5 rounded text-espresso-mid hover:bg-espresso-soft disabled:opacity-40"
              >
                <RefreshCw className={`w-3.5 h-3.5 ${actionBusy ? "animate-spin" : ""}`} />
              </button>
            </div>
          </div>
        </header>

        <main className="flex-1 p-6 max-w-[1600px] w-full mx-auto space-y-6">{children}</main>
      </div>
    </div>
  );
}
