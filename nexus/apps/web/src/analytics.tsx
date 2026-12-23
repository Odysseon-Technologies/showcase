import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { api, formatDateTime, localDate } from "./api";
import { CobaltLinework } from "./cobalt-linework";
import "./staff-analytics.css";

type Data = {
  start: string; end: string; timezone: string;
  measures: Record<string, number | null>;
  booking_actions: Record<string, number>;
  model: Record<string, number | null>;
};
type Run = {
  id: string; model: string; prompt_version: string; created_at: string;
  report: { passed: number; total: number; factual_correct: number; factual_total: number; median_latency_ms: number };
};

function datePath(first: string, last: string) {
  return "/analytics?" + new URLSearchParams({ start: first, end: last });
}

function show(value: number | null, unit = "") {
  return value === null ? "Unavailable" : new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 }).format(value) + unit;
}

export function Analytics({ token, timezone }: { token: string; timezone: string }) {
  const today = localDate(timezone);
  const [start, setStart] = useState(today);
  const [end, setEnd] = useState(today);
  const [data, setData] = useState<Data | null>(null);
  const [runs, setRuns] = useState<Run[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(true);

  useEffect(() => {
    let active = true;
    Promise.all([api<Data>(datePath(today, today), token), api<Run[]>("/evaluation", token)])
      .then(([metrics, evaluations]) => { if (active) { setData(metrics); setRuns(evaluations); } })
      .catch((failure: Error) => { if (active) setError(failure.message); })
      .finally(() => { if (active) setBusy(false); });
    return () => { active = false; };
  }, [today, token]);

  function apply(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    void api<Data>(datePath(start, end), token).then(setData).catch((failure: Error) => setError(failure.message))
      .finally(() => setBusy(false));
  }

  const activity = data ? [
    { label: "New enquiries", count: data.measures.new_enquiries ?? 0 },
    { label: "Bookings confirmed", count: data.measures.bookings_confirmed ?? 0 },
    { label: "Escalations", count: data.measures.escalation_requests ?? 0 },
  ] : [];
  const largest = Math.max(1, ...activity.map((item) => item.count));

  return <section className="staff-analytics" aria-labelledby="analytics-heading">
    <div className="staff-analytics-hero"><CobaltLinework className="staff-analytics-linework" />
      <div><span className="today-overline">STAFF / RECORDED EVIDENCE</span>
        <h1 id="analytics-heading">Analytics and evaluation</h1>
        <p>Recorded workspace activity · {timezone.replaceAll("_", " ")}</p></div>
    </div>
    <form className="filters" onSubmit={apply}>
      <label>From<input type="date" required max={end} value={start} onChange={(event) => setStart(event.target.value)} /></label>
      <label>Through<input type="date" required min={start} max={today} value={end} onChange={(event) => setEnd(event.target.value)} /></label>
      <button className="primary" disabled={busy}>Apply dates</button>
    </form>
    {busy && <p role="status">Loading analytics…</p>}
    {error && <p role="alert" className="error">{error}</p>}
    {data && <>
      <p className="muted">{data.start} through {data.end}, inclusive</p>
      <figure className="activity-summary">
        <figcaption>Workspace activity <span>Count for selected dates</span></figcaption>
        {activity.map((item) => <div className="activity-row" key={item.label}>
          <span>{item.label}</span>
          <meter aria-label={item.label} min={0} max={largest} value={item.count} />
          <strong>{show(item.count)}</strong>
        </div>)}
      </figure>
      <dl className="metrics staff-analytics-metrics">
        <div><dt>Active conversations</dt><dd>{show(data.measures.active_conversations)}</dd></div>
        <div><dt>Median first response</dt><dd>{show(data.measures.median_first_response_seconds, " s")}</dd>
          <small>{data.measures.responded_enquiries} of {data.measures.new_enquiries} new enquiries received a reply.</small></div>
        <div><dt>Bookings rescheduled</dt><dd>{show(data.measures.bookings_rescheduled)}</dd></div>
        <div><dt>Bookings cancelled</dt><dd>{show(data.measures.bookings_cancelled)}</dd></div>
        <div><dt>Failed booking actions</dt><dd>{data.booking_actions.failures} / {data.booking_actions.attempts}</dd></div>
        <div><dt>Failed model calls</dt><dd>{data.model.failures} / {data.model.attempts}</dd></div>
        <div><dt>Median successful model latency</dt><dd>{show(data.model.median_success_ms, " ms")}</dd></div>
        <div><dt>Reported model tokens</dt><dd>{show(data.model.reported_prompt_tokens)} input</dd>
          <small>{show(data.model.reported_completion_tokens)} output · {data.model.token_reporting_calls} calls reported both.</small></div>
      </dl>
    </>}
    <div className="detail staff-analytics-evaluation"><h4>Model evaluation</h4>
      {runs.length ? <ul className="sources">{runs.map((run) => <li key={run.id}>
        {run.model} · {run.prompt_version} · {formatDateTime(run.created_at, timezone)} · {run.report.passed}/{run.report.total}
        {" cases passed · "}{run.report.factual_correct}/{run.report.factual_total} factual · median {run.report.median_latency_ms} ms
      </li>)}</ul> : <p>No recorded model evaluation runs for this workspace.</p>}
      <p>These cases use synthetic fixtures.</p>
    </div>
  </section>;
}
