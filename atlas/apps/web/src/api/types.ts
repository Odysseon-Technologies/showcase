/** Types shared by several pages. A page keeps the types of its own endpoints in its own file. */

export type Role = "planner" | "approver" | "analyst" | "viewer" | "admin";

export interface LoginResponse {
  status: "signed_in" | "code_required";
  tenant: string | null;
  role: Role | null;
}

export interface Me {
  user_id: number;
  tenant_id: number;
  tenant_slug: string;
  role: Role;
  email: string;
  second_factor: boolean;
  second_factor_missing: boolean;
}

/** The API sends decimals as strings to keep them exact. */
export type Decimal = string | number;

/** A forecast run, as listed by GET /forecast-runs. */
export interface ForecastRun {
  id: number;
  status: "queued" | "running" | "succeeded" | "failed" | "cancelled";
  progress: number;
  error: string | null;
  cutoff: string;
  horizon: number;
  model: string | null;
  code_version: string;
  dataset_checksum: string;
  dataset_as_of: string;
  /** False once sales were imported after this run was started. */
  is_current: boolean;
  created_at: string;
}

export interface ScenarioParams {
  demand_uplift_pct: number;
  supplier_delay_days: number;
  budget: Decimal | null;
  service_buffer_days: number | null;
  planning_date: string | null;
  /** Days a stock move between locations takes. Null: spare stock is only pointed out. */
  move_days: number | null;
}

export interface Scenario {
  id: number;
  name: string;
  forecast_run_id: number;
  params: ScenarioParams;
  created_at: string;
}

interface AllocationResult {
  status: string;
  cost: Decimal;
  unmet_units: number;
}

/** A purchase plan, as listed by GET /recommendation-runs. */
export interface Plan {
  id: number;
  status: "draft" | "approved" | "superseded";
  revision: number;
  /** Rises with every change to a draft. Approving names the version that was reviewed. */
  version: number;
  parent_run_id: number | null;
  scenario_id: number | null;
  scenario_name: string | null;
  params: ScenarioParams;
  forecast_run_id: number;
  forecast_cutoff: string;
  planning_date: string;
  created_at: string;
  created_by_user_id: number | null;
  scenario_created_by_user_id: number | null;
  created_by: string | null;
  currency: string;
  total_cost: Decimal;
  cost_before_budget: Decimal;
  /** Lines priced in another currency; not part of `total_cost`. */
  other_currency_lines: number;
  over_budget: boolean;
  order_lines: number;
  withheld_lines: number;
  shortage_lines: number;
  total_lines: number;
  allocation: { budget: Decimal; needed_units: number; chosen: AllocationResult; greedy: AllocationResult } | null;
  /** False once data was imported after this plan was made. */
  is_current: boolean;
}

export interface StockMove {
  location_code: string;
  units: number;
}

/** One SKU at one location in a plan. */
export interface PlanLine {
  id: number;
  sku_code: string;
  sku_name: string;
  unit: string;
  location_code: string;
  supplier_code: string | null;
  status: "order" | "no_order" | "withheld";
  suggested_qty: number;
  order_qty: number;
  unit_cost: Decimal | null;
  cost: Decimal | null;
  currency: string | null;
  position: number | null;
  target_stock: Decimal | null;
  need_units: number;
  qty_before_budget: number;
  pack_qty: number | null;
  moq: number | null;
  lead_time_days: number | null;
  days_of_cover: Decimal | null;
  expected_shortage_date: string | null;
  confidence: string;
  flags: string[];
  reasons: string[];
  override_reason: string | null;
  /** Stock moves between locations. `location_code` is the other end. */
  moves_in: StockMove[];
  moves_out: StockMove[];
}

/** An entry in the history of a plan. */
export interface HistoryEvent {
  at: string;
  action: string;
  actor: string | null;
  actor_id: number | null;
  detail: Record<string, unknown>;
}
