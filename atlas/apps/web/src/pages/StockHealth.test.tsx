import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { fail, mockApi, renderPage } from "../test/mockApi";
import StockHealth from "./StockHealth";

const LINE = { sku_code: "SKU-2", sku_name: "Copper wire", unit: "unit", location_code: "WH-01", units: 10, value: "100.00" };
const REPORT = {
  as_of: "2026-07-01", sales_from: "2026-04-02", sales_to: "2026-06-30", older_sales: [{ location_code: "WH-9", sales_to: "2026-05-01" }], days: 90, max_cover_days: 180, currency: "INR", positions: 4, not_judged: 1,
  unsold: {
    value: "100.00", total: 70, without_price: 1,
    items: [{ ...LINE, last_sale: null, days_of_cover: null }, { ...LINE, sku_code: "SKU-3", value: null, last_sale: "2026-01-05", days_of_cover: null }],
  },
  excess: { value: "0", total: 0, without_price: 0, items: [] },
  late_orders: { value: "40.00", total: 1, without_price: 0, items: [{ ...LINE, po_number: "PO-1", line_number: 2, expected_arrival: "2026-06-21", days_late: 10 }] },
  stockouts: { days: 9, recorded_days: 180, total: 1, items: [{ sku_code: "SKU-1", sku_name: "Bolt", location_code: "WH-01", stockout_days: 9, recorded_days: 90 }] },
  suppliers: {
    total: 1, skus_without_price: 0, only_source_share: 0.357,
    items: [{ supplier_code: "B", supplier_name: "Beta", skus: 2, only_source_skus: 1, share: 1, only_source_share: 0.357 }],
  },
};
const LOCATIONS = { items: [{ id: 7, code: "WH-01", name: "Pune" }] };

test("shows each finding with its period, and what is not known", async () => {
  mockApi({ "GET /operations/stock-health": REPORT, "GET /locations": LOCATIONS });
  renderPage(<StockHealth />);
  expect(await screen.findByRole("group", { name: "Stock without a sale" })).toHaveTextContent(/100\.00.*70 positions\. 1 without a price/);
  expect(screen.getByRole("group", { name: "Share of days without stock" })).toHaveTextContent(/5%.*9 of 180 recorded days/);
  expect(screen.getByRole("group", { name: "Sold goods with only one supplier" })).toHaveTextContent("35.7%");
  expect(screen.getByText(/Sales from 02 Apr 2026 to 30 Jun 2026/)).toBeInTheDocument();
  expect(screen.getByText(/1 of 4 stock positions are not judged/)).toBeInTheDocument();
  const unsold = within(screen.getAllByRole("region", { name: "Stock without a sale" })[0]);
  expect(unsold.getByText("None recorded")).toBeInTheDocument();
  expect(unsold.getByText("N/A")).toBeInTheDocument(); // no price is not zero
  expect(screen.getByText(/largest 2 of 70 lines/)).toBeInTheDocument();
  expect(screen.queryByText("More stock than needed")).toBeNull();
  expect(screen.getByText(/WH-9 on 01 May 2026/)).toBeInTheDocument();
});

test("the filters are sent to the API", async () => {
  const calls = mockApi({ "GET /operations/stock-health": REPORT, "GET /locations": LOCATIONS });
  renderPage(<StockHealth />);
  await screen.findByRole("option", { name: "WH-01 · Pune" });
  fireEvent.change(screen.getByLabelText("Location"), { target: { value: "7" } });
  fireEvent.change(screen.getByLabelText("Sales period"), { target: { value: "60" } });
  fireEvent.change(screen.getByLabelText("Enough stock for"), { target: { value: "60" } });
  await waitFor(() => expect(calls.at(-1)?.query).toEqual({ location_id: "7", days: "60", max_cover_days: "60" }));
});

test("without a stock count it points to the import page", async () => {
  mockApi({ "GET /operations/stock-health": () => null, "GET /locations": LOCATIONS });
  renderPage(<StockHealth />);
  expect(await screen.findByRole("link", { name: "Import data" })).toHaveAttribute("href", "/import");
});

test("a failed load is explained", async () => {
  mockApi({ "GET /operations/stock-health": fail(500, "Database is away"), "GET /locations": LOCATIONS });
  renderPage(<StockHealth />);
  expect(await screen.findByText("Database is away")).toBeInTheDocument();
});

test("without sales nothing is shown as zero", async () => {
  const empty = { value: "0", total: 0, without_price: 0, items: [] };
  mockApi({
    "GET /operations/stock-health": {
      ...REPORT, sales_from: null, sales_to: null, not_judged: 4, unsold: empty, stockouts: { days: 0, recorded_days: 0, total: 0, items: [] },
      suppliers: { total: 0, skus_without_price: 0, only_source_share: null, items: [] },
    },
    "GET /locations": LOCATIONS,
  });
  renderPage(<StockHealth />);
  for (const name of ["Stock without a sale", "Stock above 180 days of sales", "Share of days without stock", "Sold goods with only one supplier"])
    expect(await screen.findByRole("group", { name })).toHaveTextContent("N/A");
  expect(screen.getByText(/the stock cannot be judged/)).toBeInTheDocument();
});
