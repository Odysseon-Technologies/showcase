import { useMemo, useState } from "react";
import type { FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { apiPost } from "../api/client";
import type { Decimal, ForecastRun, Plan, PlanLine, Scenario } from "../api/types";
import { useAuth } from "../auth";
import { BudgetCurve } from "../components/BudgetCurve";
import { Dialog } from "../components/Dialog";
import { SeriesChart } from "../components/SeriesChart";
import { StockMoves } from "../components/StockMoves";
import { Badge, Button, DataTable, DateInput, EmptyState, Field, LoadState, More, Older, Pager, Panel, Stat } from "../components/ui";
import type { Column } from "../components/ui";
import { addDays, formatDate, formatMoney, formatQty, readable, withDates } from "../format";
import { useAction } from "../hooks/useAction";
import { useApi, useLatest } from "../hooks/useApi";
import { LINE_STATUS, PLAN_TONE } from "../planLabels";
import { can } from "../roles";
import { useSignal } from "../signal";

interface ProjectionDay {
  date: string;
  demand: Decimal;
  inbound: number;
  stock_without_order: number;
  stock_with_order: number;
}

interface LineProjection {
  run_id: number;
  line_id: number;
  planning_date: string;
  forecast_end: string;
  protection_end: string;
  start_available: number;
  order_qty: number;
  lead_time_days: number;
  order_arrival_date: string;
  first_shortage_date: string | null;
  days: ProjectionDay[];
}

const PAGE_SIZE = 50;

const VIEWS = {
  all: { label: "All lines", keep: () => true },
  order: { label: "To order", keep: (line: PlanLine) => line.order_qty > 0 },
  shortage: { label: "Shortage expected", keep: (line: PlanLine) => line.expected_shortage_date !== null },
  withheld: { label: "Withheld", keep: (line: PlanLine) => line.status === "withheld" },
} as const;
type View = keyof typeof VIEWS;

function planName(plan: Plan): string {
  return `#${plan.id} ${plan.scenario_name ?? "Plan"}, revision ${plan.revision} (${plan.status})`;
}

function NewPlan({ forecasts, onCreated, onClose }: { forecasts: ForecastRun[]; onCreated: (plan: Plan) => void; onClose: () => void }) {
  const { busy, error, run } = useAction();
  const [forecastId, setForecastId] = useState(String(forecasts[0]?.id ?? ""));
  const forecast = forecasts.find((item) => String(item.id) === forecastId);
  const first = forecast && addDays(forecast.cutoff, 1);
  const last = forecast && addDays(forecast.cutoff, forecast.horizon);

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const text = (name: string) => String(form.get(name) ?? "").trim();
    const optional = (name: string) => (text(name) === "" ? null : text(name));
    void run(async () => {
      const scenario = await apiPost<Scenario>("/scenarios", {
        name: text("name"),
        forecast_run_id: Number(text("forecast")),
        params: {
          demand_uplift_pct: Number(text("uplift")),
          supplier_delay_days: Number(text("delay")),
          budget: optional("budget"),
          service_buffer_days: optional("buffer"),
          planning_date: optional("date"),
          move_days: optional("move"),
        },
      });
      onCreated(await apiPost<Plan>(`/scenarios/${scenario.id}/recommendation-runs`));
    });
  }

  return (
    <Dialog title="New plan" onClose={onClose}>
      <form className="form" onSubmit={submit}>
        <Field label="Name">
          <input className="input" name="name" required maxLength={128} />
        </Field>
        <Field label="Forecast">
          <select className="input" name="forecast" value={forecastId} onChange={(event) => setForecastId(event.target.value)} required>
            {forecasts.map((item) => (
              <option key={item.id} value={item.id}>
                #{item.id}, sales up to {formatDate(item.cutoff)}, {item.horizon} days ahead{item.is_current ? "" : " (newer sales were imported)"}
              </option>
            ))}
          </select>
        </Field>
        <div className="form-row">
          <Field label="Demand change (%)">
            <input className="input" name="uplift" type="number" min={-90} max={300} step="any" defaultValue={0} required />
          </Field>
          <Field label="Extra supplier delay (days)">
            <input className="input" name="delay" type="number" min={0} max={90} defaultValue={0} required />
          </Field>
        </div>
        <div className="form-row">
          <Field label="Budget" hint="Empty: no limit">
            <input className="input" name="budget" type="number" min={0} step="0.01" />
          </Field>
          <Field label="Safety stock (days)" hint="Empty: the saved policy">
            <input className="input" name="buffer" type="number" min={0} max={60} step="any" />
          </Field>
        </div>
        <Field label="Days to move stock" hint="Empty: ATLAS only points out spare stock at other locations">
          <input className="input" name="move" type="number" min={0} max={30} />
        </Field>
        <Field label="Planning date" hint={`${formatDate(first)} to ${formatDate(last)}, the days this forecast covers. Empty: the first day the data allows`}>
          <DateInput name="date" min={first ?? undefined} max={last ?? undefined} />
        </Field>
        {error ? (
          <div className="notice notice-err" role="alert">
            <p>{error}</p>
          </div>
        ) : null}
        <Button type="submit" disabled={busy}>
          {busy ? "Calculating…" : "Create plan"}
        </Button>
      </form>
    </Dialog>
  );
}

