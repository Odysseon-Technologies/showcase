import { useState } from "react";

import type { Decimal } from "../api/types";
import { formatQty } from "../format";
import { useApi } from "../hooks/useApi";
import { DataTable, Field, LoadState, Panel } from "./ui";
import type { Column } from "./ui";

interface Total {
  name: string | null;
  unit: string;
  items: number;
  forecast: Decimal;
  sold: Decimal;
  stockout_days: number;
}

interface Totals {
  horizon: number;
  by_location: Total[];
  by_category: Total[];
}

function change(sold: number, forecast: number): string {
  if (sold <= 0) return "Not known";
  const share = Math.round((forecast / sold - 1) * 100);
  return `${share > 0 ? "+" : ""}${share}%`;
}

/** The forecast of a run added up by location or by category. */
export function ForecastTotals({ runId }: { runId: number }) {
  const [group, setGroup] = useState<"by_location" | "by_category">("by_location");
  const totals = useApi<Totals>(`/forecast-runs/${runId}/totals`);
  if (!totals.data) return <LoadState loading={totals.loading} error={totals.error} onRetry={totals.reload} />;

  const rows = totals.data[group].map((row) => ({ ...row, change: change(Number(row.sold), Number(row.forecast)) }));
  const largest = new Map<string, number>(); // bars compare quantities of the same unit only
  for (const row of rows) largest.set(row.unit, Math.max(largest.get(row.unit) ?? 0, Number(row.forecast)));
  const columns: Column<(typeof rows)[number]>[] = [
    { key: "name", header: group === "by_location" ? "Location" : "Category", cell: (row) => row.name ?? "Without a category" },
    { key: "items", header: "Forecasts added up", align: "right", format: formatQty },
    {
      key: "forecast",
      header: `Next ${totals.data.horizon} days`,
      align: "right",
      cell: (row) => `${formatQty(row.forecast)} ${row.unit}`,
      bar: (row) => ({ share: Number(row.forecast) / (largest.get(row.unit) || 1) }),
    },
    { key: "sold", header: `Sold in the last ${totals.data.horizon} days`, align: "right", cell: (row) => `${formatQty(row.sold)} ${row.unit}` },
    { key: "change", header: "Change", align: "right" },
    { key: "stockout_days", header: "Days out of stock", align: "right", format: formatQty },
  ];
  return (
    <Panel title="Forecast totals">
      <div className="toolbar">
        <Field label="Add up by">
          <select className="input" value={group} onChange={(event) => setGroup(event.target.value as typeof group)}>
            <option value="by_location">Location</option>
            <option value="by_category">Category</option>
          </select>
        </Field>
      </div>
      <DataTable label={group === "by_location" ? "Totals by location" : "Totals by category"} columns={columns} data={rows} rowKey={(row) => JSON.stringify([row.name, row.unit])} />
      <p className="field-hint">
        Different units are never added up. Days out of stock are counted per product and location; sales on those days were lower than demand, so the
        change can look too high. Sales during a campaign count as sold, but the forecast leaves campaigns out, so after one the change can look too low.
      </p>
    </Panel>
  );
}
