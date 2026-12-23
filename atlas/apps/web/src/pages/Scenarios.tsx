import { useState } from "react";
import type { FormEvent } from "react";

import { apiPost } from "../api/client";
import type { Decimal } from "../api/types";
import { useAuth } from "../auth";
import { SeriesChart } from "../components/SeriesChart";
import { SkuField, useSkuList } from "../components/SkuField";
import type { Named } from "../components/SkuField";
import { Button, DataTable, EmptyState, Field, LoadState, Panel } from "../components/ui";
import type { Column } from "../components/ui";
import { formatDate, formatMoney, formatPercent, formatQty } from "../format";
import { useAction } from "../hooks/useAction";
import { useApi } from "../hooks/useApi";
import { can } from "../roles";
import { useSignal } from "../signal";

interface PolicyResult {
  key: string;
  label: string;
  requested_units: number;
  fill_rate: number | null;
  stockout_days: number;
  shortage_units: number;
  avg_inventory_units: number;
  avg_inventory_value: Decimal;
  orders_placed: number;
  order_cost: Decimal;
  daily: { date: string; demand: number; arrivals: number; ordered: number; closing: number; shortage_units: number }[];
}

interface Simulation {
  sku_code: string;
  sku_name: string;
  unit: string;
  location_code: string;
  currency: string;
  first_day: string;
  last_day: string;
  model: string;
  start_on_hand: number;
  lead_time_days: number;
  review_interval_days: number;
  pack_qty: number;
  moq: number;
  reorder_point: number;
  reorder_qty: number;
  stockout_days_in_data: number;
  assumptions: string[];
  policies: PolicyResult[];
}

interface Measure {
  name: string;
  fixed: string;
  forecast: string;
}

const COLUMNS = (fixed: string, forecast: string): Column<Measure>[] => [
  { key: "name", header: "Measure" },
  { key: "fixed", header: fixed, align: "right" },
  { key: "forecast", header: forecast, align: "right" },
];

function Results({ result }: { result: Simulation }) {
  const [fixed, forecast] = result.policies as [PolicyResult, PolicyResult];
  const measure = (name: string, show: (policy: PolicyResult) => string): Measure => ({ name, fixed: show(fixed), forecast: show(forecast) });
  const rows = [
    measure("Demand met", (p) => formatPercent(p.fill_rate)),
    measure("Days with a shortage", (p) => formatQty(p.stockout_days)),
    measure(`Demand lost (${result.unit})`, (p) => formatQty(p.shortage_units)),
    measure(`Average stock (${result.unit})`, (p) => formatQty(p.avg_inventory_units, 1)),
    measure("Average stock value", (p) => formatMoney(p.avg_inventory_value, result.currency)),
    measure("Orders placed", (p) => formatQty(p.orders_placed)),
    measure("Cost of orders", (p) => formatMoney(p.order_cost, result.currency)),
  ];

  return (
    <>
      <Panel title={`${result.sku_code} ${result.sku_name} at ${result.location_code}, ${formatDate(result.first_day)} to ${formatDate(result.last_day)}`}>
        <DataTable label="Policy comparison" columns={COLUMNS(fixed.label, forecast.label)} data={rows} rowKey={(row) => row.name} />
        <SeriesChart
          title="Stock at the end of each day"
          unit={result.unit}
          dates={fixed.daily.map((day) => day.date)}
          series={[
            { name: forecast.label, tone: "primary", values: forecast.daily.map((day) => day.closing) },
            { name: fixed.label, tone: "secondary", values: fixed.daily.map((day) => day.closing) },
          ]}
        />
      </Panel>
      <Panel title="What this assumes">
        <ul className="reasons">
          {result.assumptions.map((text) => (
            <li key={text}>{text}</li>
          ))}
          <li>
            The fixed policy orders {formatQty(result.reorder_qty)} when the position falls to {formatQty(result.reorder_point)}. The forecast policy uses the{" "}
            {result.model.replaceAll("_", " ")} model.
          </li>
        </ul>
      </Panel>
    </>
  );
}

export default function Scenarios() {
  const allowed = can(useAuth().me?.role, "run_forecast");
  const skus = useSkuList();
  const locations = useApi<{ items: Named[] }>("/locations");
  const simulate = useAction();
  const [result, setResult] = useState<Simulation | null>(null);
  const met = result?.policies[1].fill_rate;
  useSignal(met, 1, "of demand is met when orders follow the forecast", formatPercent(met));

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const number = (name: string) => Number(form.get(name));
    const start = String(form.get("start") ?? "");
    setResult(null);
    void simulate.run(async () => {
      setResult(
        await apiPost<Simulation>("/simulations", {
          sku_id: number("sku"),
          location_id: number("location"),
          holdout_days: number("days"),
          demand_uplift_pct: number("uplift"),
          supplier_delay_days: number("delay"),
          safety_days: number("safety"),
          start_on_hand: start === "" ? null : Number(start),
        }),
      );
    });
  }

  if (!allowed) return <EmptyState title="Your role cannot run simulations" description="Ask a workspace admin if you need this." />;
  if (!skus.items || !locations.data) {
    return (
      <LoadState
        loading={skus.loading || locations.loading}
        error={skus.error ?? locations.error}
        onRetry={() => {
          skus.reload();
          locations.reload();
        }}
      />
    );
  }
  if (skus.none || locations.data.items.length === 0)
    return <EmptyState title="Nothing to simulate yet" description="Import SKUs, locations, supplier terms and sales first." />;

  return (
    <div className="stack">
      <Panel title="Replay past demand under two ordering policies">
        <form className="form" onSubmit={submit}>
          <div className="form-row">
            <SkuField list={skus} />
            <Field label="Location">
              <select className="input" name="location">
                {locations.data.items.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.code} · {item.name}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="Days to replay" hint="The last days of sales">
              <input className="input" name="days" type="number" min={14} max={90} defaultValue={28} required />
            </Field>
            <Field label="Safety stock (days)">
              <input className="input" name="safety" type="number" min={0} max={60} step="any" defaultValue={3} required />
            </Field>
          </div>
          <div className="form-row">
            <Field label="Demand change (%)" hint="Neither policy knows in advance">
              <input className="input" name="uplift" type="number" min={-90} max={300} step="any" defaultValue={0} required />
            </Field>
            <Field label="Extra supplier delay (days)">
              <input className="input" name="delay" type="number" min={0} max={60} defaultValue={0} required />
            </Field>
            <Field label="Starting stock" hint="Empty: the reorder point">
              <input className="input" name="start" type="number" min={0} />
            </Field>
          </div>
          <LoadState loading={false} error={skus.error} onRetry={skus.reload} />
          {simulate.error ? (
            <div className="notice notice-err" role="alert">
              <p>{simulate.error}</p>
            </div>
          ) : null}
          <Button type="submit" disabled={simulate.busy}>
            {simulate.busy ? "Simulating…" : "Compare policies"}
          </Button>
        </form>
      </Panel>
      {result ? <Results result={result} /> : null}
    </div>
  );
}