interface LineDetailProps {
  line: PlanLine;
  plan: Plan;
  editable: boolean;
  onSaved: (plan: Plan) => void;
  onClose: () => void;
}

function LineDetail({ line, plan, editable, onSaved, onClose }: LineDetailProps) {
  const { busy, error, run } = useAction();
  // This component exists only while the dialog is open. A withheld line has no terms or forecast to project from.
  const projection = useApi<LineProjection>(line.status === "withheld" ? null : `/recommendation-runs/${plan.id}/lines/${line.id}/projection`);
  const facts: [string, string][] = [
    ["Stock position", formatQty(line.position)],
    ["Target stock", formatQty(line.target_stock, 1)],
    ["Units short of target", formatQty(line.need_units)],
    ["Pack size", formatQty(line.pack_qty)],
    ["Minimum order", formatQty(line.moq)],
    ["Lead time", line.lead_time_days === null ? formatQty(null) : `${line.lead_time_days} days`],
    ["Supplier", line.supplier_code ?? "None"],
    ["Unit cost", formatMoney(line.unit_cost, line.currency ?? plan.currency)],
    ["Suggested", formatQty(line.suggested_qty)],
    ["Before budget limit", formatQty(line.qty_before_budget)],
  ];

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    void run(async () => {
      const saved = await apiPost<{ run: Plan }>(`/recommendation-lines/${line.id}/override`, {
        order_qty: Number(form.get("qty")),
        reason: String(form.get("reason") ?? "").trim(),
      });
      onSaved(saved.run);
    });
  }

  return (
    <Dialog title={`${line.sku_code} at ${line.location_code}`} onClose={onClose}>
      <div className="form">
        <p>
          {line.sku_name}. Quantities are in {line.unit}.
        </p>
        <LoadState loading={projection.loading && !projection.data} error={projection.error} onRetry={projection.reload} />
        {projection.data ? (
          <>
            <SeriesChart
              title="Projected stock"
              unit={line.unit}
              dates={projection.data.days.map((day) => day.date)}
              series={[
                { name: "With order", tone: "primary", values: projection.data.days.map((day) => day.stock_with_order) },
                { name: "Without order", tone: "secondary", values: projection.data.days.map((day) => day.stock_without_order) },
              ]}
              marks={
                projection.data.first_shortage_date
                  ? { name: "Demand not met without order", dates: new Set([projection.data.first_shortage_date]) }
                  : undefined
              }
            />
            <p className="field-hint" role="status">
              {projection.data.first_shortage_date
                ? `Without an order, demand cannot be met from ${formatDate(projection.data.first_shortage_date)}.`
                : `Without an order, stock does not run out through ${formatDate(projection.data.forecast_end)}.`}
              {line.order_qty > 0 && projection.data.order_arrival_date > projection.data.forecast_end
                ? ` This order arrives on ${formatDate(projection.data.order_arrival_date)}, after this chart ends, so both lines are the same.`
                : ""}
            </p>
            {projection.data.first_shortage_date !== line.expected_shortage_date ? (
              <p className="field-hint">
                The plan looks until {formatDate(projection.data.protection_end)}, the last day this order must cover, and expects{" "}
                {line.expected_shortage_date ? `a shortage from ${formatDate(line.expected_shortage_date)}` : "no shortage until then"}.
              </p>
            ) : null}
          </>
        ) : null}
        <h3>Why this quantity</h3>
        <ul className="reasons">
          {line.reasons.map((reason) => (
            <li key={reason}>{withDates(reason)}</li>
          ))}
          {line.override_reason ? <li>Changed by a person: {line.override_reason}</li> : null}
        </ul>
        <More label="All figures of this line">
          <dl className="facts">
            {facts.map(([label, value]) => (
              <div key={label}>
                <dt>{label}</dt>
                <dd>{value}</dd>
              </div>
            ))}
          </dl>
        </More>
        {editable && line.unit_cost !== null ? (
          <form className="form" onSubmit={submit}>
            <h3>Change the quantity</h3>
            <Field label="Order quantity" hint={`Zero, or a multiple of ${line.pack_qty} of at least ${line.moq}`}>
              <input className="input" name="qty" type="number" min={0} step={line.pack_qty ?? 1} defaultValue={line.order_qty} required />
            </Field>
            <Field label="Reason" hint="Kept in the plan history and the export">
              <input className="input" name="reason" minLength={5} maxLength={500} required />
            </Field>
            {line.status === "withheld" ? (
              <div className="notice notice-warn">
                <p>ATLAS suggests no quantity here, for the reason above. Check the stock and the demand yourself before you enter one.</p>
              </div>
            ) : null}
            {line.moves_in.length + line.moves_out.length > 0 ? (
              <div className="notice notice-warn">
                <p>
                  This quantity counts on the stock moves above. A change here does not change or cancel them, and they stay in the export. To plan
                  without moves, make a new plan and leave &quot;Days to move stock&quot; empty.
                </p>
              </div>
            ) : null}
            {plan.status === "approved" ? <p>This plan is approved. Your change opens a new draft revision that needs approval.</p> : null}
            {error ? (
              <div className="notice notice-err" role="alert">
                <p>{error}</p>
              </div>
            ) : null}
            <Button type="submit" disabled={busy}>
              {busy ? "Saving…" : "Save change"}
            </Button>
          </form>
        ) : null}
      </div>
    </Dialog>
  );
}

