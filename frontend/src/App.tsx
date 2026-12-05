import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { AppShell } from "./components/layout/AppShell";
import { SimulationProvider } from "./context/SimulationContext";
import { AgentsPage } from "./pages/AgentsPage";
import { AnalyticsPage, ReportsPage } from "./pages/AnalyticsReportsPage";
import { ClientDetailPage } from "./pages/ClientDetailPage";
import { ClientsPage } from "./pages/ClientsPage";
import { ComplianceDecisionsPage, DecisionDetailPage } from "./pages/ComplianceDecisionsPage";
import { DashboardPage } from "./pages/DashboardPage";
import { ExecutionLedgerPage } from "./pages/ExecutionLedgerPage";
import { MarketDataPage } from "./pages/MarketDataPage";
import {
  SimulationComparePage,
  SimulationCreatePage,
  SimulationDetailPage,
  SimulationsListPage,
} from "./pages/SimulationsPage";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: 1,
      staleTime: 5000,
    },
  },
});

export function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <SimulationProvider>
        <BrowserRouter>
          <AppShell>
            <Routes>
              <Route path="/" element={<Navigate to="/dashboard" replace />} />
              <Route path="/dashboard" element={<DashboardPage />} />

              <Route path="/clients" element={<ClientsPage />} />
              <Route
                path="/clients/:clientId"
                element={<ClientDetailPage activeTab="portfolio" />}
              />
              <Route
                path="/clients/:clientId/portfolio"
                element={<ClientDetailPage activeTab="portfolio" />}
              />
              <Route
                path="/clients/:clientId/profile"
                element={<ClientDetailPage activeTab="profile" />}
              />
              <Route
                path="/clients/:clientId/policy"
                element={<ClientDetailPage activeTab="policy" />}
              />
              <Route
                path="/clients/:clientId/transactions"
                element={<ClientDetailPage activeTab="transactions" />}
              />
              <Route
                path="/clients/:clientId/performance"
                element={<ClientDetailPage activeTab="performance" />}
              />
              <Route
                path="/clients/:clientId/decisions"
                element={<ClientDetailPage activeTab="decisions" />}
              />

              <Route path="/market-data" element={<MarketDataPage />} />

              <Route path="/simulations" element={<SimulationsListPage />} />
              <Route path="/simulations/create" element={<SimulationCreatePage />} />
              <Route path="/simulations/compare" element={<SimulationComparePage />} />
              <Route path="/simulations/:simulationId" element={<SimulationDetailPage />} />

              <Route path="/agents" element={<AgentsPage />} />
              <Route path="/agents/executions" element={<AgentsPage />} />
              <Route path="/agents/:agentId" element={<AgentsPage />} />

              <Route path="/decisions" element={<ComplianceDecisionsPage />} />
              <Route path="/decisions/:proposalId" element={<DecisionDetailPage />} />
              <Route path="/compliance" element={<ComplianceDecisionsPage />} />
              <Route path="/execution" element={<ExecutionLedgerPage />} />

              <Route path="/analytics" element={<AnalyticsPage />} />
              <Route path="/reports" element={<ReportsPage />} />

              <Route path="*" element={<Navigate to="/dashboard" replace />} />
            </Routes>
          </AppShell>
        </BrowserRouter>
      </SimulationProvider>
    </QueryClientProvider>
  );
}

export default App;
