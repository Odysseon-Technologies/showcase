import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { FORECAST } from "../test/fixtures";
import { fail, mockApi, renderPage } from "../test/mockApi";
import Forecasts from "./Forecasts";

const SERIES = {
  sku_code: "SKU-001", sku_name: "Copper wire", unit: "unit", location_code: "WH-01", model: "seasonal_naive", status: "ok",
  demand_class: "smooth", reason: "Lowest past error.",
  history: [
    { date: "2026-11-28", quantity: "8", stockout: false, promotion: false },
    { date: "2026-11-30", quantity: "3", stockout: true, promotion: false },
  ],
  forecast: [
    { date: "2026-12-01", point: "10", p10: "7", p90: "14" },
    { date: "2026-12-02", point: "11.5", p10: "8", p90: "15" },
  ],
  interval_note: "Coverage has not been verified.",
};
const ROUTES = {
  "GET /forecast-runs": [FORECAST],
  "GET /forecast-runs/4/series": SERIES,
  "GET /forecast-runs/4/totals": {
    horizon: 28,
    by_location: [{ name: "WH-01", unit: "unit", items: 2, forecast: "120", sold: "100", stockout_days: 3 }],
    by_category: [{ name: null, unit: "kg", items: 1, forecast: "9", sold: "0", stockout_days: 0 }],
  },
  "GET /skus": { total: 2, items: [{ id: 1, code: "SKU-001", name: "Copper wire" }, { id: 2, code: "SKU-002", name: "Tape" }] },
  "GET /locations": { total: 1, items: [{ id: 7, code: "WH-01", name: "Pune" }] },
};

test("shows sales, forecast and interval, and a missing day stays missing", async () => {
  const calls = mockApi(ROUTES);
  renderPage(<Forecasts />);
  expect(await screen.findByText("SKU-001 Copper wire at WH-01")).toBeInTheDocument();
  expect(screen.getByRole("group", { name: "Expected demand (unit)" })).toHaveTextContent("22");
  expect(screen.getByRole("group", { name: "Stockout days" })).toHaveTextContent("1");
  expect(screen.getByText(/Coverage has not been verified/)).toBeInTheDocument();
  const missing = [...document.querySelectorAll(".chart-table tbody tr")].find((row) => row.textContent?.includes("29 Nov"));
  expect(missing).toBeDefined();
  expect(missing?.textContent).not.toMatch(/0$/);
  fireEvent.change(screen.getByLabelText("SKU"), { target: { value: "2" } });
  await waitFor(() => expect(calls.at(-1)?.query).toMatchObject({ sku_id: "2", location_id: "7" }));
});

test("a started run is followed until it finishes", async () => {
  let polls = 0;
  const calls = mockApi({
    ...ROUTES,
    "GET /forecast-runs": () => {
      if (!calls.some((call) => call.route.startsWith("POST"))) return [];
      polls += 1;
      return [polls === 1 ? { ...FORECAST, status: "running", progress: 0.4 } : FORECAST];
    },
    "POST /forecast-runs": { ...FORECAST, status: "queued" },
  });
  renderPage(<Forecasts />);
  fireEvent.click(await screen.findByRole("button", { name: "New forecast" }));
  fireEvent.click(screen.getByRole("button", { name: "Run forecast" }));
  expect(await screen.findByText(/40% done/)).toBeInTheDocument();
  expect(await screen.findByText("SKU-001 Copper wire at WH-01", undefined, { timeout: 4000 })).toBeInTheDocument();
  expect(calls.find((call) => call.route.startsWith("POST"))?.body).toEqual({ horizon: 28, cutoff: null });
});

test("a failed run shows its reason, and a refused start shows why", async () => {
  mockApi({
    ...ROUTES,
    "GET /forecast-runs": [{ ...FORECAST, status: "failed", error: "interrupted by a restart" }],
    "POST /forecast-runs": fail(409, "Import sales history before forecasting"),
  });
  renderPage(<Forecasts />);
  expect(await screen.findByText(/interrupted by a restart/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "New forecast" }));
  fireEvent.click(screen.getByRole("button", { name: "Run forecast" }));
  expect(await screen.findByText("Import sales history before forecasting")).toBeInTheDocument();
});

test("a viewer cannot start a run", async () => {
  mockApi({ ...ROUTES, "GET /forecast-runs": [] });
  renderPage(<Forecasts />, { role: "viewer" });
  expect(await screen.findByText("No forecast yet")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "New forecast" })).not.toBeInTheDocument();
});

test("a link opens one SKU and location, also when the list does not hold the SKU", async () => {
  const calls = mockApi(ROUTES);
  renderPage(<Forecasts />, { path: "/?run=4&sku=812&location=7" });
  expect(await screen.findByText("SKU-001 Copper wire at WH-01")).toBeInTheDocument();
  expect(calls.find((call) => call.route.endsWith("/series"))?.query).toMatchObject({ sku_id: "812", location_id: "7" });
  expect(screen.getByLabelText("SKU")).toHaveValue("812");
});

test("a pair without sales is no failure, and newer sales are pointed out", async () => {
  mockApi({ ...ROUTES, "GET /forecast-runs": [{ ...FORECAST, is_current: false }], "GET /forecast-runs/4/series": fail(404, "This run has no such SKU and location") });
  renderPage(<Forecasts />);
  expect(await screen.findByText("No sales here")).toBeInTheDocument();
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  expect(screen.getByText(/Sales were imported after this forecast was started/)).toBeInTheDocument();
});

test("adds the forecast up by location or category", async () => {
  mockApi(ROUTES);
  renderPage(<Forecasts />);
  const table = await screen.findByRole("region", { name: "Totals by location" });
  expect(within(table).getByText("120 unit")).toBeInTheDocument();
  expect(within(table).getByText("+20%")).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("Add up by"), { target: { value: "by_category" } });
  expect(screen.getByText("Without a category")).toBeInTheDocument();
  expect(screen.getByText("Not known")).toBeInTheDocument();
});
