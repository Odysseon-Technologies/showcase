import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { fail, mockApi, renderPage } from "../test/mockApi";
import Inventory from "./Inventory";

const ROW = {
  sku_id: 1, sku_code: "SKU-001", sku_name: "Copper wire", unit: "unit", location_id: 7, location_code: "WH-01",
  on_hand: 1240, reserved: 40, unusable: 0, usable: 1200, open_inbound_qty: 96, overdue_inbound_qty: 12, next_arrival: "2026-12-05",
  snapshot_date: "2026-11-26", snapshot_age_days: 4, is_stale: true,
};
const PAGE = { as_of: "2026-11-30", total: 120, stale_total: 1, stale_after_days: 2, items: [ROW] };
const LOCATIONS = { total: 1, items: [{ id: 7, code: "WH-01", name: "Pune" }] };

test("shows the stock position with its date and a stale warning", async () => {
  mockApi({ "GET /inventory": PAGE, "GET /locations": LOCATIONS });
  renderPage(<Inventory />);
  const table = within(await screen.findByRole("region", { name: "Stock by SKU and location" }));
  expect(table.getByText("1,240")).toBeInTheDocument();
  expect(table.getByText("4 days old")).toBeInTheDocument();
  expect(screen.getByText(/latest count on or before 30 Nov 2026/i)).toBeInTheDocument();
  expect(screen.getByText(/the planner will not order from them/i)).toBeInTheDocument();
});

test("filters and pages are sent to the API, and a new filter returns to the first page", async () => {
  const calls = mockApi({ "GET /inventory": PAGE, "GET /locations": LOCATIONS });
  renderPage(<Inventory />);
  fireEvent.click(await screen.findByRole("button", { name: "Next" }));
  await waitFor(() => expect(calls.at(-1)?.query).toMatchObject({ offset: "50" }));
  fireEvent.change(await screen.findByLabelText("Location"), { target: { value: "7" } });
  await waitFor(() => expect(calls.at(-1)?.query).toMatchObject({ offset: "0", location_id: "7" }));
  fireEvent.change(screen.getByLabelText("Search SKU or name"), { target: { value: " wire " } });
  await waitFor(() => expect(calls.at(-1)?.query).toMatchObject({ q: "wire" }));
});

test("an empty workspace points to the import page", async () => {
  mockApi({ "GET /inventory": { ...PAGE, as_of: null, total: 0, stale_total: 0, items: [] }, "GET /locations": LOCATIONS });
  renderPage(<Inventory />);
  expect(await screen.findByRole("link", { name: "Import stock" })).toHaveAttribute("href", "/import");
});

test.each([
  [403, /you do not have access/i],
  [500, /database is away/i],
])("an HTTP %i answer is explained", async (status, text) => {
  mockApi({ "GET /inventory": fail(status, "Database is away"), "GET /locations": LOCATIONS });
  renderPage(<Inventory />);
  expect(await screen.findByText(text)).toBeInTheDocument();
});
