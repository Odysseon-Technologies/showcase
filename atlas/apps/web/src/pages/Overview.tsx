import { useState } from "react";
import { Link } from "react-router-dom";

import type { Decimal } from "../api/types";
import { Badge, DataTable, EmptyState, Field, LoadState, More, Panel, Stat } from "../components/ui";
import type { Column } from "../components/ui";
import { count, formatDate, formatMoney, formatQty, readable } from "../format";
import { useApi } from "../hooks/useApi";
import { useSignal } from "../signal";

interface ImportRow {
  batch_id: number;
  kind: string;
  filename: string | null;
  status: string;
  rows_total: number;
  rows_valid: number;
  rows_rejected: number;
  created_at: string;
}

interface Summary {
  has_data: boolean;
  as_of: string;
  location_code: string | null;
  inventory: {
    value: Decimal | null;
    currency: string;
    counted_on: string;
    age_days: number;
    is_stale: boolean;
    pairs: number;
    stale_pairs: number;
    pairs_without_price: number;
  } | null;
  plan: {
    run_id: number;
    status: string;
    revision: number;
    planning_date: string;
    is_current: boolean;
    at_risk_skus: number;
    withheld_lines: number;
    order_lines: number;
    total_cost: Decimal;
    other_currency_lines: number;
    currency: string;
    withheld: Record<string, number>;
  } | null;
  forecast: { run_id: number; cutoff: string; horizon: number; age_days: number; is_stale: boolean; is_current: boolean } | null;
  imports: ImportRow[];
  waiting_files: number;
  stale_after_days: number;
  forecast_stale_after_days: number;
}

const IMPORT_STATUS: Record<string, string> = { staged: "Uploaded", validated: "Waiting for you", committed: "Imported", rejected: "Refused" };
const IMPORT_COLUMNS: Column<ImportRow>[] = [
  { key: "kind", header: "Data", format: readable },
  { key: "filename", header: "Latest file", format: (name) => name ?? "" },
  {
    key: "status",
    header: "Status",
    cell: (row) => <Badge tone={row.status === "committed" ? "ok" : row.status === "rejected" ? "err" : "warn"}>{IMPORT_STATUS[row.status] ?? row.status}</Badge>,
  },
  { key: "rows_valid", header: "Valid rows", align: "right", format: formatQty },
  { key: "rows_rejected", header: "Problems", align: "right", format: formatQty },
  { key: "created_at", header: "Uploaded", format: formatDate },
];

/** What a person should do next, worst first. Built only from flags the API sent. */
function nextSteps({ inventory, forecast, plan, imports, waiting_files }: Summary) {
  const steps: { text: string; to: string; label: string }[] = [];
  if (!inventory) steps.push({ text: "There is no stock count.", to: "/import", label: "Import stock" });
  else if (inventory.is_stale)
    steps.push({ text: `The newest stock count is ${count(inventory.age_days, "day")} old.`, to: "/import", label: "Import stock" });
  else if (inventory.stale_pairs > 0)
    steps.push({
      text: `Stock counts too old to order from: ${formatQty(inventory.stale_pairs)} of ${formatQty(inventory.pairs)}.`,
      to: "/inventory",
      label: "See stock",
    });
  if (!forecast) steps.push({ text: "There is no finished forecast.", to: "/forecasts", label: "Run a forecast" });
  else if (forecast.is_stale)
    steps.push({ text: `The latest forecast uses sales up to ${formatDate(forecast.cutoff)}.`, to: "/forecasts", label: "Run a new forecast" });
  else if (!forecast.is_current) steps.push({ text: "Sales were imported after the latest forecast was started.", to: "/forecasts", label: "Run a new forecast" });
  if (forecast && !plan) steps.push({ text: "The forecast has no purchase plan yet.", to: "/planner", label: "Make a plan" });
  if (plan && !plan.is_current) steps.push({ text: "Data was imported after the latest plan was made.", to: "/planner", label: "Make a new plan" });
  else if (plan?.status === "draft")
    steps.push({ text: `Plan #${plan.run_id} waits for approval.`, to: `/approvals?plan=${plan.run_id}`, label: "Review plan" });
  if (waiting_files > 0) steps.push({ text: `Checked files not imported yet: ${waiting_files}.`, to: "/import", label: "Finish import" });
  const refused = imports.filter((item) => item.status === "rejected").length;
  if (refused > 0) steps.push({ text: `Files refused at their last upload: ${refused}.`, to: "/import", label: "See the problems" });
  return steps;
}

type StopState = "done" | "attention" | "open";

/** The way from a stock count to an approved plan, and how far this workspace has come. Uses the same flags as the steps. */
function stops({ inventory, forecast, plan }: Summary): { name: string; to: string; state: StopState; note: string }[] {
  const stockOld = inventory !== null && (inventory.is_stale || inventory.stale_pairs > 0);
  const forecastOld = forecast !== null && (forecast.is_stale || !forecast.is_current);
  const planOld = plan !== null && !plan.is_current;
  const approved = plan !== null && plan.is_current && plan.status !== "draft";
  return [
    { name: "Stock count", to: "/import", state: !inventory ? "open" : stockOld ? "attention" : "done", note: !inventory ? "Missing" : stockOld ? "Too old" : "Fresh" },
    { name: "Forecast", to: "/forecasts", state: !forecast ? "open" : forecastOld ? "attention" : "done", note: !forecast ? "Not made" : forecastOld ? "Out of date" : "Up to date" },
    { name: "Plan", to: "/planner", state: !plan ? "open" : planOld ? "attention" : "done", note: !plan ? "Not made" : planOld ? "Out of date" : "Up to date" },
    {
      name: "Approval",
      to: plan ? `/approvals?plan=${plan.run_id}` : "/approvals",
      state: approved ? "done" : plan && !planOld ? "attention" : "open",
      note: approved ? "Approved" : plan && !planOld ? "Waiting" : "Not yet",
    },
  ];
}

