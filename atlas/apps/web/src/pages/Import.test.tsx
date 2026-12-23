import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { fail, mockApi, renderPage } from "../test/mockApi";
import Import from "./Import";

const BATCH = {
  id: 5, kind: "sales", filename: "sales.csv", status: "validated", rows_total: 100, rows_valid: 98, rows_rejected: 2, warnings: ["Only the first sheet was read"], missing_days: 0,
  created_at: "2026-12-01T08:00:00Z",
};
const ERRORS = [
  { row: 0, column: null, code: "x", message: "The file has a blank line at the end" },
  { row: 14, column: "quantity_sold", code: "negative", message: "Must not be negative" },
];

const MATCHES = { matches: true, headers: [], columns: [] };

function chooseFile() {
  fireEvent.change(screen.getByLabelText("Data"), { target: { value: "sales" } });
  fireEvent.change(screen.getByLabelText(/CSV or XLSX file/), { target: { files: [new File(["a"], "sales.csv")] } });
  fireEvent.submit(screen.getByRole("button", { name: "Check file" }).closest("form")!);
}

test("a file is checked first and written only after confirmation", async () => {
  let batch = BATCH;
  const calls = mockApi({
    "GET /imports": () => [batch],
    "POST /imports/columns": MATCHES,
    "POST /imports": BATCH,
    "GET /imports/5/validation": () => ({ batch, total: 2, items: ERRORS }),
    "POST /imports/5/commit": () => (batch = { ...BATCH, status: "committed" }),
  });
  renderPage(<Import />);
  await screen.findByRole("region", { name: "Latest imports" });
  chooseFile();
  const problems = within(await screen.findByRole("region", { name: "Problems by row" }));
  expect(problems.getByText("Must not be negative")).toBeInTheDocument();
  expect(problems.getByText("14")).toBeInTheDocument();
  expect(screen.getByText("Only the first sheet was read")).toBeInTheDocument();
  expect((calls.find((call) => call.route === "POST /imports")?.body as FormData).get("kind")).toBe("sales");
  expect(calls.some((call) => call.route.endsWith("/commit"))).toBe(false);

  fireEvent.click(screen.getByRole("button", { name: "Import 98 rows" }));
  await waitFor(() => expect(screen.queryByRole("button", { name: "Import 98 rows" })).not.toBeInTheDocument());
  expect(screen.getAllByText("Imported").length).toBeGreaterThan(0);
});

test("a refused file explains why", async () => {
  mockApi({ "GET /imports": [], "POST /imports/columns": fail(415, "Upload a .csv or .xlsx file") });
  renderPage(<Import />);
  expect(await screen.findByText("Nothing imported yet")).toBeInTheDocument();
  chooseFile();
  expect(await screen.findByRole("alert")).toHaveTextContent("Upload a .csv or .xlsx file");
});

test("a file without valid rows cannot be imported", async () => {
  const refused = { ...BATCH, status: "rejected", rows_valid: 0, rows_rejected: 100 };
  mockApi({ "GET /imports": [refused], "GET /imports/5/validation": { batch: refused, total: 2, items: ERRORS } });
  renderPage(<Import />);
  fireEvent.click(await screen.findByRole("button", { name: "sales.csv" }));
  await screen.findByRole("region", { name: "Problems by row" });
  expect(screen.queryByRole("button", { name: /^Import/ })).not.toBeInTheDocument();
});

test("a viewer sees past imports without the upload form", async () => {
  mockApi({ "GET /imports": [BATCH], "GET /imports/5/validation": { batch: BATCH, total: 0, items: [] } });
  renderPage(<Import />, { role: "viewer" });
  fireEvent.click(await screen.findByRole("button", { name: "sales.csv" }));
  expect(await screen.findByText("Valid rows")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /check file|^import/i })).not.toBeInTheDocument();
});

