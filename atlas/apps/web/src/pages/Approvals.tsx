import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { apiDownload, apiPost } from "../api/client";
import type { HistoryEvent, Plan } from "../api/types";
import { useAuth } from "../auth";
import { Dialog } from "../components/Dialog";
import { Badge, Button, DataTable, EmptyState, LoadState, Older, Panel, Stat } from "../components/ui";
import type { Column } from "../components/ui";
import { count, DATE_LOCALE, formatDate, formatMoney, formatQty } from "../format";
import { useAction } from "../hooks/useAction";
import { useApi, useLatest } from "../hooks/useApi";
import { PLAN_TONE } from "../planLabels";
import { can } from "../roles";
import { useSignal } from "../signal";

const time = new Intl.DateTimeFormat(DATE_LOCALE, { dateStyle: "medium", timeStyle: "short" });

/** One sentence per audit event. An action this page does not know is shown by its own name. */
function describe({ action, detail }: HistoryEvent): string {
  switch (action) {
    case "plan.created":
      return "Created the plan";
    case "plan.revised":
      return `Opened revision ${String(detail.revision)} from plan #${String(detail.from_run_id)}`;
    case "line.overridden":
      return `Changed ${String(detail.sku_code)} at ${String(detail.location_code)} from ${String(detail.from_qty)} to ${String(detail.to_qty)}: ${String(detail.reason)}`;
    case "plan.approved":
      return `Approved revision ${String(detail.revision)}`;
    case "plan.superseded":
      return `Replaced by plan #${String(detail.by_run_id)}`;
    case "plan.exported":
      return `Exported ${String(detail.rows)} order lines`;
    case "plan.moves_exported":
      return `Exported ${String(detail.rows)} stock moves`;
    default:
      return action;
  }
}

/** Why this person cannot approve the plan now, or null. The API checks again. */
function blocker(plan: Plan, userId: number | undefined, history: HistoryEvent[] | null): string | null {
  if (!plan.is_current) return "New data was imported after this plan was made. It needs a new plan from current data.";
  if (plan.created_by_user_id === userId) return "You made this plan, so someone else must approve it.";
  if (plan.scenario_created_by_user_id === userId) return "You chose the settings of this plan, so someone else must approve it.";
  if (history?.some((event) => event.action === "line.overridden" && event.actor_id === userId)) return "You changed this plan, so someone else must approve it.";
  return null;
}

function Detail({ plan, onChanged }: { plan: Plan; onChanged: () => void }) {
  const { me } = useAuth();
  const history = useApi<HistoryEvent[]>(`/recommendation-runs/${plan.id}/history`);
  const approve = useAction();
  const download = useAction();
  const [confirming, setConfirming] = useState(false);
  const blocked = blocker(plan, me?.user_id, history.data);
  const approver = can(me?.role, "approve_plan");
  const close = () => {
    approve.clear();
    setConfirming(false);
  };

  return (
    <Panel
      title={`Plan #${plan.id}, revision ${plan.revision}`}
      actions={
        <div className="toolbar">
          <Link to={`/planner?plan=${plan.id}`}>See every line</Link>
          {plan.status === "draft" && approver ? (
            <Button disabled={blocked !== null} onClick={() => setConfirming(true)}>
              Approve
            </Button>
          ) : null}
          {plan.status === "approved" && can(me?.role, "export_plan") ? (
            <Button
              disabled={download.busy}
              onClick={() =>
                void download.run(async () => {
                  await apiDownload(`/recommendation-runs/${plan.id}/export.csv`, `plan-${plan.id}.csv`);
                  history.reload();
                })
              }
            >
              {download.busy ? "Preparing…" : "Export CSV"}
            </Button>
          ) : null}
          {plan.status === "approved" && plan.params.move_days !== null && can(me?.role, "export_plan") ? (
            <Button
              variant="secondary"
              disabled={download.busy}
              onClick={() =>
                void download.run(async () => {
                  await apiDownload(`/recommendation-runs/${plan.id}/moves.csv`, `stock-moves-${plan.id}.csv`);
                  history.reload();
                })
              }
            >
              Export stock moves
            </Button>
          ) : null}
        </div>
      }
    >
      {plan.status === "draft" && approver && blocked ? (
        <div className="notice notice-warn" role="status">
          <p>{blocked}</p>
        </div>
      ) : null}
      {download.error ? (
        <div className="notice notice-err" role="alert">
          <p>{download.error}</p>
        </div>
      ) : null}
      <div className="stats">
        <Stat label="Order cost" value={formatMoney(plan.total_cost, plan.currency)} note={plan.other_currency_lines > 0 ? `Plus ${count(plan.other_currency_lines, "line")} in other currencies` : plan.params.budget === null ? "No budget limit" : `Budget ${formatMoney(plan.params.budget, plan.currency)}`} />
        <Stat label="Lines to order" value={formatQty(plan.order_lines)} note={`${formatQty(plan.withheld_lines)} withheld`} />
        <Stat label="Shortages expected" value={formatQty(plan.shortage_lines)} />
        <Stat label="Planned for" value={formatDate(plan.planning_date)} note={`Sales up to ${formatDate(plan.forecast_cutoff)}`} />
      </div>
      <h3 className="subhead">History</h3>
      {history.data ? (
        <ol className="timeline">
          {history.data.map((event, index) => (
            <li key={index}>
              <span>{describe(event)}</span>
              <small>
                {event.actor ?? "Unknown user"}, <time dateTime={event.at}>{time.format(new Date(event.at))}</time>
              </small>
            </li>
          ))}
        </ol>
      ) : (
        <LoadState loading={history.loading} error={history.error} onRetry={history.reload} />
      )}

      {confirming ? (
        <Dialog title="Approve this plan?" onClose={close}>
          <div className="form">
            <p>
              {count(plan.order_lines, "order line")} for {formatMoney(plan.total_cost, plan.currency)}. After approval the plan can be exported. ATLAS sends
              nothing to suppliers.
            </p>
            {approve.error ? (
              <div className="notice notice-err" role="alert">
                <p>{approve.error}</p>
                <Button
                  onClick={() => {
                    close();
                    history.reload();
                    onChanged();
                  }}
                >
                  Load the current plan
                </Button>
              </div>
            ) : null}
            <Button
              disabled={approve.busy}
              onClick={() =>
                void approve
                  .run(async () => {
                    await apiPost(`/recommendation-runs/${plan.id}/approve`, { version: plan.version });
                  })
                  .then((done) => {
                    if (!done) return;
                    close();
                    history.reload();
                    onChanged();
                  })
              }
            >
              {approve.busy ? "Approving…" : "Approve plan"}
            </Button>
          </div>
        </Dialog>
      ) : null}
    </Panel>
  );
}

