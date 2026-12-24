import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { FORECAST, PLAN } from "../test/fixtures";
import { fail, mockApi, renderPage } from "../test/mockApi";
import Planner from "./Planner";

const LINE = {
  id: 70, sku_code: "SKU-001", sku_name: "Copper wire", unit: "unit", location_code: "WH-01", supplier_code: "SUP", status: "order",
  suggested_qty: 24, order_qty: 24, unit_cost: "28.00", cost: "672.00", currency: "INR", position: 10, target_stock: "32.5",
  need_units: 23, qty_before_budget: 24, pack_qty: 6, moq: 12, lead_time_days: 5, days_of_cover: "2.4",
  expected_shortage_date: "2026-12-03", confidence: "normal", flags: ["late_inbound"], reasons: ["Rounded up to full packs of 6."],
  override_reason: null, moves_in: [], moves_out: [],
};
const WITHHELD = {
  ...LINE, id: 71, sku_code: "SKU-002", status: "withheld", order_qty: 0, unit_cost: null, cost: null, expected_shortage_date: null,
  flags: ["no_supplier"], reasons: ["No supplier."],
};
const PROJECTION = {
  run_id: 9,
  line_id: 70,
  planning_date: "2026-12-01",
  forecast_end: "2026-12-05",
  start_available: 10,
  order_qty: 24,
  lead_time_days: 3,
  order_arrival_date: "2026-12-04",
  first_shortage_date: "2026-12-03",
  days: [
    { date: "2026-12-01", demand: "5", inbound: 0, stock_without_order: 5, stock_with_order: 5 },
    { date: "2026-12-02", demand: "5", inbound: 0, stock_without_order: 0, stock_with_order: 0 },
    { date: "2026-12-03", demand: "5", inbound: 0, stock_without_order: 0, stock_with_order: 0 },
    { date: "2026-12-04", demand: "5", inbound: 0, stock_without_order: 0, stock_with_order: 19 },
    { date: "2026-12-05", demand: "5", inbound: 0, stock_without_order: 0, stock_with_order: 14 },
  ],
};

const ROUTES = {
  "GET /recommendation-runs": [PLAN],
  "GET /recommendation-runs/9/lines": [LINE, WITHHELD],
  "GET /recommendation-runs/9/lines/70/projection": PROJECTION,
  "GET /forecast-runs": [FORECAST],
};

test("shows the plan's cost and lines, and filters them", async () => {
  mockApi(ROUTES);
  renderPage(<Planner />);
  const table = await screen.findByRole("region", { name: "Plan lines" });
  expect(within(table).getByText("03 Dec 2026")).toBeInTheDocument();
  expect(within(screen.getByRole("group", { name: "Order cost" })).getByText(/672\.00/)).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("Show"), { target: { value: "withheld" } });
  expect(screen.queryByRole("button", { name: "SKU-001" })).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "SKU-002" })).toBeInTheDocument();
});

