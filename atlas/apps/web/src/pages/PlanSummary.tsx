import { useMemo } from "react";
import { Link, useSearchParams } from "react-router-dom";

import type { Decimal, ForecastRun, HistoryEvent, Plan, PlanLine } from "../api/types";
import { useAuth } from "../auth";
import { StockMoves } from "../components/StockMoves";
import { Badge, Button, DataTable, EmptyState, LoadState, Panel, Stat } from "../components/ui";
import type { Column } from "../components/ui";
import { count, DATE_LOCALE, NOT_AVAILABLE, formatDate, formatMoney, formatPercent, formatQty, readable, withDates } from "../format";
import { useApi } from "../hooks/useApi";
import { LINE_STATUS, PLAN_TONE } from "../planLabels";

interface OperationsSummary {
  has_data: boolean;
  as_of: string;
  inventory: {
    value: Decimal | null;
    currency: string;
    counted_on: string;
    age_days: number;
    is_stale: boolean;
    pairs: number;
    pairs_without_price: number;
  } | null;
  plan: { run_id: number; is_current: boolean } | null;
  forecast: { run_id: number; cutoff: string; horizon: number; age_days: number; is_stale: boolean } | null;
}

interface HealthGroup {
  value: Decimal | null;
  total: number;
  without_price: number;
}

interface StockHealthReport {
  as_of: string;
  sales_from: string | null;
  sales_to: string | null;
  days: number;
  max_cover_days: number;
  currency: string;
  unsold: HealthGroup;
  excess: HealthGroup;
  late_orders: HealthGroup;
  stockouts: { days: number; recorded_days: number; total: number };
  suppliers: { total: number; skus_without_price: number; only_source_share: number | null };
}

interface Aggregate {
  model: string;
  metric: string;
  value: Decimal | null;
}

interface EvaluationReport {
  run: ForecastRun;
  selected_label: string;
  baseline_label: string;
  aggregates: Aggregate[];
  series_total: number;
  series_compared: number;
  baseline_chosen: number;
  insufficient_history: number;
}

const TOP_ORDER_LIMIT = 10; // both tables together fit one page
const DATE_TIME = new Intl.DateTimeFormat(DATE_LOCALE, { dateStyle: "medium", timeStyle: "short" });

function formatDateTime(value: string | null | undefined): string {
  if (!value) return NOT_AVAILABLE;
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? NOT_AVAILABLE : DATE_TIME.format(parsed);
}

function parseRunId(raw: string | null): number | null {
  if (!raw || !/^\d+$/.test(raw)) return null;
  const id = Number(raw);
  return Number.isSafeInteger(id) && id > 0 ? id : null;
}

function numericCost(cost: Decimal | null): number | null {
  if (cost === null || cost === "") return null;
  const value = Number(cost);
  return Number.isFinite(value) ? value : null;
}

function shortReason(line: PlanLine): string {
  if (line.override_reason) return `Override: ${line.override_reason}`;
  const notes = [...line.flags.map(readable), ...(line.confidence === "low" ? ["low confidence"] : [])];
  if (notes.length > 0) return notes.join(", ");
  return withDates(line.reasons[0] ?? NOT_AVAILABLE);
}

function Missing({ message }: { message: string }) {
  return (
    <div className="notice notice-err" role="alert">
      <p>
        <strong>{NOT_AVAILABLE}</strong> — {message}
      </p>
    </div>
  );
}

function findMetric(report: EvaluationReport, model: string, metric: string): Decimal | null {
  return report.aggregates.find((item) => item.model === model && item.metric === metric)?.value ?? null;
}