function PlanNotices({ plan }: { plan: Plan }) {
  const { allocation } = plan;
  return (
    <>
      {!plan.is_current && plan.status !== "superseded" ? (
        <div className="notice notice-warn" role="status">
          <p>New data was imported after this plan was made. Create a new plan from a current forecast.</p>
        </div>
      ) : null}
      {plan.other_currency_lines > 0 ? (
        <div className="notice notice-warn" role="status">
          <p>
            Order lines priced in another currency: {formatQty(plan.other_currency_lines)}. The order cost{allocation ? " and the budget leave" : " leaves"} them out,
            because no exchange rate is assumed.
          </p>
        </div>
      ) : null}
      {plan.over_budget ? (
        <div className="notice notice-warn" role="status">
          <p>
            Changes by hand took this plan over its budget of {formatMoney(plan.params.budget, plan.currency)}.
          </p>
        </div>
      ) : null}
      {allocation ? (
        <div className="notice">
          <p>
            The budget of {formatMoney(allocation.budget, plan.currency)} leaves <strong>{formatQty(allocation.chosen.unmet_units)}</strong> of{" "}
            {formatQty(allocation.needed_units)} needed units uncovered.
            {allocation.chosen.status === "limit_reached" ? " The plan was too large for an exact answer, so a better split may exist." : ""}
          </p>
          <More label="Compare with no limit and with a simple split">
            <p>
              Without a budget limit this plan costs {formatMoney(plan.cost_before_budget, plan.currency)}. A simple most-urgent-first split would leave{" "}
              {formatQty(allocation.greedy.unmet_units)} units uncovered.
            </p>
          </More>
        </div>
      ) : null}
    </>
  );
}