test("a planner changes a quantity with a reason and lands on the plan that holds the change", async () => {
  const revised = { ...PLAN, id: 10, revision: 2 };
  let plans = [{ ...PLAN, status: "approved" }] as (typeof PLAN)[];
  const calls = mockApi({
    ...ROUTES,
    "GET /recommendation-runs": () => plans,
    "GET /recommendation-runs/10/lines": [{ ...LINE, order_qty: 30 }],
    "POST /recommendation-lines/70/override": () => {
      plans = [revised, ...plans];
      return { run: revised, line: LINE };
    },
  });
  renderPage(<Planner />);
  fireEvent.click(await screen.findByRole("button", { name: "SKU-001" }));
  const dialog = within(screen.getByRole("dialog"));
  expect(dialog.getByText("Rounded up to full packs of 6.")).toBeInTheDocument();
  expect(dialog.getByText(/opens a new draft revision/)).toBeInTheDocument();
  fireEvent.change(dialog.getByLabelText(/Order quantity/), { target: { value: "30" } });
  fireEvent.change(dialog.getByLabelText(/^Reason/), { target: { value: "Festival order" } });
  fireEvent.click(dialog.getByRole("button", { name: "Save change" }));
  await waitFor(() => expect(screen.getByLabelText("Plan")).toHaveValue("10"));
  expect(calls.find((call) => call.route.startsWith("POST"))?.body).toEqual({ order_qty: 30, reason: "Festival order" });
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

test("a refused change stays open and says why", async () => {
  mockApi({ ...ROUTES, "POST /recommendation-lines/70/override": fail(422, "The supplier's minimum order is 12") });
  renderPage(<Planner />);
  fireEvent.click(await screen.findByRole("button", { name: "SKU-001" }));
  fireEvent.change(screen.getByLabelText(/^Reason/), { target: { value: "Try less" } });
  fireEvent.click(screen.getByRole("button", { name: "Save change" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("minimum order is 12");
});

test("creates a scenario and its plan, leaving empty limits unset", async () => {
  const calls = mockApi({
    ...ROUTES,
    "GET /recommendation-runs": [],
    "POST /scenarios": { id: 3 },
    "POST /scenarios/3/recommendation-runs": PLAN,
  });
  renderPage(<Planner />);
  fireEvent.click(await screen.findByRole("button", { name: "New plan" }));
  fireEvent.change(screen.getByLabelText("Name"), { target: { value: "December" } });
  fireEvent.click(screen.getByRole("button", { name: "Create plan" }));
  await waitFor(() => expect(calls.some((call) => call.route === "POST /scenarios/3/recommendation-runs")).toBe(true));
  expect(calls.find((call) => call.route === "POST /scenarios")?.body).toEqual({ name: "December", forecast_run_id: 4, params: PLAN.params });
});

test("a viewer sees the evidence but no way to change it", async () => {
  mockApi(ROUTES);
  renderPage(<Planner />, { role: "viewer" });
  fireEvent.click(await screen.findByRole("button", { name: "SKU-001" }));
  expect(screen.getByText("Why this quantity")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /save change|new plan/i })).not.toBeInTheDocument();
});

test("without a finished forecast it points to the forecasts page", async () => {
  mockApi({ ...ROUTES, "GET /recommendation-runs": [], "GET /forecast-runs": [{ ...FORECAST, status: "running" }] });
  renderPage(<Planner />);
  expect(await screen.findByRole("link", { name: "Go to forecasts" })).toHaveAttribute("href", "/forecasts");
});

const CURVE = {
  currency: "INR", needed_units: 100, urgent_units: 40, full_cost: "1000.00",
  points: Array.from({ length: 10 }, (_, i) => ({
    budget: `${(i + 1) * 100}.00`, cost: `${(i + 1) * 100 - 5}.00`, covered_units: (i + 1) * 10, covered_urgent_units: Math.min(40, (i + 1) * 8), exact: true,
  })),
};

test("compares budgets only when asked, and makes a plan with the chosen one", async () => {
  const made = { ...PLAN, id: 10 };
  let plans = [PLAN];
  const calls = mockApi({
    ...ROUTES,
    "GET /recommendation-runs": () => plans,
    "GET /recommendation-runs/9/budget-curve": CURVE,
    "GET /recommendation-runs/10/lines": [LINE],
    "POST /scenarios": { id: 5 },
    "POST /scenarios/5/recommendation-runs": () => {
      plans = [made, PLAN];
      return made;
    },
  });
  renderPage(<Planner />);
  const open = await screen.findByRole("button", { name: "Compare budgets" });
  expect(calls.some((call) => call.route.endsWith("budget-curve"))).toBe(false);
  fireEvent.click(open);
  const slider = await screen.findByRole("slider", { name: "Budget" });
  expect(screen.getByText(/the plan covers/)).toHaveTextContent(/500\.00 the plan covers 50% of the needed units and 100% of the units/);
  fireEvent.change(slider, { target: { value: "2" } });
  expect(screen.getByText(/the plan covers/)).toHaveTextContent(/300\.00 the plan covers 30% .* 60%.*cost INR.295\.00/);
  fireEvent.click(screen.getByRole("button", { name: /Make a plan with/ }));
  await waitFor(() => expect(screen.getByLabelText("Plan")).toHaveValue("10"));
  expect(calls.find((call) => call.route === "POST /scenarios")?.body).toMatchObject({
    forecast_run_id: PLAN.forecast_run_id, params: { ...PLAN.params, budget: "300.00" },
  });
});

test("a viewer can compare budgets but not make a plan, and a refusal is explained", async () => {
  mockApi({ ...ROUTES, "GET /recommendation-runs/9/budget-curve": fail(409, "Some orders are priced in another currency.") });
  renderPage(<Planner />, { role: "viewer" });
  fireEvent.click(await screen.findByRole("button", { name: "Compare budgets" }));
  expect(await screen.findByText(/another currency/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /Make a plan with/ })).toBeNull();
});

test("a failed forecast list is explained instead of leaving the page blank", async () => {
  mockApi({ ...ROUTES, "GET /recommendation-runs": [], "GET /forecast-runs": fail(500, "Database is away") });
  renderPage(<Planner />);
  expect(await screen.findByText("Database is away")).toBeInTheDocument();
});

test("loads daily stock projection only when the line dialog is open and marks the first shortage day", async () => {
  const calls = mockApi(ROUTES);
  renderPage(<Planner />);
  await screen.findByRole("region", { name: "Plan lines" });
  expect(calls.some((call) => call.route.endsWith("/projection"))).toBe(false);

  fireEvent.click(screen.getByRole("button", { name: "SKU-001" }));
  const dialog = within(screen.getByRole("dialog"));
  expect(await dialog.findByText("Projected stock")).toBeInTheDocument();
  expect(dialog.getAllByText("With order").length).toBeGreaterThan(0); // legend and table
  expect(dialog.getAllByText("Without order").length).toBeGreaterThan(0);
  expect(dialog.getByText("Without an order, demand cannot be met from 03 Dec 2026.")).toBeInTheDocument();
  expect(calls.filter((call) => call.route === "GET /recommendation-runs/9/lines/70/projection")).toHaveLength(1);
});

test("shows loading and error states for the line projection, and handles no shortage", async () => {
  mockApi({
    ...ROUTES,
    "GET /recommendation-runs/9/lines/70/projection": () => new Promise(() => {}),
  });
  renderPage(<Planner />);
  fireEvent.click(await screen.findByRole("button", { name: "SKU-001" }));
  expect(within(screen.getByRole("dialog")).getByText("Loading…")).toBeInTheDocument();
  fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Close" }));

  mockApi({
    ...ROUTES,
    "GET /recommendation-runs/9/lines/70/projection": fail(409, "New data was imported after this plan was made, so daily stock cannot be projected from it."),
  });
  fireEvent.click(screen.getByRole("button", { name: "SKU-001" }));
  expect(await within(screen.getByRole("dialog")).findByRole("alert")).toHaveTextContent(/New data was imported after this plan was made/);
  fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Close" }));

  mockApi({
    ...ROUTES,
    "GET /recommendation-runs/9/lines/70/projection": { ...PROJECTION, first_shortage_date: null },
  });
  fireEvent.click(screen.getByRole("button", { name: "SKU-001" }));
  expect(await within(screen.getByRole("dialog")).findByText("Without an order, stock does not run out through 05 Dec 2026.")).toBeInTheDocument();
});

test("links to the printable summary for the selected plan", async () => {
  mockApi(ROUTES);
  renderPage(<Planner />);
  expect(await screen.findByRole("link", { name: "Summary to print" })).toHaveAttribute("href", "/planner/summary?run=9");
});

test("explains why the chart shows a shortage that the plan does not", async () => {
  mockApi({
    ...ROUTES,
    "GET /recommendation-runs/9/lines": [{ ...LINE, expected_shortage_date: null }],
    "GET /recommendation-runs/9/lines/70/projection": { ...PROJECTION, protection_end: "2026-12-02" },
  });
  renderPage(<Planner />);
  fireEvent.click(await screen.findByRole("button", { name: "SKU-001" }));
  expect(await screen.findByText(/The plan looks until 02 Dec 2026.*expects no shortage until then/)).toBeInTheDocument();
});

test("warns before a quantity is entered on a withheld line", async () => {
  mockApi({ ...ROUTES, "GET /recommendation-runs/9/lines": [{ ...WITHHELD, unit_cost: "28.00" }] });
  renderPage(<Planner />);
  fireEvent.click(await screen.findByRole("button", { name: "SKU-002" }));
  expect(screen.getByText(/ATLAS suggests no quantity here/)).toBeInTheDocument();
});

test("older plans are loaded on request, and the list stays while they load", async () => {
  const many = Array.from({ length: 20 }, (_, i) => ({ ...PLAN, id: 50 - i }));
  const calls = mockApi({
    ...ROUTES,
    "GET /recommendation-runs": ({ query }: { query: Record<string, string> }) => (query.limit === "20" ? many : [...many, PLAN]),
    "GET /recommendation-runs/50/lines": [LINE],
  });
  renderPage(<Planner />);
  fireEvent.click(await screen.findByRole("button", { name: "Show older" }));
  expect(screen.getByLabelText("Plan")).toHaveValue("50");
  await waitFor(() => expect(screen.getByLabelText("Plan").querySelectorAll("option")).toHaveLength(21));
  expect(screen.queryByRole("button", { name: "Show older" })).toBeNull();
  expect(calls.filter((call) => call.route === "GET /recommendation-runs/50/lines")).toHaveLength(1);
});

test("planned stock moves are listed with both ends and their day, and only in a plan made with them", async () => {
  const moved = { ...LINE, moves_in: [{ location_code: "WH-02", units: 15 }] };
  mockApi({ ...ROUTES, "GET /recommendation-runs": [{ ...PLAN, params: { ...PLAN.params, move_days: 2 } }], "GET /recommendation-runs/9/lines": [moved] });
  renderPage(<Planner />);
  const table = await screen.findByRole("region", { name: "Moves in this plan" });
  expect(within(table).getByText("WH-02")).toBeInTheDocument();
  expect(within(table).getByText("15 unit")).toBeInTheDocument();
  expect(screen.getByText(/1 move to arrive by 03 Dec 2026/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "SKU-001" }));
  expect(within(screen.getByRole("dialog")).getByText(/does not change or cancel them/)).toBeInTheDocument();
});

test("a plan without stock moves does not mention them", async () => {
  mockApi(ROUTES);
  renderPage(<Planner />);
  await screen.findByRole("region", { name: "Plan lines" });
  expect(screen.queryByText("Stock moves")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "SKU-001" }));
  expect(screen.queryByText(/does not change or cancel them/)).not.toBeInTheDocument();
});
