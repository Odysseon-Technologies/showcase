import { fireEvent, screen, waitFor } from "@testing-library/react";
import { expect, test } from "vitest";

import { fail, mockApi, renderPage } from "../test/mockApi";
import Overview from "./Overview";

const SUMMARY = {
  has_data: true, as_of: "2026-12-02", location_code: null,
  inventory: { value: "125000.50", currency: "INR", counted_on: "2026-11-30", age_days: 2, is_stale: false, pairs: 120, pairs_without_price: 3, stale_pairs: 0 },
  plan: {
    run_id: 9, status: "draft", revision: 1, planning_date: "2026-12-01", is_current: true, at_risk_skus: 17, order_lines: 42, other_currency_lines: 0,
    total_cost: "88000.00", currency: "INR", withheld: { no_supplier: 3 },
  },
  forecast: { run_id: 4, cutoff: "2026-11-30", horizon: 28, age_days: 2, is_stale: false, is_current: true },
  imports: [
    { batch_id: 1, kind: "sales", filename: "sales.csv", status: "committed", rows_total: 100, rows_valid: 98, rows_rejected: 2, created_at: "2026-12-01T08:00:00Z" },
  ],
  stale_after_days: 2, forecast_stale_after_days: 7,
};
const LOCATIONS = { items: [{ id: 7, code: "WH-01", name: "Pune" }] };

test("shows figures with their source and the next step", async () => {
  const calls = mockApi({ "GET /operations/summary": SUMMARY, "GET /locations": LOCATIONS });
  renderPage(<Overview />);
  expect(await screen.findByRole("group", { name: "Usable stock value" })).toHaveTextContent(/1,25,000\.50.*3 of 120 stock positions have no price/);
  expect(screen.getByRole("group", { name: "SKUs at risk of shortage" })).toHaveTextContent("17");
  expect(screen.getByText("no supplier")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Review plan" })).toHaveAttribute("href", "/approvals?plan=9");
  fireEvent.change(screen.getByLabelText("Location"), { target: { value: "7" } });
  await waitFor(() => expect(calls.at(-1)).toMatchObject({ route: "GET /operations/summary", query: { location_id: "7" } }));
});

test("missing records read as N/A, never as zero, and say what to do", async () => {
  mockApi({ "GET /operations/summary": { ...SUMMARY, inventory: null, plan: null, forecast: null }, "GET /locations": LOCATIONS });
  renderPage(<Overview />);
  for (const name of ["Usable stock value", "SKUs at risk of shortage", "Planned order cost", "Forecast age"])
    expect(await screen.findByRole("group", { name })).toHaveTextContent("N/A");
  expect(screen.getByRole("link", { name: "Run a forecast" })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Import stock" })).toBeInTheDocument();
});

test("an empty workspace points to the import page", async () => {
  mockApi({ "GET /operations/summary": { ...SUMMARY, has_data: false }, "GET /locations": { items: [] } });
  renderPage(<Overview />);
  expect(await screen.findByRole("link", { name: "Import data" })).toHaveAttribute("href", "/import");
});

test("a failed load can be tried again", async () => {
  let healthy = false;
  mockApi({ "GET /operations/summary": () => (healthy ? SUMMARY : fail(500, "Database is away")), "GET /locations": LOCATIONS });
  renderPage(<Overview />);
  expect(await screen.findByText("Database is away")).toBeInTheDocument();
  healthy = true;
  fireEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByText("Next steps")).toBeInTheDocument();
});

test("newer sales ask for a new forecast before a new plan", async () => {
  const old = { ...SUMMARY, forecast: { ...SUMMARY.forecast, is_current: false }, plan: { ...SUMMARY.plan, is_current: false } };
  mockApi({ "GET /operations/summary": old, "GET /locations": LOCATIONS });
  renderPage(<Overview />);
  await screen.findByText("Sales were imported after the latest forecast was started.");
  expect(screen.getAllByRole("link").map((link) => link.textContent)).toEqual(expect.arrayContaining(["Run a new forecast", "Make a new plan"]));
});

test("old stock counts and orders in other currencies are not hidden behind a newer count", async () => {
  mockApi({
    "GET /operations/summary": { ...SUMMARY, inventory: { ...SUMMARY.inventory, stale_pairs: 40 }, plan: { ...SUMMARY.plan, other_currency_lines: 5 } },
    "GET /locations": LOCATIONS,
  });
  renderPage(<Overview />);
  expect(await screen.findByText("Stock counts too old to order from: 40 of 120.")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "See stock" })).toHaveAttribute("href", "/inventory");
  expect(screen.getByRole("group", { name: "Planned order cost" })).toHaveTextContent("5 in another currency are not in this cost");
});

test("the route shows how far the way to an approved plan has come", async () => {
  mockApi({ "GET /operations/summary": SUMMARY, "GET /locations": LOCATIONS });
  renderPage(<Overview />);
  const route = await screen.findByRole("list", { name: "From stock count to approved plan" });
  expect([...route.children].map((stop) => stop.textContent)).toEqual(["Stock countFresh", "ForecastUp to date", "PlanUp to date", "ApprovalWaiting"]);
  expect(route.querySelector("[aria-current=step]")).toHaveTextContent("Approval");
});
