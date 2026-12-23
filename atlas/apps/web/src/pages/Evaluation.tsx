import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import type { Decimal, ForecastRun } from "../api/types";
import { Dialog } from "../components/Dialog";
import { Badge, DataTable, EmptyState, Field, LoadState, More, Older, Pager, Panel, Stat } from "../components/ui";
import type { Column } from "../components/ui";
import { formatDate, formatPercent, formatQty, readable } from "../format";
import { useApi, useLatest } from "../hooks/useApi";
import { useSignal } from "../signal";

interface Aggregate {
  model: string;
  metric: string;
  value: Decimal | null;
  numerator: Decimal | null;
  denominator: Decimal | null;
}

interface Fold {
  model: string;
  cutoff: string;
  mae: Decimal;
  wape: Decimal | null;
  bias: Decimal | null;
}

interface SeriesRow {
  sku_id: number;
  sku_code: string;
  location_id: number;
  location_code: string;
  model: string | null;
  status: string;
  demand_class: string | null;
  reason: string;
  mae: Decimal | null;
  baseline_mae: Decimal | null;
  period_error: Decimal | null;
  baseline_period_error: Decimal | null;
  folds: Fold[];
}

interface DemandClass {
  demand_class: string;
  series: number;
  period_error: Decimal | null;
  baseline_period_error: Decimal | null;
  wape: Decimal | null;
  baseline_wape: Decimal | null;
}

interface Report {
  run: ForecastRun;
  selected_label: string;
  baseline_label: string;
  note: string;
  aggregates: Aggregate[];
  series_total: number;
  series_compared: number;
  baseline_chosen: number;
  insufficient_history: number;
  classes: DemandClass[];
  series: SeriesRow[];
}

const PAGE_SIZE = 50;
/** Ratios are shown as percentages, errors in units as numbers. */
const METRICS: Record<string, { label: string; hint: string; ratio: boolean }> = {
  period_error: { label: "Period error", hint: "Error in the total of each test period, which an order has to cover. Lower is better.", ratio: true },
  wape: { label: "WAPE", hint: "Error of the single days as a share of sales. Lower is better.", ratio: true },
  mae: { label: "MAE", hint: "Average error in units per day. Lower is better.", ratio: false },
  bias: { label: "Bias", hint: "Above zero: forecasts too high. Below zero: too low.", ratio: true },
};

/** Full length is the error of the simple baseline: a short line is a model that earns its place. */
function againstBaseline(row: Pick<SeriesRow, "period_error" | "baseline_period_error">) {
  const own = Number(row.period_error ?? NaN);
  const simple = Number(row.baseline_period_error ?? NaN);
  return simple > 0 ? { share: own / simple, alert: own > simple } : null;
}

const CLASS_COLUMNS: Column<DemandClass>[] = [
  { key: "demand_class", header: "Demand", format: readable },
  { key: "series", header: "Series", align: "right", format: formatQty },
  { key: "period_error", header: "Period error", align: "right", format: (value) => formatPercent(value), bar: againstBaseline },
  { key: "baseline_period_error", header: "Baseline period error", align: "right", format: (value) => formatPercent(value) },
  { key: "wape", header: "WAPE", align: "right", format: (value) => formatPercent(value) },
  { key: "baseline_wape", header: "Baseline WAPE", align: "right", format: (value) => formatPercent(value) },
];

const FOLD_COLUMNS: Column<Fold>[] = [
  { key: "cutoff", header: "Tested after", format: formatDate },
  { key: "model", header: "Model", format: readable },
  { key: "mae", header: "MAE", align: "right", format: (value) => formatQty(value, 2) },
  { key: "wape", header: "WAPE", align: "right", format: (value) => formatPercent(value) },
  { key: "bias", header: "Bias", align: "right", format: (value) => formatPercent(value) },
];

const VIEWS = {
  all: { label: "All", keep: () => true },
  baseline: { label: "Simple baseline chosen", keep: (row: SeriesRow, baseline: string) => row.model === baseline },
  failed: { label: "Not enough history", keep: (row: SeriesRow) => row.status !== "ok" },
} as const;
type View = keyof typeof VIEWS;

