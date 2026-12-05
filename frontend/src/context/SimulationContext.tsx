import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import type { SimulationItem, SimulationProgress } from "../types/api";

interface SimulationContextValue {
  simulations: SimulationItem[];
  activeSimulation: SimulationItem | null;
  activeSimulationId: string | null;
  setActiveSimulationId: (id: string | null) => void;
  progress: SimulationProgress | null;
  isLoading: boolean;
  refetchAll: () => Promise<void>;
}

const SimulationContext = createContext<SimulationContextValue | null>(null);

export function SimulationProvider({ children }: { children: ReactNode }) {
  const [selectedId, setSelectedId] = useState<string | null>(() => {
    try {
      return localStorage.getItem("yubi_active_simulation_id");
    } catch {
      return null;
    }
  });

  const simsQuery = useQuery({
    queryKey: ["simulations"],
    queryFn: api.listSimulations,
    refetchInterval: 8000,
  });

  const simulations = simsQuery.data ?? [];

  useEffect(() => {
    if (simulations.length === 0) return;
    const exists = selectedId && simulations.some((s) => s.id === selectedId);
    if (!exists) {
      const completed = simulations.find((s) => s.status === "COMPLETED");
      const nextId = (completed ?? simulations[0]).id;
      setSelectedId(nextId);
      try {
        localStorage.setItem("yubi_active_simulation_id", nextId);
      } catch {
        // Ignore storage errors
      }
    }
  }, [simulations, selectedId]);

  const setActiveSimulationId = (id: string | null) => {
    setSelectedId(id);
    try {
      if (id) localStorage.setItem("yubi_active_simulation_id", id);
      else localStorage.removeItem("yubi_active_simulation_id");
    } catch {
      // Ignore storage errors
    }
  };

  const activeSimulation = simulations.find((s) => s.id === selectedId) ?? simulations[0] ?? null;

  const progressQuery = useQuery({
    queryKey: ["simulation-progress", activeSimulation?.id],
    queryFn: () => api.getSimulationProgress(activeSimulation!.id),
    enabled: Boolean(activeSimulation?.id),
    refetchInterval: activeSimulation?.status === "RUNNING" ? 2500 : 12000,
  });

  const refetchAll = async () => {
    await simsQuery.refetch();
    if (activeSimulation?.id) {
      await progressQuery.refetch();
    }
  };

  return (
    <SimulationContext.Provider
      value={{
        simulations,
        activeSimulation,
        activeSimulationId: activeSimulation?.id ?? null,
        setActiveSimulationId,
        progress: progressQuery.data ?? null,
        isLoading: simsQuery.isLoading,
        refetchAll,
      }}
    >
      {children}
    </SimulationContext.Provider>
  );
}

export function useSimulationContext() {
  const ctx = useContext(SimulationContext);
  if (!ctx) throw new Error("useSimulationContext must be used inside SimulationProvider");
  return ctx;
}
