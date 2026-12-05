import type {
  AgentDefinitionItem,
  AgentExecutionDetail,
  AgentExecutionItem,
  AssetItem,
  AuditEventItem,
  ClientDetailResponse,
  ClientListResponse,
  ComplianceCheckItem,
  ComplianceSummaryResponse,
  DatasetItem,
  DecisionDetailResponse,
  DecisionListItem,
  ExecutionOrderItem,
  ExecutionTransactionItem,
  MarketPriceItem,
  PolicyVersion,
  SimulationAnalytics,
  SimulationClientPortfolio,
  SimulationCompareResponse,
  SimulationCycleItem,
  SimulationDetailResponse,
  SimulationItem,
  SimulationProgress,
} from "../types/api";

const BASE = (import.meta.env.VITE_API_BASE_URL ?? "").replace(/\/$/, "");

export class ApiError extends Error {
  status: number;
  code: string;
  details: Record<string, unknown>;

  constructor(
    message: string,
    status: number,
    code = "API_ERROR",
    details: Record<string, unknown> = {},
  ) {
    super(message);
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const url = `${BASE}${path}`;
  const res = await fetch(url, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
  });
  const text = await res.text();
  let parsed: unknown = null;
  try {
    parsed = text ? JSON.parse(text) : null;
  } catch {
    parsed = text;
  }
  if (!res.ok) {
    const errObj =
      parsed && typeof parsed === "object" ? (parsed as Record<string, unknown>) : {};
    const nestedErr =
      errObj.error && typeof errObj.error === "object"
        ? (errObj.error as Record<string, unknown>)
        : errObj;
    const msg =
      typeof nestedErr.message === "string"
        ? nestedErr.message
        : `Request failed with HTTP ${res.status}`;
    const code = typeof nestedErr.code === "string" ? nestedErr.code : "HTTP_ERROR";
    const details =
      nestedErr.details && typeof nestedErr.details === "object"
        ? (nestedErr.details as Record<string, unknown>)
        : {};
    throw new ApiError(msg, res.status, code, details);
  }
  return parsed as T;
}