function Route({ summary }: { summary: Summary }) {
  const all = stops(summary);
  const next = all.findIndex((stop) => stop.state !== "done");
  return (
    <ol className="route" aria-label="From stock count to approved plan">
      {all.map((stop, index) => (
        <li key={stop.name} className={`route-${stop.state}`} aria-current={index === next ? "step" : undefined}>
          <Link to={stop.to}>{stop.name}</Link>
          <span>{stop.note}</span>
        </li>
      ))}
    </ol>
  );
}

function Figures({ summary }: { summary: Summary }) {
  const { inventory, plan, forecast } = summary;
  const withheld = Object.entries(plan?.withheld ?? {});
  const steps = nextSteps(summary);
  return (
    <>
      <Route summary={summary} />
      <div className="stats">
        <Stat
          label="Usable stock value"
          value={formatMoney(inventory?.value, inventory?.currency)}
          note={
            inventory
              ? `Counted ${formatDate(inventory.counted_on)}.${
                  inventory.pairs_without_price > 0 ? ` ${inventory.pairs_without_price} of ${inventory.pairs} stock positions have no price and are left out.` : ""
                }`
              : "No stock count"
          }
        />
        <Stat
          label="SKUs at risk of shortage"
          value={formatQty(plan?.at_risk_skus)}
          note={
            plan ? (
              <>
                <Link to={`/planner?plan=${plan.run_id}`}>
                  Plan #{plan.run_id}, {formatDate(plan.planning_date)}
                </Link>
                {plan.withheld_lines > 0 ? `. ${count(plan.withheld_lines, "line")} not judged` : ""}
              </>
            ) : (
              "No plan"
            )
          }
        />
        <Stat
          label="Planned order cost"
          value={formatMoney(plan?.total_cost, plan?.currency)}
          note={
            plan
              ? `${count(plan.order_lines, "line")}, ${plan.status}${
                  plan.other_currency_lines > 0 ? `. ${formatQty(plan.other_currency_lines)} in another currency are not in this cost` : ""
                }`
              : "No plan"
          }
        />
        <Stat
          label="Forecast age"
          value={forecast ? count(forecast.age_days, "day") : formatQty(null)}
          note={forecast ? <Link to={`/forecasts?run=${forecast.run_id}`}>Sales up to {formatDate(forecast.cutoff)}</Link> : "No forecast"}
        />
      </div>

      <Panel title="Next steps">
        {steps.length > 0 ? (
          <ul className="steps">
            {steps.map((step) => (
              <li key={step.text}>
                <span>{step.text}</span>
                <Link to={step.to}>{step.label}</Link>
              </li>
            ))}
          </ul>
        ) : (
          <p className="field-hint">Stock, forecast and plan are up to date.</p>
        )}
      </Panel>

      {withheld.length > 0 && plan ? (
        <Panel title="Orders withheld in the latest plan" actions={<Link to={`/planner?plan=${plan.run_id}`}>Open plan</Link>}>
          <dl className="facts">
            {withheld.map(([reason, lines]) => (
              <div key={reason}>
                <dt>{readable(reason)}</dt>
                <dd>{count(lines, "line")}</dd>
              </div>
            ))}
          </dl>
        </Panel>
      ) : null}

      <More label="Latest imported files and their problems">
        <DataTable label="Latest import of each kind" columns={IMPORT_COLUMNS} data={summary.imports} rowKey={(row) => String(row.batch_id)} />
      </More>
    </>
  );
}

export default function Overview() {
  const [location, setLocation] = useState("");
  const locations = useApi<{ items: { id: number; code: string; name: string }[] }>("/locations");
  const { data, loading, error, reload } = useApi<Summary>("/operations/summary", { location_id: location });
  const way = data?.has_data ? stops(data) : null;
  useSignal(way?.filter((stop) => stop.state === "done").length, way?.length, "steps to an approved plan are done");

  if (data && !data.has_data) {
    return (
      <EmptyState
        title="This workspace has no data yet"
        description="Import SKUs, locations, supplier terms, sales and stock. Every figure in ATLAS comes from those files."
        action={
          <Link className="btn btn-primary" to="/import">
            Import data
          </Link>
        }
      />
    );
  }
  return (
    <div className="stack">
      <div className="toolbar">
        <Field label="Location">
          <select className="input" value={location} onChange={(event) => setLocation(event.target.value)}>
            <option value="">All locations</option>
            {locations.data?.items.map((item) => (
              <option key={item.id} value={item.id}>
                {item.code} · {item.name}
              </option>
            ))}
          </select>
        </Field>
      </div>
      <LoadState loading={false} error={locations.error} onRetry={locations.reload} />
      <LoadState loading={loading && !data} error={error} onRetry={reload} />
      {data ? <Figures summary={data} /> : null}
    </div>
  );
}