function PlanLines({ plan, editable, onSaved }: { plan: Plan; editable: boolean; onSaved: (plan: Plan) => void }) {
  const lines = useApi<PlanLine[]>(`/recommendation-runs/${plan.id}/lines`);
  const [view, setView] = useState<View>("all");
  const [search, setSearch] = useState("");
  const [offset, setOffset] = useState(0);
  const [open, setOpen] = useState<PlanLine | null>(null);

  const shown = useMemo(() => {
    const text = search.trim().toLowerCase();
    return (lines.data ?? []).filter(
      (line) => VIEWS[view].keep(line) && `${line.sku_code} ${line.sku_name}`.toLowerCase().includes(text),
    );
  }, [lines.data, search, view]);

  const dearest = useMemo(
    () => Math.max(0, ...(lines.data ?? []).filter((line) => line.currency === plan.currency).map((line) => Number(line.cost ?? 0))),
    [lines.data, plan.currency],
  );

  const columns: Column<PlanLine>[] = [
    {
      key: "sku_code",
      header: "SKU",
      cell: (line) => (
        <>
          <button type="button" className="link" onClick={() => setOpen(line)}>
            {line.sku_code}
          </button>
          <span className="cell-note">{line.sku_name}</span>
        </>
      ),
    },
    { key: "location_code", header: "Location" },
    { key: "status", header: "Decision", cell: (line) => <Badge tone={LINE_STATUS[line.status].tone}>{LINE_STATUS[line.status].label}</Badge> },
    { key: "order_qty", header: "Order", align: "right", format: formatQty },
    {
      key: "cost",
      header: "Cost",
      align: "right",
      cell: (line) => (line.order_qty > 0 ? formatMoney(line.cost, line.currency) : ""),
      bar: (line) => (line.order_qty > 0 && line.currency === plan.currency && dearest > 0 ? { share: Number(line.cost) / dearest } : null),
    },
    {
      key: "days_of_cover",
      header: "Days of cover",
      align: "right",
      format: (days) => formatQty(days, 1),
      bar: (line) => {
        if (line.days_of_cover === null || !line.lead_time_days) return null;
        const share = Number(line.days_of_cover) / line.lead_time_days;
        return { share, alert: share < 1 };
      },
    },
    {
      key: "expected_shortage_date",
      header: "Shortage from",
      cell: (line) => (line.expected_shortage_date ? formatDate(line.expected_shortage_date) : line.status === "withheld" ? "Not known" : "None expected"),
    },
    {
      key: "flags",
      header: "Notes",
      cell: (line) => <span className="wrap">{[...line.flags.map(readable), ...(line.confidence === "low" ? ["low confidence"] : [])].join(", ")}</span>,
    },
  ];

  if (!lines.data) return <LoadState loading={lines.loading} error={lines.error} onRetry={lines.reload} />;
  return (
    <>
      <StockMoves plan={plan} lines={lines.data} />
      <Panel title="Lines">
        <div className="toolbar" role="search">
          <Field label="Search SKU or name">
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
          label="Plan lines"
          columns={columns}
          data={shown.slice(offset, offset + PAGE_SIZE)}
          rowKey={(line) => String(line.id)}
          emptyState={<EmptyState title="No lines match" description="Change the search or the filter." />}
        />
        <Pager total={shown.length} offset={offset} pageSize={PAGE_SIZE} onMove={setOffset} />
        {open ? (
          <LineDetail
            line={open}
            plan={plan}
            editable={editable && plan.status !== "superseded"}
            onClose={() => setOpen(null)}
            onSaved={(saved) => {
              setOpen(null);
              lines.reload();
              onSaved(saved);
            }}
          />
        ) : null}
      </Panel>
    </>
  );
}

