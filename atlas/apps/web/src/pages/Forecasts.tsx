import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { apiPost } from "../api/client";
import type { Decimal, ForecastRun } from "../api/types";
import { useAuth } from "../auth";
import { Dialog } from "../components/Dialog";
import { ForecastTotals } from "../components/ForecastTotals";
import { SeriesChart } from "../components/SeriesChart";
import type { Named } from "../components/SkuField";
import { Badge, Button, DateInput, EmptyState, Field, LoadState, Older, Panel, Stat } from "../components/ui";
import type { BadgeTone } from "../components/ui";
import { addDays, daysBetween, formatDate, formatPercent, formatQty, today } from "../format";
import { useAction } from "../hooks/useAction";
import { useApi, useLatest } from "../hooks/useApi";
import { can } from "../roles";
import { useSignal } from "../signal";

interface Series {
  sku_code: string;
  sku_name: string;
  unit: string;
  location_code: string;
  model: string | null;
  status: string;
  demand_class: string | null;
  reason: string;
  history: { date: string; quantity: Decimal; stockout: boolean; promotion: boolean }[];
  forecast: { date: string; point: Decimal; p10: Decimal | null; p90: Decimal | null }[];
  interval_note: string;
}

const POLL_MS = 1500;
const SKU_LIMIT = 500; // the list the browser shows at once; larger workspaces search
const TONE: Record<ForecastRun["status"], BadgeTone> = {
  queued: "neutral",
  running: "warn",
  succeeded: "ok",
  failed: "err",
  cancelled: "neutral",
};
const active = (run: ForecastRun) => run.status === "queued" || run.status === "running";
const number = (value: Decimal | null) => (value === null ? null : Number(value));
const readable = (code: string) => code.replaceAll("_", " ");

/** Every day from the first to the last date, so a day without a record leaves a gap in the line. */
function dayRange(first: string, last: string): string[] {
  const days: string[] = [];
  for (let day = Date.parse(first); day <= Date.parse(last); day += 86_400_000) days.push(new Date(day).toISOString().slice(0, 10));
  return days;
}

function SeriesView({ series }: { series: Series }) {
  const all = [...series.history, ...series.forecast].map((item) => item.date);
  const dates = all.length > 0 ? dayRange(all[0], all[all.length - 1]) : [];
  const history = new Map(series.history.map((item) => [item.date, number(item.quantity)]));
  const forecast = new Map(series.forecast.map((item) => [item.date, item]));
  const total = series.forecast.reduce((sum, item) => sum + Number(item.point), 0);
  const stockouts = series.history.filter((item) => item.stockout).length;

  return (
    <>
      <div className="stats">
        <Stat label="Model" value={series.model ? readable(series.model) : "None"} note={series.demand_class ? `${readable(series.demand_class)} demand` : null} />
        <Stat
          label={`Expected demand (${series.unit})`}
          value={series.forecast.length > 0 ? formatQty(total) : formatQty(null)}
          note={`Next ${series.forecast.length} days`}
        />
        <Stat label="Stockout days" value={formatQty(stockouts)} note={`In the ${series.history.length} days shown. Sales on these days understate demand.`} />
      </div>
      <SeriesChart
        title={`${series.sku_code} ${series.sku_name} at ${series.location_code}`}
        unit={`${series.unit} per day`}
        dates={dates}
        series={[
          { name: "Actual sales", tone: "actual", values: dates.map((day) => history.get(day) ?? null) },
          { name: "Forecast", tone: "primary", values: dates.map((day) => number(forecast.get(day)?.point ?? null)) },
        ]}
        marks={{ name: "Out of stock, not used by the model", dates: new Set(series.history.filter((item) => item.stockout).map((item) => item.date)) }}
        band={
          series.forecast.some((item) => item.p10 !== null)
            ? {
                name: "P10 to P90",
                lower: dates.map((day) => number(forecast.get(day)?.p10 ?? null)),
                upper: dates.map((day) => number(forecast.get(day)?.p90 ?? null)),
              }
            : undefined
        }
      />
      <p className="field-hint">{series.reason}</p>
      {series.forecast.length > 0 ? (
        <p className="field-hint">
          {series.forecast.some((day) => day.p10 !== null) ? series.interval_note : "There is too little history to show a range around this forecast."}
        </p>
      ) : null}
    </>
  );
}