function Comparison({ report }: { report: Report }) {
  const metrics = [...new Set(report.aggregates.map((item) => item.metric))];
  const find = (model: string, metric: string) => report.aggregates.find((item) => item.model === model && item.metric === metric);
  return (
    <div className="stats">
      {metrics.map((metric) => {
        const { label, ratio } = METRICS[metric] ?? { label: metric, ratio: false };
        const show = (item: Aggregate | undefined) => (ratio ? formatPercent(item?.value) : formatQty(item?.value, 2));
        return (
          <Stat
            key={metric}
            label={label}
            value={show(find(report.selected_label, metric))}
            note={
              <>
                Simple baseline: <strong>{show(find(report.baseline_label, metric))}</strong>
              </>
            }
          />
        );
      })}
    </div>
  );
}

function SeriesTable({ report, runId }: { report: Report; runId: number }) {
  const [view, setView] = useState<View>("all");
  const [search, setSearch] = useState("");
  const [offset, setOffset] = useState(0);
  const [open, setOpen] = useState<SeriesRow | null>(null);
  const rows = useMemo(
    () =>
      report.series.filter(
        (row) => VIEWS[view].keep(row, report.baseline_label) && row.sku_code.toLowerCase().includes(search.trim().toLowerCase()),
      ),
    [report, search, view],
  );
  const columns: Column<SeriesRow>[] = [
    {
      key: "sku_code",
      header: "SKU",
      cell: (row) => (
        <button type="button" className="link" onClick={() => setOpen(row)}>
          {row.sku_code}
        </button>
      ),
    },
    { key: "location_code", header: "Location" },
    { key: "demand_class", header: "Demand", format: (value) => (value ? readable(value) : "") },
    {
      key: "model",
      header: "Model",
      cell: (row) => (row.model ? readable(row.model) : <Badge tone="warn">{readable(row.status)}</Badge>),
    },
    { key: "period_error", header: "Period error", align: "right", format: (value) => formatPercent(value), bar: againstBaseline },
    { key: "baseline_period_error", header: "Baseline", align: "right", format: (value) => formatPercent(value) },
    { key: "mae", header: "MAE", align: "right", format: (value) => formatQty(value, 2) },
    { key: "baseline_mae", header: "Baseline MAE", align: "right", format: (value) => formatQty(value, 2) },
  ];

  return (
    <Panel title="By SKU and location">
      <div className="toolbar" role="search">
        <Field label="Search SKU">
          <input
            className="input"
            type="search"
            value={search}
            onChange={(event) => {
              setSearch(event.target.value);
              setOffset(0);
            }}
          />
        </Field>
        <Field label="Show">
          <select
            className="input"
            value={view}
            onChange={(event) => {
              setView(event.target.value as View);
              setOffset(0);
            }}
          >
            {Object.entries(VIEWS).map(([key, { label }]) => (
              <option key={key} value={key}>
                {label}
              </option>
            ))}
          </select>
        </Field>
      </div>
      <DataTable
        label="Accuracy by SKU and location"
        columns={columns}
        data={rows.slice(offset, offset + PAGE_SIZE)}
        rowKey={(row) => `${row.sku_id}-${row.location_id}`}
        emptyState={<EmptyState title="Nothing matches" description="Change the search or the filter." />}
      />
      <Pager total={rows.length} offset={offset} pageSize={PAGE_SIZE} onMove={setOffset} />
      {open ? (
        <Dialog title={`${open.sku_code} at ${open.location_code}`} onClose={() => setOpen(null)}>
          <div className="form">
            <p>{open.reason}</p>
            {open.model ? <Link to={`/forecasts?run=${runId}&sku=${open.sku_id}&location=${open.location_id}`}>See its sales and forecast</Link> : null}
            <DataTable
              label="Test periods"
              columns={FOLD_COLUMNS}
              data={open.folds}
              emptyState={<EmptyState title="Not tested" description="There was not enough history to hold weeks back." />}
            />
          </div>
        </Dialog>
      ) : null}
    </Panel>
  );
}

