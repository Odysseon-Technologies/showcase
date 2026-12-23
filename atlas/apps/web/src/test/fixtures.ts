import type { ForecastRun, Plan } from "../api/types";

/** Records shaped like the API's answers, for tests only. */
export const FORECAST: ForecastRun = {
  id: 4, status: "succeeded", progress: 1, error: null, cutoff: "2026-11-30", horizon: 28, model: null, code_version: "0.1.0",
  dataset_checksum: "abc123", dataset_as_of: "2026-11-30", is_current: true, created_at: "2026-12-01T08:00:00Z",
};

export const PLAN: Plan = {
  id: 9, status: "draft", revision: 1, parent_run_id: null, scenario_id: 3, scenario_name: "December",
  params: { demand_uplift_pct: 0, supplier_delay_days: 0, budget: null, service_buffer_days: null, planning_date: null, move_days: null },
  forecast_run_id: 4, forecast_cutoff: "2026-11-30", planning_date: "2026-12-01", created_at: "2026-12-01T09:00:00Z",
  created_by_user_id: 1, scenario_created_by_user_id: 1, created_by: "planner@demo.test", currency: "INR", total_cost: "672.00", cost_before_budget: "672.00",
  version: 1, other_currency_lines: 0, over_budget: false, order_lines: 1, withheld_lines: 1, shortage_lines: 1, total_lines: 2, allocation: null, is_current: true,
};
