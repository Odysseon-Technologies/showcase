import { fireEvent, screen, within } from "@testing-library/react";
import { expect, test, vi } from "vitest";

import { FORECAST, PLAN } from "../test/fixtures";
import { fail, mockApi, renderPage } from "../test/mockApi";
import PlanSummary from "./PlanSummary";

const APPROVED_PLAN = {
  ...PLAN,
  status: "approved" as const,
  params: { ...PLAN.params, budget: "5000.00" },
  total_cost: "4500.00",
  cost_before_budget: "6200.00",
  order_lines: 11,
  shortage_lines: 2,
  withheld_lines: 1,
};

function makeLine(index: number, overrides: Record<string, unknown> = {}) {
  return {
    id: index,
    sku_code: `SKU-${String(index).padStart(3, "0")}`,
    sku_name: `Item ${index}`,
    unit: "unit",
    location_code: "WH-01",
    supplier_code: "SUP-1",
    status: "order",
    order_qty: 10,
    unit_cost: String(index * 10),
    cost: String(index * 100),
    currency: "INR",
    expected_shortage_date: null,
    confidence: "normal",
    flags: [],
    reasons: ["Covers lead time."],
    override_reason: null,
    ...overrides,
  };
}

const LINES = [
  ...Array.from({ length: 11 }, (_, index) => makeLine(index + 1)),
  makeLine(90, {
    sku_code: "SKU-090",
    sku_name: "Shortage bolt",
    status: "withheld",
    order_qty: 0,
    unit_cost: null,
    cost: null,
    expected_shortage_date: "2026-12-05",
    flags: ["no_supplier"],
    reasons: ["No supplier terms."],
  }),
];

const HISTORY = [
  { at: "2026-12-01T09:00:00Z", action: "plan.created", actor: "planner@demo.test", actor_id: 1, detail: {} },
  { at: "2026-12-01T11:30:00Z", action: "plan.approved", actor: "approver@demo.test", actor_id: 2, detail: { revision: 1 } },
];

const OPS_SUMMARY = {
  has_data: true,
  as_of: "2026-12-02",
  inventory: { value: "10000.00", currency: "INR", counted_on: "2026-11-30", age_days: 2, is_stale: false, pairs: 20, pairs_without_price: 0 },
  plan: { run_id: 9, is_current: true },
  forecast: { run_id: 4, cutoff: "2026-11-30", horizon: 28, age_days: 2, is_stale: false },
};

const STOCK_HEALTH = {
  as_of: "2026-11-30",
  sales_from: "2026-09-01",
  sales_to: "2026-11-30",
  days: 90,
  max_cover_days: 180,
  currency: "INR",
  unsold: { value: "1200.00", total: 3, without_price: 0 },
  excess: { value: "800.00", total: 2, without_price: 0 },
  late_orders: { value: "400.00", total: 1, without_price: 0 },
  stockouts: { days: 9, recorded_days: 180, total: 2 },
  suppliers: { total: 1, skus_without_price: 0, only_source_share: 0.5 },
};

const EVALUATION = {
  run: FORECAST,
  selected_label: "selected",
  baseline_label: "seasonal_naive",
  aggregates: [
    { model: "selected", metric: "period_error", value: "0.142" },
    { model: "seasonal_naive", metric: "period_error", value: "0.210" },
    { model: "selected", metric: "wape", value: "0.256" },
    { model: "seasonal_naive", metric: "wape", value: "0.292" },
  ],
  series_total: 10,
  series_compared: 8,
  baseline_chosen: 2,
  insufficient_history: 2,
};

const ROUTES = {
  "GET /recommendation-runs/9": APPROVED_PLAN,
  "GET /recommendation-runs/9/lines": LINES,
  "GET /recommendation-runs/9/history": HISTORY,
  "GET /operations/summary": OPS_SUMMARY,
  "GET /operations/stock-health": STOCK_HEALTH,
  "GET /forecast-runs/4/evaluation": EVALUATION,
};