export const api = {
  health: () => request<{ status: string; checks: Record<string, string> }>("/api/v1/health"),

  // Clients & Policies
  listClients: (params?: {
    search?: string;
    risk_tolerance?: string;
    investment_objective?: string;
    limit?: number;
  }) => {
    const sp = new URLSearchParams();
    if (params?.search) sp.set("search", params.search);
    if (params?.risk_tolerance) sp.set("risk_tolerance", params.risk_tolerance);
    if (params?.investment_objective) sp.set("investment_objective", params.investment_objective);
    if (params?.limit) sp.set("limit", String(params.limit));
    const q = sp.toString();
    return request<ClientListResponse>(`/api/v1/clients${q ? `?${q}` : ""}`);
  },
  getClient: (clientId: string) => request<ClientDetailResponse>(`/api/v1/clients/${clientId}`),
  listClientPolicies: (clientId: string) =>
    request<PolicyVersion[]>(`/api/v1/clients/${clientId}/policies`),
  updateClientPolicy: (clientId: string, payload: Record<string, unknown>) =>
    request<PolicyVersion>(`/api/v1/clients/${clientId}/policy`, {
      method: "PUT",
      body: JSON.stringify(payload),
    }),

  // Market Data
  listAssets: (params?: { asset_class?: string; active_only?: boolean }) => {
    const sp = new URLSearchParams();
    if (params?.asset_class) sp.set("asset_class", params.asset_class);
    if (params?.active_only) sp.set("active_only", "true");
    const q = sp.toString();
    return request<AssetItem[]>(`/api/v1/market-data/assets${q ? `?${q}` : ""}`);
  },
  listDatasets: () => request<DatasetItem[]>("/api/v1/market-data/datasets"),
  importDataset: (payload: {
    name: string;
    source: string;
    frequency: string;
    base_currency: string;
    csv_content: string;
    min_trading_days: number;
  }) =>
    request<DatasetItem>("/api/v1/market-data/datasets/import", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  getDatasetPrices: (datasetId: string, asOfDate: string, startDate?: string) => {
    const sp = new URLSearchParams({ as_of_date: asOfDate });
    if (startDate) sp.set("start_date", startDate);
    return request<MarketPriceItem[]>(`/api/v1/market-data/datasets/${datasetId}/prices?${sp}`);
  },

  // Simulations
  listSimulations: () => request<SimulationItem[]>("/api/v1/simulations"),
  getSimulation: (id: string) => request<SimulationDetailResponse>(`/api/v1/simulations/${id}`),
  createSimulation: (payload: Record<string, unknown>) =>
    request<SimulationDetailResponse>("/api/v1/simulations", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  startSimulation: (id: string, maxCycles?: number) =>
    request<Record<string, unknown>>(
      `/api/v1/simulations/${id}/start${maxCycles ? `?max_cycles=${maxCycles}` : ""}`,
      { method: "POST" },
    ),
  pauseSimulation: (id: string) =>
    request<Record<string, unknown>>(`/api/v1/simulations/${id}/pause`, { method: "POST" }),
  resumeSimulation: (id: string, maxCycles?: number) =>
    request<Record<string, unknown>>(
      `/api/v1/simulations/${id}/resume${maxCycles ? `?max_cycles=${maxCycles}` : ""}`,
      { method: "POST" },
    ),
  stopSimulation: (id: string) =>
    request<Record<string, unknown>>(`/api/v1/simulations/${id}/stop`, { method: "POST" }),
  recoverSimulation: (id: string) =>
    request<Record<string, unknown>>(`/api/v1/simulations/${id}/recover`, { method: "POST" }),
  getSimulationProgress: (id: string) =>
    request<SimulationProgress>(`/api/v1/simulations/${id}/progress`),
  listSimulationCycles: (id: string) =>
    request<SimulationCycleItem[]>(`/api/v1/simulations/${id}/cycles`),
  getSimulationClientPortfolio: (simId: string, clientId: string) =>
    request<SimulationClientPortfolio>(
      `/api/v1/simulations/${simId}/clients/${clientId}/portfolio`,
    ),
  compareSimulations: (ids: string[]) => {
    const sp = new URLSearchParams();
    ids.forEach((id) => sp.append("ids", id));
    return request<SimulationCompareResponse>(`/api/v1/simulations/compare?${sp}`);
  },

  // Agents
  listAgents: () => request<AgentDefinitionItem[]>("/api/v1/agents"),
  getAgentStatus: (simulationId?: string) =>
    request<{ simulation_id: string | null; counts: Record<string, number> }>(
      `/api/v1/agents/status${simulationId ? `?simulation_id=${simulationId}` : ""}`,
    ),
  listAgentExecutions: (params?: {
    simulation_id?: string;
    status?: string;
    limit?: number;
  }) => {
    const sp = new URLSearchParams();
    if (params?.simulation_id) sp.set("simulation_id", params.simulation_id);
    if (params?.status) sp.set("status", params.status);
    if (params?.limit) sp.set("limit", String(params.limit));
    const q = sp.toString();
    return request<AgentExecutionItem[]>(`/api/v1/agents/executions${q ? `?${q}` : ""}`);
  },
  getAgentExecution: (executionId: string) =>
    request<AgentExecutionDetail>(`/api/v1/agents/executions/${executionId}`),

  // Decisions, Compliance & Execution
  listDecisions: (params?: {
    simulation_id?: string;
    account_id?: string;
    status?: string;
    limit?: number;
  }) => {
    const sp = new URLSearchParams();
    if (params?.simulation_id) sp.set("simulation_id", params.simulation_id);
    if (params?.account_id) sp.set("account_id", params.account_id);
    if (params?.status) sp.set("status", params.status);
    if (params?.limit) sp.set("limit", String(params.limit));
    const q = sp.toString();
    return request<DecisionListItem[]>(`/api/v1/decisions${q ? `?${q}` : ""}`);
  },
  getDecisionDetail: (proposalId: string) =>
    request<DecisionDetailResponse>(`/api/v1/decisions/${proposalId}`),
  getComplianceSummary: (simulationId?: string) =>
    request<ComplianceSummaryResponse>(
      `/api/v1/compliance/summary${simulationId ? `?simulation_id=${simulationId}` : ""}`,
    ),
  listComplianceChecks: (params?: {
    simulation_id?: string;
    decision?: string;
    limit?: number;
  }) => {
    const sp = new URLSearchParams();
    if (params?.simulation_id) sp.set("simulation_id", params.simulation_id);
    if (params?.decision) sp.set("decision", params.decision);
    if (params?.limit) sp.set("limit", String(params.limit));
    const q = sp.toString();
    return request<ComplianceCheckItem[]>(`/api/v1/compliance/checks${q ? `?${q}` : ""}`);
  },
  listOrders: (params?: { simulation_id?: string; status?: string; limit?: number }) => {
    const sp = new URLSearchParams();
    if (params?.simulation_id) sp.set("simulation_id", params.simulation_id);
    if (params?.status) sp.set("status", params.status);
    if (params?.limit) sp.set("limit", String(params.limit));
    const q = sp.toString();
    return request<ExecutionOrderItem[]>(`/api/v1/execution/orders${q ? `?${q}` : ""}`);
  },
  listTransactions: (params?: { simulation_id?: string; limit?: number }) => {
    const sp = new URLSearchParams();
    if (params?.simulation_id) sp.set("simulation_id", params.simulation_id);
    if (params?.limit) sp.set("limit", String(params.limit));
    const q = sp.toString();
    return request<ExecutionTransactionItem[]>(
      `/api/v1/execution/transactions${q ? `?${q}` : ""}`,
    );
  },
  listAuditEvents: (params?: { simulation_id?: string; limit?: number }) => {
    const sp = new URLSearchParams();
    if (params?.simulation_id) sp.set("simulation_id", params.simulation_id);
    if (params?.limit) sp.set("limit", String(params.limit));
    const q = sp.toString();
    return request<AuditEventItem[]>(`/api/v1/audit/events${q ? `?${q}` : ""}`);
  },

  // Analytics & Reports
  getSimulationAnalytics: (simulationId: string) =>
    request<SimulationAnalytics>(`/api/v1/analytics/simulations/${simulationId}`),
  getSimulationReport: (simulationId: string) =>
    request<Record<string, unknown>>(`/api/v1/simulations/${simulationId}/report`),
  exportReportUrl: (simulationId: string, fmt: "csv" | "pdf" | "json") =>
    `${BASE}/api/v1/simulations/${simulationId}/report/export?fmt=${fmt}`,
};
