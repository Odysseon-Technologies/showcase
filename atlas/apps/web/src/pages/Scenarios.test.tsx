import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { fail, mockApi, renderPage } from "../test/mockApi";
import Scenarios from "./Scenarios";

const policy = (key: string, label: string, fill_rate: number) => ({
  key, label, requested_units: 100, fill_rate, stockout_days: 2, shortage_units: 5, avg_inventory_units: 41.5, avg_inventory_value: "83.00",
  orders_placed: 3, order_cost: "190.00",
  daily: [
    { date: "2026-11-29", demand: 5, arrivals: 0, ordered: 10, closing: 20, shortage_units: 0 },
    { date: "2026-11-30", demand: 5, arrivals: 0, ordered: 0, closing: 15, shortage_units: 0 },
  ],
});
const RESULT = {
  sku_code: "SKU-001", sku_name: "Copper wire", unit: "unit", location_code: "WH-01", currency: "INR", first_day: "2026-11-29",
  last_day: "2026-11-30", model: "moving_average", start_on_hand: 25, lead_time_days: 5, review_interval_days: 7, pack_qty: 5, moq: 10,
  reorder_point: 25, reorder_qty: 80, stockout_days_in_data: 0, assumptions: ["This replays the past. It is not a prediction of savings."],
  policies: [policy("fixed", "Fixed reorder point", 0.95), policy("forecast", "Forecast order-up-to", 0.991)],
};
const ROUTES = {
  "GET /skus": { items: [{ id: 1, code: "SKU-001", name: "Copper wire" }] },
  "GET /locations": { items: [{ id: 7, code: "WH-01", name: "Pune" }] },
};

test("sends the inputs and shows both policies side by side with the assumptions", async () => {
  const calls = mockApi({ ...ROUTES, "POST /simulations": RESULT });
  renderPage(<Scenarios />);
  fireEvent.change(await screen.findByLabelText(/Extra supplier delay/), { target: { value: "4" } });
  fireEvent.click(screen.getByRole("button", { name: "Compare policies" }));
  const row = (await screen.findByText("Demand met")).closest("tr")!;
  expect(within(row).getByText("95%")).toBeInTheDocument();
  expect(within(row).getByText("99.1%")).toBeInTheDocument();
  expect(screen.getByText(/not a prediction of savings/)).toBeInTheDocument();
  expect(calls.at(-1)?.body).toEqual({
    sku_id: 1, location_id: 7, holdout_days: 28, demand_uplift_pct: 0, supplier_delay_days: 4, safety_days: 3, start_on_hand: null,
  });
});

test("a refusal shows its reason and no result", async () => {
  mockApi({ ...ROUTES, "POST /simulations": fail(422, "3 of the last 28 days have no sales record.") });
  renderPage(<Scenarios />);
  fireEvent.click(await screen.findByRole("button", { name: "Compare policies" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("no sales record");
  expect(screen.queryByText("Demand met")).not.toBeInTheDocument();
});

test("a viewer is told the role cannot run it", async () => {
  mockApi(ROUTES);
  renderPage(<Scenarios />, { role: "viewer" });
  expect(await screen.findByText("Your role cannot run simulations")).toBeInTheDocument();
});

test("a large workspace can search its SKUs without losing the form", async () => {
  const calls = mockApi({
    ...ROUTES,
    "GET /skus": ({ query }: { query: Record<string, string> }) =>
      query.q?.startsWith("nothing") ? { total: 0, items: [] } : query.q ? { total: 1, items: [{ id: 900, code: "SKU-900", name: "Tape" }] } : { total: 900, items: [{ id: 1, code: "SKU-001", name: "Copper wire" }] },
    "POST /simulations": RESULT,
  });
  renderPage(<Scenarios />);
  fireEvent.change(await screen.findByLabelText(/Extra supplier delay/), { target: { value: "4" } });
  fireEvent.change(screen.getByLabelText("Find a SKU"), { target: { value: "900" } });
  await screen.findByRole("option", { name: /SKU-900/ });
  fireEvent.change(screen.getByLabelText("Find a SKU"), { target: { value: "nothing like it" } });
  await waitFor(() => expect(screen.queryByRole("option", { name: /SKU/ })).toBeNull());
  fireEvent.change(screen.getByLabelText("Find a SKU"), { target: { value: "" } });
  expect(screen.getByLabelText("Find a SKU")).toBeInTheDocument(); // also while the full list loads again
  await screen.findByRole("option", { name: /SKU-001/ });
  fireEvent.change(screen.getByLabelText("Find a SKU"), { target: { value: "900" } });
  await screen.findByRole("option", { name: /SKU-900/ });
  fireEvent.click(screen.getByRole("button", { name: "Compare policies" }));
  await screen.findByText("Demand met");
  expect(calls.at(-1)?.body).toMatchObject({ sku_id: 900, supplier_delay_days: 4 });
});