test("renders the summary with top ten orders, shortage gaps, errors and prints", async () => {
  const print = vi.fn();
  vi.stubGlobal("print", print);
  mockApi(ROUTES);
  renderPage(<PlanSummary />, { path: "/planner/summary?run=9" });

  expect(await screen.findByRole("heading", { name: "December", level: 1 })).toBeInTheDocument();
  expect(screen.getByText("Recommendation only. Nothing has been ordered.")).toBeInTheDocument();
  expect(screen.getByText("demo")).toBeInTheDocument();
  expect(screen.getByText(/Plan #9, revision 1/)).toBeInTheDocument();
  expect(screen.getByText("approved")).toBeInTheDocument();
  expect(screen.getByText(/planner@demo\.test/)).toBeInTheDocument();
  expect(await screen.findByText(/approver@demo\.test/)).toBeInTheDocument();
  expect(screen.getByRole("group", { name: "Order cost" })).toHaveTextContent(/4,500\.00/);
  expect(screen.getByRole("group", { name: "Budget" })).toHaveTextContent(/5,000\.00.*6,200\.00/);
  expect(await screen.findByRole("group", { name: "Period error" })).toHaveTextContent(/14\.2%.*21%/);
  expect(await screen.findByRole("group", { name: "WAPE" })).toHaveTextContent(/25\.6%.*29\.2%/);
  expect(await screen.findByRole("group", { name: "Stock without a sale" })).toHaveTextContent(/1,200\.00/);
  expect(screen.getAllByText("30 Nov 2026").length).toBeGreaterThan(0);

  const topOrders = within((await screen.findAllByRole("region", { name: "Ten most expensive order lines" }))[0]);
  expect(topOrders.getAllByRole("row")).toHaveLength(11);
  expect(topOrders.getAllByRole("row")[1]).toHaveTextContent("SKU-011");
  expect(topOrders.queryByText("SKU-001")).not.toBeInTheDocument();

  const shortages = within(screen.getAllByRole("region", { name: "Shortages expected with no order" })[0]);
  expect(shortages.getByText("SKU-090")).toBeInTheDocument();
  expect(shortages.getByText("no supplier")).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "Print" }));
  expect(print).toHaveBeenCalledTimes(1);
});

test("warns at the top when the plan is no longer current", async () => {
  mockApi({ ...ROUTES, "GET /recommendation-runs/9": { ...PLAN, is_current: false }, "GET /recommendation-runs/9/history": [HISTORY[0]] });
  renderPage(<PlanSummary />, { path: "/planner/summary?run=9" });
  expect(await screen.findByText(/This plan is no longer current/)).toBeInTheDocument();
  expect(await screen.findByText("Not approved yet")).toBeInTheDocument();
});

test("shows missing figures with the reason when secondary requests fail", async () => {
  mockApi({
    ...ROUTES,
    "GET /recommendation-runs/9/lines": fail(500, "Lines unavailable"),
    "GET /recommendation-runs/9/history": fail(500, "History unavailable"),
    "GET /operations/summary": fail(500, "Summary unavailable"),
    "GET /operations/stock-health": () => null,
    "GET /forecast-runs/4/evaluation": fail(404, "Evaluation not found"),
  });
  renderPage(<PlanSummary />, { path: "/planner/summary?run=9" });

  expect(await screen.findByText(/History unavailable/)).toBeInTheDocument();
  expect((await screen.findAllByText(/Summary unavailable/)).length).toBeGreaterThan(0);
  expect(await screen.findAllByText(/Lines unavailable/)).toHaveLength(2);
  expect((await screen.findAllByText(/Evaluation not found/)).length).toBeGreaterThan(0);
  expect((await screen.findAllByText(/No stock count has been imported/)).length).toBeGreaterThan(0);
});

test("shows not found when the plan belongs to another workspace or does not exist", async () => {
  mockApi({ "GET /recommendation-runs/99": fail(404, "Recommendation run not found") });
  renderPage(<PlanSummary />, { path: "/planner/summary?run=99" });
  expect(await screen.findByRole("alert")).toHaveTextContent("Recommendation run not found");
});

test("explains when no valid run id is given", async () => {
  mockApi({});
  renderPage(<PlanSummary />, { path: "/planner/summary" });
  expect(await screen.findByText("No plan selected")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Go to planner" })).toHaveAttribute("href", "/planner");
});