export default function Evaluation() {
  const [params, setParams] = useSearchParams();
  const runs = useLatest<ForecastRun>("/forecast-runs");
  const finished = (runs.data ?? []).filter((run) => run.status === "succeeded");
  const failed = (runs.data ?? []).filter((run) => run.status === "failed");
  const wanted = params.get("run");
  const run = finished.find((item) => String(item.id) === wanted) ?? finished[0];
  const report = useApi<Report>(run ? `/forecast-runs/${run.id}/evaluation` : null);
  // Judged by the total of a period, because an order has to cover the total. An equal error is no loss.
  const judged = report.data?.series.filter((row) => row.period_error !== null && row.baseline_period_error !== null);
  useSignal(
    judged?.filter((row) => Number(row.period_error) <= Number(row.baseline_period_error)).length,
    judged?.length,
    "items have a period total at least as good as the simple baseline",
  );

  return (
    <div className="stack">
      <LoadState loading={runs.loading && !runs.data} error={runs.error} onRetry={runs.reload} />
      {failed.length > 0 ? (
        <div className="notice notice-warn" role="status">
          <p>
            Failed runs: {failed.map((item) => `#${item.id} (${item.error ?? "no reason recorded"})`).join(", ")}
          </p>
        </div>
      ) : null}
      {runs.data && !run ? (
        <EmptyState
          title="No finished forecast to evaluate"
          description="Each run tests its models on past weeks they were not fitted to."
          action={
            <Link className="btn btn-primary" to="/forecasts">
              Go to forecasts
            </Link>
          }
        />
      ) : null}
      {run ? null : <Older onShow={runs.showOlder} />}
      {run ? (
        <>
          <div className="toolbar">
            <Field label="Forecast run">
              <select className="input" value={run.id} onChange={(event) => setParams({ run: event.target.value })}>
                {finished.map((item) => (
                  <option key={item.id} value={item.id}>
                    #{item.id}, sales up to {formatDate(item.cutoff)}, {item.horizon} days
                  </option>
                ))}
              </select>
            </Field>
            <Older onShow={runs.showOlder} />
          </div>
          <LoadState loading={report.loading && !report.data} error={report.error} onRetry={report.reload} />
        </>
      ) : null}
      {report.data ? (
        <>
          <Panel title="Chosen models against a simple baseline">
            <Comparison report={report.data} />
            <p className="field-hint">{report.data.note}</p>
          </Panel>
          <More label="What the measures mean, and which data was used">
            <dl className="meanings">
              {Object.values(METRICS).map(({ label, hint }) => (
                <div key={label}>
                  <dt>{label}</dt>
                  <dd>{hint}</dd>
                </div>
              ))}
            </dl>
            <dl className="facts">
              <div>
                <dt>Series compared</dt>
                <dd>
                  {formatQty(report.data.series_compared)} of {formatQty(report.data.series_total)}
                </dd>
              </div>
              <div>
                <dt>Baseline was the best choice</dt>
                <dd>{formatQty(report.data.baseline_chosen)}</dd>
              </div>
              <div>
                <dt>Not enough history</dt>
                <dd>{formatQty(report.data.insufficient_history)}</dd>
              </div>
              <div>
                <dt>Code version</dt>
                <dd>{report.data.run.code_version}</dd>
              </div>
              <div>
                <dt>Data up to</dt>
                <dd>{formatDate(report.data.run.dataset_as_of)}</dd>
              </div>
              <div>
                <dt>Data fingerprint</dt>
                <dd title={report.data.run.dataset_checksum}>{report.data.run.dataset_checksum.slice(0, 12)}</dd>
              </div>
            </dl>
          </More>
          {report.data.classes.length > 0 ? (
            <Panel title="By kind of demand">
              <p className="field-hint">
                Intermittent and lumpy items sell on few days. No model knows the day of the next sale, so their daily error (WAPE) stays large. Judge them by
                the period error.
              </p>
              <DataTable label="Accuracy by kind of demand" columns={CLASS_COLUMNS} data={report.data.classes} rowKey={(row) => row.demand_class} />
            </Panel>
          ) : null}
          <SeriesTable key={report.data.run.id} report={report.data} runId={report.data.run.id} />
        </>
      ) : null}
    </div>
  );
}