function SummaryBody({ plan }: { plan: Plan }) {
  const workspace = useAuth().me?.tenant_slug ?? NOT_AVAILABLE;
  const lines = useApi<PlanLine[]>(`/recommendation-runs/${plan.id}/lines`);
  const history = useApi<HistoryEvent[]>(`/recommendation-runs/${plan.id}/history`);
  const ops = useApi<OperationsSummary>("/operations/summary", { as_of: plan.planning_date });
  const stockHealth = useApi<StockHealthReport | null>("/operations/stock-health", { as_of: plan.planning_date });
  const evaluation = useApi<EvaluationReport>(`/forecast-runs/${plan.forecast_run_id}/evaluation`);

  const approval = useMemo(
    () => history.data?.filter((event) => event.action === "plan.approved").at(-1) ?? null,
    [history.data],
  );

  const { orderCount, topOrders, shortageNoOrder } = useMemo(() => {
    const all = lines.data ?? [];
    const orders = all.filter((line) => line.order_qty > 0);
    const ranked = [...orders]
      .sort((a, b) => {
        // Keep the workspace currency first because no exchange rate is assumed.
        const aHome = a.currency === plan.currency ? 0 : 1;
        const bHome = b.currency === plan.currency ? 0 : 1;
        if (aHome !== bHome) return aHome - bHome;
        const aCost = numericCost(a.cost);
        const bCost = numericCost(b.cost);
        if (aCost !== bCost) {
          if (aCost === null) return 1;
          if (bCost === null) return -1;
          return bCost - aCost;
        }
        return a.sku_code.localeCompare(b.sku_code) || a.location_code.localeCompare(b.location_code);
      })
      .slice(0, TOP_ORDER_LIMIT);
    return {
      orderCount: orders.length,
      topOrders: ranked,
      shortageNoOrder: all
        .filter((line) => line.expected_shortage_date !== null && line.order_qty === 0)
        .sort((a, b) => (a.expected_shortage_date ?? "").localeCompare(b.expected_shortage_date ?? "")),
    };
  }, [lines.data, plan.currency]);

  const orderColumns: Column<PlanLine>[] = [
    { key: "sku_code", header: "SKU" },
    { key: "sku_name", header: "Name" },
    { key: "location_code", header: "Location" },
    { key: "supplier_code", header: "Supplier", format: (code) => code ?? NOT_AVAILABLE },
    { key: "order_qty", header: "Order", align: "right", cell: (line) => `${formatQty(line.order_qty)} ${line.unit}` },
    { key: "cost", header: "Cost", align: "right", cell: (line) => formatMoney(line.cost, line.currency) },
  ];

  const shortageColumns: Column<PlanLine>[] = [
    { key: "sku_code", header: "SKU" },
    { key: "sku_name", header: "Name" },
    { key: "location_code", header: "Location" },
    {
      key: "status",
      header: "Decision",
      cell: (line) => <Badge tone={LINE_STATUS[line.status].tone}>{LINE_STATUS[line.status].label}</Badge>,
    },
    { key: "expected_shortage_date", header: "Shortage from", format: formatDate },
    { key: "flags", header: "Reason", cell: shortReason },
  ];

  const approvedText = history.error
    ? `${NOT_AVAILABLE} (${history.error.message})`
    : history.loading
      ? "Loading…"
      : approval
        ? `${approval.actor ?? "Unknown user"}, ${formatDateTime(approval.at)}`
        : plan.status === "draft"
          ? "Not approved yet"
          : `${NOT_AVAILABLE} (no approval record found)`;

  const datasetDateText = evaluation.error
    ? `${NOT_AVAILABLE} (${evaluation.error.message})`
    : evaluation.loading
      ? "Loading…"
      : formatDate(evaluation.data?.run.dataset_as_of);

  const stockCountDateText = ops.error
    ? `${NOT_AVAILABLE} (${ops.error.message})`
    : ops.loading
      ? "Loading…"
      : ops.data?.inventory
        ? formatDate(ops.data.inventory.counted_on)
        : `${NOT_AVAILABLE} (no stock count imported)`;

  return (
    <article className="stack summary-sheet" aria-labelledby="summary-title">
      <div className="toolbar no-print">
        <Button onClick={() => window.print()}>Print</Button>
        <Link className="btn btn-secondary" to={`/planner?plan=${plan.id}`}>
          Back to planner
        </Link>
      </div>

      {!plan.is_current ? (
        <div className="notice notice-warn" role="status">
          <p>This plan is no longer current. New data was imported after this plan was made.</p>
        </div>
      ) : null}
      {plan.status === "superseded" ? (
        <div className="notice notice-warn" role="status">
          <p>This plan has been replaced by a newer revision.</p>
        </div>
      ) : null}

      <header className="summary-head summary-block">
        <div>
          <p className="eyebrow">ATLAS · {workspace}</p>
          <h1 id="summary-title">{plan.scenario_name ?? "Plan"}</h1>
          <p className="summary-disclaimer">Recommendation only. Nothing has been ordered.</p>
        </div>
        <div className="summary-status">
          <Badge tone={PLAN_TONE[plan.status]}>{plan.status}</Badge>
          <span>
            Plan #{plan.id}, revision {plan.revision}
          </span>
        </div>
      </header>

      <dl className="facts summary-block">
        <div>
          <dt>Workspace</dt>
          <dd>{workspace}</dd>
        </div>
        <div>
          <dt>Created</dt>
          <dd>
            {plan.created_by ?? "Unknown user"}, {formatDateTime(plan.created_at)}
          </dd>
        </div>
        <div>
          <dt>Approved</dt>
          <dd>{approvedText}</dd>
        </div>
        <div>
          <dt>Planned for</dt>
          <dd>{formatDate(plan.planning_date)}</dd>
        </div>
        <div>
          <dt>Sales up to</dt>
          <dd>{formatDate(plan.forecast_cutoff)}</dd>
        </div>
        <div>
          <dt>Data date</dt>
          <dd>{datasetDateText}</dd>
        </div>
        <div>
          <dt>Stock counted</dt>
          <dd>{stockCountDateText}</dd>
        </div>
        <div>
          <dt>Forecast run</dt>
          <dd>#{plan.forecast_run_id}</dd>
        </div>
      </dl>

      <div className="stats summary-block">
        <Stat
          label="Order cost"
          value={formatMoney(plan.total_cost, plan.currency)}
          note={
            plan.other_currency_lines > 0
              ? `${count(plan.other_currency_lines, "line")} in other currencies excluded`
              : plan.over_budget
                ? "Over budget after manual changes"
                : null
          }
        />
        <Stat
          label="Budget"
          value={plan.params.budget === null ? "No limit" : formatMoney(plan.params.budget, plan.currency)}
          note={`Before budget: ${formatMoney(plan.cost_before_budget, plan.currency)}`}
        />
        <Stat
          label="Lines to order"
          value={formatQty(plan.order_lines)}
          note={`of ${formatQty(plan.total_lines)} SKU and location pairs`}
        />
        <Stat label="Shortages expected" value={formatQty(plan.shortage_lines)} />
        <Stat label="Lines withheld" value={formatQty(plan.withheld_lines)} />
      </div>

      <section className="summary-grid summary-block" aria-label="Forecast accuracy and stock health">
        <Panel title="Forecast error against baseline">
          {evaluation.error ? (
            <Missing message={evaluation.error.message} />
          ) : evaluation.loading ? (
            <p className="loading" role="status">
              Loading…
            </p>
          ) : evaluation.data ? (
            <div className="stats">
              <Stat
                label="Period error"
                value={formatPercent(findMetric(evaluation.data, evaluation.data.selected_label, "period_error"))}
                note={`${readable(evaluation.data.baseline_label)}: ${formatPercent(
                  findMetric(evaluation.data, evaluation.data.baseline_label, "period_error"),
                )}`}
              />
              <Stat
                label="WAPE"
                value={formatPercent(findMetric(evaluation.data, evaluation.data.selected_label, "wape"))}
                note={`${readable(evaluation.data.baseline_label)}: ${formatPercent(
                  findMetric(evaluation.data, evaluation.data.baseline_label, "wape"),
                )}`}
              />
            </div>
          ) : (
            <Missing message="Forecast evaluation is not available." />
          )}
          {evaluation.data ? (
            <p className="field-hint">
              Measured on held-out weeks for {formatQty(evaluation.data.series_compared)} of{" "}
              {formatQty(evaluation.data.series_total)} series.
            </p>
          ) : null}
        </Panel>

        <Panel title="Stock health">
          {stockHealth.error ? (
            <Missing message={stockHealth.error.message} />
          ) : stockHealth.loading ? (
            <p className="loading" role="status">
              Loading…
            </p>
          ) : stockHealth.data ? (
            <div className="stats">
              <Stat
                label="Stock without a sale"
                value={formatMoney(stockHealth.data.sales_to ? stockHealth.data.unsold.value : null, stockHealth.data.currency)}
                note={stockHealth.data.sales_to ? count(stockHealth.data.unsold.total, "position") : "No sales recorded"}
              />
              <Stat
                label={`Above ${stockHealth.data.max_cover_days} days`}
                value={formatMoney(stockHealth.data.sales_to ? stockHealth.data.excess.value : null, stockHealth.data.currency)}
                note={stockHealth.data.sales_to ? count(stockHealth.data.excess.total, "position") : "No sales recorded"}
              />
              <Stat
                label="Late orders"
                value={formatMoney(stockHealth.data.late_orders.value, stockHealth.data.currency)}
                note={count(stockHealth.data.late_orders.total, "line")}
              />
              <Stat
                label="Days without stock"
                value={
                  stockHealth.data.stockouts.recorded_days > 0
                    ? formatPercent(stockHealth.data.stockouts.days / stockHealth.data.stockouts.recorded_days)
                    : NOT_AVAILABLE
                }
                note={`${formatQty(stockHealth.data.stockouts.days)} of ${count(stockHealth.data.stockouts.recorded_days, "day")}`}
              />
            </div>
          ) : (
            <Missing message="No stock count has been imported." />
          )}
          {stockHealth.data ? <p className="field-hint">Stock and sales up to {formatDate(stockHealth.data.as_of)}, the planning date.</p> : null}
        </Panel>
      </section>

      <Panel title="Ten most expensive order lines">
        {lines.error ? (
          <Missing message={lines.error.message} />
        ) : lines.loading ? (
          <p className="loading" role="status">
            Loading…
          </p>
        ) : (
          <>
            <DataTable
              label="Ten most expensive order lines"
              columns={orderColumns}
              data={topOrders}
              rowKey={(line) => String(line.id)}
              emptyState={<p className="field-hint">No order lines in this plan.</p>}
            />
            {orderCount > TOP_ORDER_LIMIT ? (
              <p className="field-hint">
                Showing the top {TOP_ORDER_LIMIT} of {count(orderCount, "order line")}.
                {plan.other_currency_lines > 0 ? " Lines in another currency follow the workspace currency." : ""}
              </p>
            ) : null}
          </>
        )}
      </Panel>

      {lines.data ? <StockMoves plan={plan} lines={lines.data} /> : null}

      <Panel title="Shortages expected with no order">
        {lines.error ? (
          <Missing message={lines.error.message} />
        ) : lines.loading ? (
          <p className="loading" role="status">
            Loading…
          </p>
        ) : (
          <>
            <DataTable
              label="Shortages expected with no order"
              columns={shortageColumns}
              data={shortageNoOrder.slice(0, TOP_ORDER_LIMIT)}
              rowKey={(line) => String(line.id)}
              emptyState={<p className="field-hint">No lines have an expected shortage without an order.</p>}
            />
            {shortageNoOrder.length > TOP_ORDER_LIMIT ? (
              <p className="field-hint">
                The earliest {TOP_ORDER_LIMIT} of {formatQty(shortageNoOrder.length)}. The planner lists all of them.
              </p>
            ) : null}
          </>
        )}
      </Panel>
    </article>
  );
}

export default function PlanSummary() {
  const [params] = useSearchParams();
  const runId = parseRunId(params.get("run"));
  const plan = useApi<Plan>(runId === null ? null : `/recommendation-runs/${runId}`);

  if (runId === null) {
    return (
      <EmptyState
        title="No plan selected"
        description="Open a plan in the planner and choose Summary to print."
        action={
          <Link className="btn btn-secondary" to="/planner">
            Go to planner
          </Link>
        }
      />
    );
  }

  if (!plan.data) {
    return (
      <div className="stack">
        <div className="toolbar no-print">
          <Link className="btn btn-secondary" to="/planner">
            Back to planner
          </Link>
        </div>
        <LoadState loading={plan.loading} error={plan.error} onRetry={plan.reload} />
      </div>
    );
  }

  return <SummaryBody key={plan.data.id} plan={plan.data} />;
}
