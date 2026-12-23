import { fireEvent, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { FORECAST } from "../test/fixtures";
import { mockApi, renderPage } from "../test/mockApi";
import Evaluation from "./Evaluation";

const metric = (model: string, name: string, value: string | null) => ({ model, metric: name, value, numerator: "1", denominator: "4" });
const ROW = {
  sku_id: 1, sku_code: "SKU-001", location_id: 7, location_code: "WH-01", model: "ets", status: "ok", demand_class: "smooth",
  reason: "Lowest past error.", mae: "2.5", baseline_mae: "3.1", period_error: "0.1", baseline_period_error: "0.15",
  folds: [{ model: "ets", cutoff: "2026-11-02", mae: "2.5", wape: "0.2", bias: "-0.05" }],
};
const REPORT = {
  run: FORECAST, selected_label: "selected", baseline_label: "seasonal_naive", note: "The selected figure is somewhat optimistic.",
  aggregates: [metric("selected", "wape", "0.256"), metric("seasonal_naive", "wape", "0.292"), metric("selected", "bias", null), metric("seasonal_naive", "bias", "0.01")],
  series_total: 3, series_compared: 2, baseline_chosen: 1, insufficient_history: 1,
  classes: [{ demand_class: "lumpy", series: 1, period_error: "0.4", baseline_period_error: "0.9", wape: "1.6", baseline_wape: "1.2" }],
  series: [
    ROW,
    { ...ROW, sku_id: 2, sku_code: "SKU-002", model: "seasonal_naive" },
    { ...ROW, sku_id: 3, sku_code: "SKU-003", model: null, status: "insufficient_history", mae: null, baseline_mae: null, folds: [] },
  ],
};

test("compares the chosen models with the baseline and admits the limits", async () => {
  mockApi({ "GET /forecast-runs": [FORECAST], "GET /forecast-runs/4/evaluation": REPORT });
  renderPage(<Evaluation />);
  const wape = await screen.findByRole("group", { name: "WAPE" });
  expect(wape).toHaveTextContent("25.6%");
  expect(wape).toHaveTextContent("29.2%");
  expect(screen.getByRole("group", { name: "Bias" })).toHaveTextContent("N/A");
  expect(screen.getByText(/somewhat optimistic/)).toBeInTheDocument();
  expect(screen.getByText("2 of 3")).toBeInTheDocument();
  expect(screen.getByRole("row", { name: "lumpy 1 40% 90% 160% 120%" })).toBeInTheDocument();
});

test("lists where the baseline won and shows the test periods of a series", async () => {
  mockApi({ "GET /forecast-runs": [FORECAST], "GET /forecast-runs/4/evaluation": REPORT });
  renderPage(<Evaluation />);
  fireEvent.change(await screen.findByLabelText("Show"), { target: { value: "baseline" } });
  expect(screen.queryByRole("button", { name: "SKU-001" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "SKU-002" }));
  expect(within(screen.getByRole("dialog")).getByText("02 Nov 2026")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "See its sales and forecast" })).toHaveAttribute("href", "/forecasts?run=4&sku=2&location=7");
});

test("failed runs are shown, not hidden", async () => {
  mockApi({ "GET /forecast-runs": [{ ...FORECAST, status: "failed", error: "interrupted" }] });
  renderPage(<Evaluation />);
  expect(await screen.findByText(/#4 \(interrupted\)/)).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Go to forecasts" })).toBeInTheDocument();
});

test("a finished run behind 20 failed ones can be reached", async () => {
  const failed = Array.from({ length: 20 }, (_, i) => ({ ...FORECAST, id: 50 - i, status: "failed", error: "interrupted" }));
  mockApi({
    "GET /forecast-runs": ({ query }: { query: Record<string, string> }) => (query.limit === "20" ? failed : [...failed, FORECAST]),
    "GET /forecast-runs/4/evaluation": REPORT,
  });
  renderPage(<Evaluation />);
  fireEvent.click(await screen.findByRole("button", { name: "Show older" }));
  expect(await screen.findByRole("group", { name: "WAPE" })).toBeInTheDocument();
});