test("other column names are matched by the person before the file is checked", async () => {
  const calls = mockApi({
    "GET /imports": [],
    "POST /imports/columns": {
      matches: false,
      headers: ["Item Code", "Units", "Note"],
      columns: [
        { name: "sku_code", required: true, suggestion: "Item Code" },
        { name: "quantity_sold", required: true, suggestion: null },
        { name: "unusable", required: false, suggestion: null },
      ],
    },
    "POST /imports": BATCH,
    "GET /imports/5/validation": { batch: BATCH, total: 0, items: [] },
  });
  renderPage(<Import />);
  await screen.findByText("Nothing imported yet");
  chooseFile();
  const confirm = await screen.findByRole("button", { name: "Use these columns" });
  expect(screen.getByLabelText("sku_code")).toHaveValue("Item Code");
  expect(screen.getByText("Still to choose: quantity_sold.")).toBeInTheDocument();
  expect(confirm).toBeDisabled();
  fireEvent.change(screen.getByLabelText("quantity_sold"), { target: { value: "Item Code" } });
  expect(screen.getByText('"Item Code" is chosen twice.')).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("quantity_sold"), { target: { value: "Units" } });
  expect(calls.some((call) => call.route === "POST /imports")).toBe(false);
  fireEvent.click(confirm);
  expect(await screen.findByText("Valid rows")).toBeInTheDocument();
  const sent = calls.find((call) => call.route === "POST /imports")?.body as FormData;
  expect(JSON.parse(String(sent.get("mapping")))).toEqual({ sku_code: "Item Code", quantity_sold: "Units" });
  expect(screen.queryByText("Match the columns")).not.toBeInTheDocument();
});

test("a failed load of older imports is shown and the list stays", async () => {
  const many = Array.from({ length: 20 }, (_, i) => ({ ...BATCH, id: 100 - i, filename: `sales-${i}.csv` }));
  mockApi({ "GET /imports": ({ query }: { query: Record<string, string> }) => (query.limit === "20" ? many : fail(500, "Database is away")) });
  renderPage(<Import />);
  fireEvent.click(await screen.findByRole("button", { name: "Show older" }));
  expect(await screen.findByText("Database is away")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "sales-0.csv" })).toBeInTheDocument();
});

test("days without a row must be explained before a sales file is imported", async () => {
  let batch = { ...BATCH, missing_days: 1200 };
  const calls = mockApi({
    "GET /imports": () => [batch],
    "GET /imports/5/validation": () => ({ batch, total: 0, items: [] }),
    "POST /imports/5/commit": () => (batch = { ...batch, status: "committed", missing_days: 0 }),
  });
  renderPage(<Import />);
  fireEvent.click(await screen.findByRole("button", { name: "sales.csv" }));
  const question = within(await screen.findByRole("group", { name: /About 1,200 days have no row/ }));
  for (const answer of question.getAllByRole("radio")) expect(answer).not.toBeChecked();
  expect(screen.getByRole("button", { name: "Import 98 rows" })).toBeDisabled();
  fireEvent.click(question.getByRole("radio", { name: /Nothing was sold on those days/ }));
  fireEvent.click(screen.getByRole("button", { name: "Import 98 rows" }));
  await waitFor(() => expect(calls.find((call) => call.route.endsWith("/commit"))?.body).toEqual({ days_without_row: "no_sale" }));
  await waitFor(() => expect(screen.queryByRole("radio")).not.toBeInTheDocument());
});

test("an import that left those days unknown says so later", async () => {
  const batch = { ...BATCH, status: "committed", missing_days: 30 };
  mockApi({ "GET /imports": [batch], "GET /imports/5/validation": { batch, total: 0, items: [] } });
  renderPage(<Import />);
  fireEvent.click(await screen.findByRole("button", { name: "sales.csv" }));
  expect(await screen.findByText(/About 30 days without a row are treated as unknown/)).toBeInTheDocument();
  expect(screen.queryByRole("radio")).not.toBeInTheDocument();
});