export default function Approvals() {
  const [params, setParams] = useSearchParams();
  const plans = useLatest<Plan>("/recommendation-runs");
  const wanted = params.get("plan");
  const plan = plans.data?.find((item) => String(item.id) === wanted) ?? (wanted ? undefined : (plans.data?.find((item) => item.status === "draft") ?? plans.data?.[0]));
  useSignal(plan ? plan.total_lines - plan.withheld_lines : null, plan?.total_lines, `lines of plan #${plan?.id} have enough data to decide`);

  const columns: Column<Plan>[] = [
    {
      key: "id",
      header: "Plan",
      cell: (item) => (
        <button type="button" className="link" aria-current={item.id === plan?.id} onClick={() => setParams({ plan: String(item.id) })}>
          #{item.id} {item.scenario_name}
        </button>
      ),
    },
    { key: "revision", header: "Revision", align: "right" },
    {
      key: "status",
      header: "Status",
      cell: (item) => (
        <>
          <Badge tone={PLAN_TONE[item.status]}>{item.status}</Badge> {!item.is_current && item.status === "draft" ? <Badge tone="err">out of date</Badge> : null}
        </>
      ),
    },
    { key: "order_lines", header: "Lines", align: "right", format: formatQty },
    { key: "total_cost", header: "Plan cost", align: "right", cell: (item) => formatMoney(item.total_cost, item.currency) },
    { key: "created_by", header: "Made by", format: (email) => email ?? "Unknown user" },
    { key: "created_at", header: "Made on", format: formatDate },
  ];

  return (
    <div className="stack">
      <LoadState loading={plans.loading && !plans.data} error={plans.error} onRetry={plans.reload} />
      {plans.data ? (
        <DataTable
          label="Plans"
          columns={columns}
          data={plans.data}
          rowKey={(item) => String(item.id)}
          emptyState={
            <EmptyState
              title="No plan to approve"
              description="Plans appear here as soon as someone creates one."
              action={
                <Link className="btn btn-secondary" to="/planner">
                  Go to the planner
                </Link>
              }
            />
          }
        />
      ) : null}
      <Older onShow={plans.showOlder} />
      {plans.data && wanted && !plan && !plans.loading ? <EmptyState title="That plan is not in this list" description="Choose another plan above." /> : null}
      {plan ? <Detail key={plan.id} plan={plan} onChanged={plans.reload} /> : null}
    </div>
  );
}
