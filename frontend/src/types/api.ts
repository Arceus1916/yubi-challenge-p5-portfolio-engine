export type RiskTolerance = "CONSERVATIVE" | "MODERATE" | "AGGRESSIVE";
export type InvestmentObjective =
  | "PRESERVATION"
  | "INCOME"
  | "BALANCED"
  | "GROWTH"
  | "AGGRESSIVE_GROWTH";
export type AssetClass =
  | "EQUITY"
  | "GOVERNMENT_BOND"
  | "CORPORATE_BOND"
  | "ETF"
  | "COMMODITY"
  | "CASH_EQUIVALENT"
  | "OTHER";
export type PermissionType = "ALLOWED" | "RESTRICTED" | "EXCLUDED";
export type SimulationStatus =
  | "CREATED"
  | "VALIDATING"
  | "READY"
  | "RUNNING"
  | "PAUSED"
  | "COMPLETED"
  | "FAILED"
  | "RECOVERABLE"
  | "STOPPED";

export interface ClientProfile {
  id: string;
  client_id: string;
  investment_objective: InvestmentObjective;
  risk_tolerance: RiskTolerance;
  investment_horizon_months: number;
  liquidity_requirement: string;
  investment_experience: string | null;
  created_at: string;
  updated_at: string;
}

export interface AccountSummary {
  id: string;
  client_id: string;
  account_code: string;
  account_type: string;
  base_currency: string;
  initial_capital: string;
  cash_balance: string;
  account_version: number;
  status: string;
  created_at: string;
  updated_at: string;
}

export interface ClientSummary {
  id: string;
  client_code: string;
  display_name: string;
  status: string;
  created_at: string;
  updated_at: string;
  profile: ClientProfile | null;
  primary_account: AccountSummary | null;
  active_policy_version: number | null;
}

export interface PolicyAssetRule {
  id: string;
  asset_id: string;
  permission: PermissionType;
  min_weight: string;
  max_weight: string;
  created_at: string;
}

export interface PolicyClassRule {
  id: string;
  asset_class: AssetClass;
  permission: PermissionType;
  min_weight: string;
  max_weight: string;
}

export interface PolicyVersion {
  id: string;
  client_id: string;
  version: number;
  objective: InvestmentObjective;
  risk_tolerance: RiskTolerance;
  max_portfolio_volatility: string | null;
  max_drawdown: string | null;
  min_liquidity_weight: string;
  max_portfolio_turnover: string | null;
  max_asset_concentration: string;
  effective_from: string;
  effective_until: string | null;
  is_active: boolean;
  created_at: string;
  asset_rules: PolicyAssetRule[];
  class_rules: PolicyClassRule[];
}

export interface ClientDetailResponse {
  client: ClientSummary;
  accounts: AccountSummary[];
  active_policy: PolicyVersion | null;
  policy_versions_count: number;
}

export interface ClientListResponse {
  total: number;
  items: ClientSummary[];
}

export interface AssetItem {
  id: string;
  symbol: string;
  name: string;
  asset_class: AssetClass;
  sector: string | null;
  currency: string;
  is_active: boolean;
}

export interface DatasetItem {
  id: string;
  name: string;
  source: string;
  source_version: string | null;
  file_checksum: string;
  start_date: string;
  end_date: string;
  frequency: string;
  base_currency: string;
  status: string;
  metadata_json: Record<string, unknown> | null;
  created_at: string;
}

export interface MarketPriceItem {
  id: number;
  dataset_id: string;
  asset_id: string;
  observation_date: string;
  open_price: string | null;
  high_price: string | null;
  low_price: string | null;
  close_price: string;
  adjusted_close: string | null;
  volume: string | null;
  data_quality: string;
}

export interface SimulationItem {
  id: string;
  name: string;
  dataset_id: string;
  start_date: string;
  end_date: string;
  evaluation_frequency: string;
  base_currency: string;
  random_seed: number | null;
  status: SimulationStatus;
  configuration: Record<string, unknown>;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
  account_count: number;
  total_cycles: number;
}

export interface SimulationAccountRef {
  id: string;
  simulation_id: string;
  account_id: string;
  initial_cash: string;
  initial_policy_id: string;
  initial_state_hash: string;
  status: string;
}

export interface SimulationDetailResponse {
  simulation: SimulationItem;
  accounts: SimulationAccountRef[];
}

export interface SimulationProgress {
  simulation_id: string;
  status: SimulationStatus;
  completed_cycles: number;
  total_cycles: number;
  completion_percentage: number;
  current_market_date: string | null;
  accounts_processed_last_cycle: number;
  accounts_failed_last_cycle: number;
}

export interface SimulationCycleItem {
  id: string;
  cycle_number: number;
  market_date: string;
  status: string;
  accounts_processed: number;
  accounts_failed: number;
  started_at: string | null;
  completed_at: string | null;
}

export interface SimulationClientPortfolio {
  simulation_id: string;
  client_id: string;
  account_id: string;
  simulation_account_id: string;
  initial_cash: string;
  cash_balance: string;
  holdings_value: string;
  total_value: string;
  holdings: Array<{
    asset_id: string;
    symbol: string;
    asset_class: string;
    quantity: string;
    average_cost: string;
    market_price: string | null;
    market_value: string;
    weight: string;
  }>;
  snapshots: Array<{
    snapshot_date: string;
    cash_balance: string;
    holdings_value: string;
    total_value: string;
    portfolio_return: number | null;
    cumulative_return: number | null;
    drawdown: number | null;
  }>;
  transactions: Array<{
    id: string;
    order_id: string;
    proposal_id: string | null;
    symbol: string;
    side: string;
    quantity: string;
    execution_price: string;
    gross_value: string;
    fees: string;
    net_cash_change: string;
    simulation_date: string;
  }>;
}