export default function Planner() {
  const role = useAuth().me?.role;
  const editable = can(role, "edit_plan");
  const [params, setParams] = useSearchParams();
  const [creating, setCreating] = useState(false);
  const plans = useLatest<Plan>("/recommendation-runs");
  const forecasts = useApi<ForecastRun[]>("/forecast-runs", { limit: 200 });
  const ready = (forecasts.data ?? []).filter((item) => item.status === "succeeded");

  const wanted = params.get("plan");
  const plan = plans.data?.find((item) => String(item.id) === wanted) ?? (wanted ? undefined : plans.data?.[0]);

  useSignal(plan ? plan.total_lines - plan.shortage_lines - plan.withheld_lines : null, plan?.total_lines, "lines have enough data and no shortage ahead");

  /** The same scenario as `from`, with another budget. */
  async function planWithBudget(from: Plan, budget: string) {
    const suffix = `, budget ${budget}`;
    const scenario = await apiPost<Scenario>("/scenarios", {
      name: (from.scenario_name ?? "Plan").replace(/, budget [\d.]+$/, "").slice(0, 128 - suffix.length) + suffix,
      forecast_run_id: from.forecast_run_id,
      params: { ...from.params, budget },
    });
    show(await apiPost<Plan>(`/scenarios/${scenario.id}/recommendation-runs`));
  }

  function show(next: Plan) {
    setCreating(false);
    setParams({ plan: String(next.id) });
    plans.reload();
  }

  const newPlan = editable ? (
    <Button onClick={() => setCreating(true)} disabled={ready.length === 0}>
      New plan
    </Button>
  ) : null;

  return (
    <div className="stack">
      <LoadState loading={plans.loading && !plans.data} error={plans.error} onRetry={plans.reload} />
      <LoadState loading={false} error={forecasts.error} onRetry={forecasts.reload} />
      {plans.data && plans.data.length > 0 ? (
        <div className="toolbar">
          <Field label="Plan">
            <select className="input" value={plan?.id ?? ""} onChange={(event) => setParams({ plan: event.target.value })}>
              {plan ? null : <option value="">Choose a plan</option>}
              {plans.data.map((item) => (
                <option key={item.id} value={item.id}>
                  {planName(item)}
                </option>
              ))}
            </select>
          </Field>
          {newPlan}
          <Older onShow={plans.showOlder} />
          {plan?.status === "draft" ? <Link to={`/approvals?plan=${plan.id}`}>Open in approvals</Link> : null}
          {plan ? <Link to={`/planner/summary?run=${plan.id}`}>Summary to print</Link> : null}
        </div>
      ) : null}

      {plans.data?.length === 0 && forecasts.data ? (
        <EmptyState
          title="No plan yet"
          description={
            ready.length > 0
              ? "A plan turns a forecast, the stock count and supplier terms into order quantities."
              : "A plan needs a finished forecast. Run one first."
          }
          action={
            ready.length > 0 ? (
              newPlan
            ) : (
              <Link className="btn btn-primary" to="/forecasts">
                Go to forecasts
              </Link>
            )
          }
        />
      ) : null}

      {plans.data && wanted && !plan && !plans.loading ? <EmptyState title="That plan is not in this list" description="Choose another plan above." /> : null}

      {plan ? (
        <>
          <PlanNotices plan={plan} />
          <div className="stats">
            <Stat
              label="Order cost"
              value={formatMoney(plan.total_cost, plan.currency)}
              note={
                <>
                  <Badge tone={PLAN_TONE[plan.status]}>{plan.status}</Badge> Planned for {formatDate(plan.planning_date)}
                </>
              }
            />
            <Stat label="Lines to order" value={formatQty(plan.order_lines)} note={`of ${formatQty(plan.total_lines)} SKU and location pairs`} />
            <Stat label="Shortages expected" value={formatQty(plan.shortage_lines)} note={`Forecast #${plan.forecast_run_id}, sales up to ${formatDate(plan.forecast_cutoff)}`} />
            <Stat label="Withheld" value={formatQty(plan.withheld_lines)} note="Not enough evidence to suggest an order" />
          </div>
          <BudgetCurve
            key={`budget-${plan.id}`}
            planId={plan.id}
            onUse={editable ? (budget) => planWithBudget(plan, budget) : undefined}
          />
          <PlanLines key={plan.id} plan={plan} editable={editable} onSaved={show} />
        </>
      ) : null}

      {creating ? <NewPlan forecasts={ready} onCreated={show} onClose={() => setCreating(false)} /> : null}
    </div>
  );
}