interface ExplorerProps {
  run: ForecastRun;
  /** Ids from a link to one SKU and location, or empty for the first ones. */
  linkedSku: string;
  linkedLocation: string;
}

function Explorer({ run, linkedSku, linkedLocation }: ExplorerProps) {
  const [search, setSearch] = useState("");
  const [large, setLarge] = useState(false);
  const skus = useApi<{ items: Named[]; total: number }>("/skus", { limit: SKU_LIMIT, q: search || undefined });
  const locations = useApi<{ items: Named[] }>("/locations");
  const [sku, setSku] = useState(linkedSku);
  const [location, setLocation] = useState(linkedLocation);
  const [days, setDays] = useState("120");
  const skuId = sku || String(skus.data?.items[0]?.id ?? "");
  useEffect(() => {
    if ((skus.data?.total ?? 0) > SKU_LIMIT) setLarge(true);
  }, [skus.data]);
  const locationId = location || String(locations.data?.items[0]?.id ?? "");
  const series = useApi<Series>(skuId && locationId ? `/forecast-runs/${run.id}/series` : null, {
    sku_id: skuId,
    location_id: locationId,
    history_days: days,
  });
  const unknown = series.error?.status === 404;

  return (
    <Panel title="Actual sales and forecast" actions={<Link to={`/evaluation?run=${run.id}`}>See how accurate it was</Link>}>
      <div className="toolbar">
        {large ? (
          <Field label="Find a SKU">
            <input
              className="input"
              type="search"
              value={search}
              onChange={(event) => {
                setSearch(event.target.value);
                setSku("");
              }}
            />
          </Field>
        ) : null}
        <Field label="SKU">
          <select className="input" value={skuId} onChange={(event) => setSku(event.target.value)}>
            {sku && skus.data && !skus.data.items.some((item) => String(item.id) === sku) ? (
              <option value={sku}>{series.data ? `${series.data.sku_code} · ${series.data.sku_name}` : "Linked SKU"}</option>
            ) : null}
            {skus.data?.items.map((item) => (
              <option key={item.id} value={item.id}>
                {item.code} · {item.name}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Location">
          <select className="input" value={locationId} onChange={(event) => setLocation(event.target.value)}>
            {locations.data?.items.map((item) => (
              <option key={item.id} value={item.id}>
                {item.code} · {item.name}
              </option>
            ))}
          </select>
        </Field>
        <Field label="History">
          <select className="input" value={days} onChange={(event) => setDays(event.target.value)}>
            <option value="60">60 days</option>
            <option value="120">120 days</option>
            <option value="365">1 year</option>
          </select>
        </Field>
      </div>
      <LoadState
        loading={!series.data && (series.loading || skus.loading || locations.loading)}
        error={skus.error ?? locations.error ?? (unknown ? null : series.error)}
        onRetry={() => {
          skus.reload();
          locations.reload();
          series.reload();
        }}
      />
      {unknown ? <EmptyState title="No sales here" description="This run has no sales history for this SKU at this location. Choose another pair." /> : null}
      {series.data ? <SeriesView series={series.data} /> : null}
    </Panel>
  );
}

function NewForecast({ onStarted, onClose }: { onStarted: (run: ForecastRun) => void; onClose: () => void }) {
  const start = useAction();

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    void start.run(async () => {
      onStarted(
        await apiPost<ForecastRun>("/forecast-runs", {
          horizon: Number(form.get("horizon")),
          cutoff: String(form.get("cutoff") ?? "") || null,
        }),
      );
    });
  }

  return (
    <Dialog title="New forecast" onClose={onClose}>
      <form className="form" onSubmit={submit}>
        <Field label="Days ahead">
          <select className="input" name="horizon" defaultValue="28">
            <option value="14">14 days</option>
            <option value="28">28 days</option>
          </select>
        </Field>
        <Field label="Use sales up to" hint="Empty: all imported sales">
          <DateInput name="cutoff" />
        </Field>
        <Button type="submit" disabled={start.busy}>
          {start.busy ? "Starting…" : "Run forecast"}
        </Button>
        {start.error ? (
          <div className="notice notice-err" role="alert">
            <p>{start.error}</p>
          </div>
        ) : null}
      </form>
    </Dialog>
  );
}

export default function Forecasts() {
  const editable = can(useAuth().me?.role, "run_forecast");
  const [params, setParams] = useSearchParams();
  const runs = useLatest<ForecastRun>("/forecast-runs");
  const cancel = useAction();
  const [creating, setCreating] = useState(false);
  const { reload } = runs;

  const wanted = params.get("run");
  const run = runs.data?.find((item) => String(item.id) === wanted) ?? (wanted ? undefined : runs.data?.[0]);
  const waiting = runs.data?.some(active) ?? false;
  const calculating = run !== undefined && active(run);
  const ahead = run && Math.max(0, Math.min(run.horizon, daysBetween(today(), addDays(run.cutoff, run.horizon))));
  useSignal(
    calculating ? run.progress : run?.status === "succeeded" ? ahead : null,
    calculating ? 1 : run?.horizon,
    calculating ? "of this forecast is calculated" : "forecast days are still ahead",
    calculating ? formatPercent(run.progress, 0) : undefined,
  );

  useEffect(() => {
    if (!waiting) return;
    const timer = setInterval(reload, POLL_MS);
    return () => clearInterval(timer);
  }, [waiting, reload]);

  const newForecast = editable ? <Button onClick={() => setCreating(true)}>New forecast</Button> : null;

  return (
    <div className="stack">
      <LoadState loading={runs.loading && !runs.data} error={runs.error} onRetry={reload} />
      {runs.data?.length === 0 ? (
        <EmptyState title="No forecast yet" description="A forecast needs imported sales history. Each SKU and location gets its own model, chosen by past accuracy." action={newForecast} />
      ) : null}

      {runs.data && runs.data.length > 0 ? (
        <div className="toolbar">
          <Field label="Forecast run">
            <select className="input" value={run?.id ?? ""} onChange={(event) => setParams({ run: event.target.value })}>
              {run ? null : <option value="">Choose a run</option>}
              {runs.data.map((item) => (
                <option key={item.id} value={item.id}>
                  #{item.id}, sales up to {formatDate(item.cutoff)}, {item.horizon} days ({item.status})
                </option>
              ))}
            </select>
          </Field>
          {newForecast}
          <Older onShow={runs.showOlder} />
          {run && run.status !== "succeeded" ? <Badge tone={TONE[run.status]}>{run.status}</Badge> : null}
        </div>
      ) : null}

      {run && active(run) ? (
        <div className="notice" role="status">
          <p>
            {run.status === "queued" ? "Waiting for its turn." : `Testing models on past weeks: ${formatPercent(run.progress, 0)} done.`}
          </p>
          <progress value={run.progress} max={1} aria-label="Forecast progress" />
          {editable ? (
            <Button
              variant="secondary"
              disabled={cancel.busy}
              onClick={() =>
                void cancel.run(async () => {
                  await apiPost(`/forecast-runs/${run.id}/cancel`);
                  reload();
                })
              }
            >
              Cancel run
            </Button>
          ) : null}
        </div>
      ) : null}
      {run?.status === "failed" ? (
        <div className="notice notice-err" role="alert">
          <p>This run failed: {run.error ?? "no reason was recorded"}</p>
        </div>
      ) : null}
      {run?.status === "succeeded" && !run.is_current ? (
        <div className="notice notice-warn" role="status">
          <p>Sales were imported after this forecast was started. Run a new forecast to use them.</p>
        </div>
      ) : null}
      {run?.status === "succeeded" ? (
        <>
          <Explorer key={`${run.id}-${params.get("sku")}-${params.get("location")}`} run={run} linkedSku={params.get("sku") ?? ""} linkedLocation={params.get("location") ?? ""} />
          <ForecastTotals key={`totals-${run.id}`} runId={run.id} />
        </>
      ) : null}
      {creating ? (
        <NewForecast
          onStarted={(started) => {
            setCreating(false);
            setParams({ run: String(started.id) });
            reload();
          }}
          onClose={() => setCreating(false)}
        />
      ) : null}
    </div>
  );
}