export interface SimulationAnalytics {
  simulation_id: string;
  status: SimulationStatus;
  aggregate_metrics: {
    total_return: number | null;
    annualized_return: number | null;
    volatility: number | null;
    sharpe_ratio: number | null;
    maximum_drawdown: number | null;
    value_at_risk: number | null;
    expected_shortfall: number | null;
    benchmark_return: number | null;
  } | null;
  benchmark: {
    aggregate_total_return?: number | null;
    aggregate_annualized_return?: number | null;
    aggregate_volatility?: number | null;
    aggregate_sharpe?: number | null;
    aggregate_max_drawdown?: number | null;
    benchmark_total_return?: number | null;
    excess_return?: number | null;
  } | null;
  equity_curve: Array<{
    cycle_number: number;
    market_date: string;
    cash_balance: number;
    holdings_value: number;
    total_value: number;
    average_drawdown: number;
  }>;
  client_metrics: Array<{
    account_id: string;
    total_return: number | null;
    annualized_return: number | null;
    volatility: number | null;
    sharpe_ratio: number | null;
    maximum_drawdown: number | null;
  }>;
  compliance_summary: {
    total_proposals: number;
    prevented_rejections: number;
    compliance_checks_rejected?: number;
    executed_orders: number;
    confirmed_breaches: number;
  };
  agent_effectiveness: Array<{
    agent_code: string;
    total: number;
    success: number;
    failed: number;
    total_ms: number;
    avg_ms: number;
  }>;
}

export interface SimulationCompareResponse {
  comparable: boolean;
  configuration_differences: string[];
  simulations: SimulationAnalytics[];
}

export interface AgentDefinitionItem {
  id: string;
  agent_code: string;
  name: string;
  responsibility: string;
  agent_type: string;
  version: string;
  is_enabled: boolean;
  stats: {
    total: number;
    success: number;
    failed: number;
    avg_ms: number;
  };
}

export interface AgentExecutionItem {
  id: string;
  agent_id: string;
  agent_code: string;
  simulation_id: string;
  cycle_id: string;
  account_id: string | null;
  task_type: string;
  status: string;
  execution_time_ms: number | null;
  started_at: string;
  completed_at: string | null;
  error_details: Record<string, unknown> | null;
}

export interface AgentExecutionDetail {
  id: string;
  agent_code: string;
  simulation_id: string;
  cycle_id: string;
  account_id: string | null;
  task_type: string;
  status: string;
  input_data: Record<string, unknown>;
  output_data: Record<string, unknown> | null;
  error_details: Record<string, unknown> | null;
  execution_time_ms: number | null;
  depends_on: string[];
}

export interface DecisionListItem {
  id: string;
  account_id: string;
  simulation_id: string;
  cycle_id: string;
  proposal_type: string;
  status: string;
  policy_id: string;
  created_at: string;
}

export interface DecisionDetailResponse {
  proposal: {
    id: string;
    account_id: string;
    simulation_id: string;
    cycle_id: string;
    policy_id: string;
    market_snapshot_id: string;
    proposal_type: string;
    status: string;
    rationale: Record<string, unknown> | null;
    target_allocation: Record<string, string> | null;
    created_at: string;
  };
  proposed_trades: Array<{
    id: string;
    symbol: string;
    side: string;
    quantity: string;
    reference_price: string;
    estimated_value: string;
    estimated_fees: string;
  }>;
  risk_assessment: {
    id: string;
    risk_status: string;
    portfolio_volatility: number | null;
    maximum_drawdown: number | null;
    value_at_risk: number | null;
    expected_shortfall: number | null;
    concentration_score: number | null;
    liquidity_score: number | null;
    risk_details: Record<string, unknown> | null;
  } | null;
  compliance_checks: Array<{
    id: string;
    validation_stage: string;
    decision: string;
    account_version: number;
    rules_evaluated: number;
    violations: Array<{ rule_id?: string; reason?: string }>;
    validation_hash: string;
    created_at: string;
  }>;
  orders: Array<{
    id: string;
    symbol: string;
    side: string;
    quantity: string;
    status: string;
  }>;
  transactions: Array<{
    id: string;
    order_id: string;
    symbol: string;
    side: string;
    quantity: string;
    execution_price: string;
    gross_value: string;
    fees: string;
    net_cash_change: string;
  }>;
}

export interface ComplianceSummaryResponse {
  simulation_id: string | null;
  total_checks: number;
  approved_checks: number;
  prevented_rejections: number;
  confirmed_breaches: number;
}

export interface ComplianceCheckItem {
  id: string;
  proposal_id: string;
  account_id: string;
  policy_id: string;
  validation_stage: string;
  account_version: number;
  decision: string;
  rules_evaluated: number;
  violations: Array<{ rule_id?: string; reason?: string }>;
  created_at: string;
}

export interface ExecutionOrderItem {
  id: string;
  simulation_id: string;
  proposal_id: string;
  symbol: string;
  side: string;
  quantity: string;
  order_type: string;
  status: string;
  created_at: string;
}

export interface ExecutionTransactionItem {
  id: string;
  simulation_id: string;
  order_id: string;
  symbol: string;
  side: string;
  quantity: string;
  execution_price: string;
  gross_value: string;
  fees: string;
  net_cash_change: string;
  simulation_date: string;
}

export interface AuditEventItem {
  id: number;
  simulation_id: string | null;
  account_id: string | null;
  actor_type: string;
  event_type: string;
  entity_type: string;
  entity_id: string | null;
  event_data: Record<string, unknown> | null;
  correlation_id: string;
  occurred_at: string;
}
