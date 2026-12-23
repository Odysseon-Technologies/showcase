import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { api, formatDateTime, localDate } from "./api";
import type { Booking, PublicSession, Service } from "./api";
import { Icon, IconTile } from "./ui";
import { CobaltLinework } from "./cobalt-linework";
import "./staff-waitlist.css";

type OfferStatus = "offered" | "claimed" | "passed" | "expired" | "delivery_failed";
type Entry = {
  id: string; email: string; service_name: string; date_from: string; date_until: string;
  period: "any" | "morning" | "afternoon"; closed_at: string | null;
  offer_status: OfferStatus | null; sent_at: string | null; starts_at: string | null;
};
type Offer = Pick<Booking, "service_name" | "starts_at" | "resource_name" | "timezone"> & {
  status: OfferStatus; expires_at: string;
};

const labels = {
  any: "Any time", morning: "Morning", afternoon: "Afternoon",
  offered: "Offered", claimed: "Claimed", passed: "Passed", expired: "Expired", delivery_failed: "Email failed",
};

function preference(entry: Entry) {
  const date = (value: string) => new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeZone: "UTC" })
    .format(new Date(value + "T00:00:00Z"));
  return (entry.date_from === entry.date_until ? date(entry.date_from) :
    date(entry.date_from) + " – " + date(entry.date_until)) + " · " + labels[entry.period];
}

export function CustomerWaitlist({ session, onClose }: { session: PublicSession; onClose: () => void }) {
  const [services, setServices] = useState<Service[]>([]);
  const [entries, setEntries] = useState<Entry[]>([]);
  const [start, setStart] = useState(() => localDate(session.workspace.timezone));
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const title = useRef<HTMLHeadingElement>(null);
  const base = "/public/sessions/" + session.id;
  const token = session.access_token;
  const today = localDate(session.workspace.timezone);

  useEffect(() => {
    title.current?.focus();
    let active = true;
    Promise.all([api<Service[]>(base + "/services", token), api<Entry[]>(base + "/waitlist", token)])
      .then(([catalogue, requests]) => { if (active) { setServices(catalogue); setEntries(requests); } })
      .catch((failure: Error) => { if (active) setError(failure.message); })
      .finally(() => { if (active) setBusy(false); });
    return () => { active = false; };
  }, [base, token]);

  async function update(path: string, body: object, message: string) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await api(path, token, body);
      setEntries(await api<Entry[]>(base + "/waitlist", token));
      setNotice(message);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "The request could not be completed.");
    } finally {
      setBusy(false);
    }
  }

  function join(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    void update(base + "/waitlist", {
      service_id: data.get("service"), date_from: start, date_until: data.get("end"),
      period: data.get("period"), consent: data.has("consent"),
    }, "You’re on the waitlist. We’ll email you if a matching appointment opens.");
  }

  return <section className="panel recovery-panel" aria-labelledby="waitlist-heading">
    <div className="section-head"><IconTile name="clock" /><div>
      <h2 id="waitlist-heading" ref={title} tabIndex={-1}>Appointment waitlist</h2>
      <p>Choose when you’re available. We’ll email you an offer if a matching booking is cancelled.</p>
    </div><button type="button" onClick={onClose} disabled={busy}>Close</button></div>
    <form className="waitlist-form" onSubmit={join}>
      <label>Service<select name="service" disabled={busy || !services.length} required>
        {services.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
      </select></label>
      <div className="waitlist-dates">
        <label>Earliest date<input type="date" min={today} value={start} required disabled={busy}
          onChange={(event) => setStart(event.target.value)} /></label>
        <label>Latest date<input type="date" name="end" min={start} defaultValue={today} required disabled={busy} /></label>
      </div>
      <label>Preferred time<select name="period" disabled={busy}>
        <option value="any">Any time</option><option value="morning">Morning · before noon</option>
        <option value="afternoon">Afternoon · noon or later</option>
      </select></label>
      <label className="checkbox"><input type="checkbox" name="consent" disabled={busy} required />
        Email me about openings that match this request.
      </label>
      <button className="primary" disabled={busy || !services.length}>Join waitlist</button>
    </form>
    {error && <p role="alert" className="error">{error}</p>}
    {notice && <p role="status" className="appointment-notice">{notice}</p>}
    {entries.length > 0 && <div className="waitlist-requests"><h3>Your requests</h3>
      <ul className="appointment-list">
        {entries.map((entry) => <li key={entry.id}>
          <div><strong>{entry.service_name}</strong><small>{preference(entry)}</small></div>
          <span className="status">{requestState(entry, today)}</span>
          {!entry.closed_at && entry.date_until >= today && entry.offer_status !== "offered" &&
            <button disabled={busy} onClick={() => void update(base + "/waitlist/" + entry.id + "/leave", {},
              "Waitlist request removed.")}>Leave waitlist</button>}
        </li>)}
      </ul>
    </div>}
  </section>;
}

function requestState(entry: Entry, today: string) {
  if (entry.offer_status === "claimed") return "Claimed";
  if (entry.closed_at || entry.date_until < today) return "Closed";
  if (entry.offer_status === "offered") return entry.sent_at ? "Offer sent" : "Email queued";
  return "Waiting";
}

export function StaffWaitlist({ token, timezone }: { token: string; timezone: string }) {
  const [data, setData] = useState<{ entries: Entry[]; summary: { waiting: number; offered: number; recovered: number } }>();
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState("");
  const [filter, setFilter] = useState<"all" | "waiting" | "offered" | "claimed" | "closed">("all");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const today = localDate(timezone);

  async function load(signal: { active: boolean }) {
    setBusy(true);
    setError("");
    try {
      const next = await api<NonNullable<typeof data>>("/waitlist", token);
      if (signal.active) setData(next);
    } catch (failure) {
      if (signal.active) setError(failure instanceof Error ? failure.message : "The waitlist could not be loaded.");
    } finally {
      if (signal.active) setBusy(false);
    }
  }

  useEffect(() => {
    const signal = { active: true };
    void load(signal);
    return () => { signal.active = false; };
  }, [token]);

  const entries = data?.entries ?? [];
  const state = (entry: Entry) => requestState(entry, today);
  const filtered = entries.filter((entry) => {
    const current = state(entry);
    return filter === "all" || (filter === "waiting" && current === "Waiting") ||
      (filter === "offered" && (current === "Offer sent" || current === "Email queued")) ||
      (filter === "claimed" && current === "Claimed") || (filter === "closed" && current === "Closed");
  });
  const selected = filtered.find((entry) => entry.id === selectedId) ?? filtered[0];
  const filters = [
    { key: "all", label: "All", count: entries.length },
    { key: "waiting", label: "Waiting", count: entries.filter((entry) => state(entry) === "Waiting").length },
    { key: "offered", label: "Offer active", count: entries.filter((entry) => ["Offer sent", "Email queued"].includes(state(entry))).length },
    { key: "claimed", label: "Claimed", count: entries.filter((entry) => state(entry) === "Claimed").length },
    { key: "closed", label: "Closed", count: entries.filter((entry) => state(entry) === "Closed").length },
  ] as const;

  return <section className="staff-waitlist" aria-labelledby="staff-waitlist-heading">
    <div className="staff-waitlist-hero">
      <CobaltLinework className="staff-waitlist-linework" />
      <div><span className="today-overline">STAFF / APPOINTMENT DEMAND</span>
        <h1 id="staff-waitlist-heading">Waitlist</h1>
        <p>Follow each request from waiting to offer and claim.</p></div>
      <button disabled={busy} onClick={() => void load({ active: true })}><Icon name="refresh" />Refresh waitlist</button>
    </div>
    {busy && <p role="status">Loading waitlist…</p>}
    {error && <p className="error" role="alert">{error}</p>}
    {data && <>
      <dl className="waitlist-metrics staff-waitlist-metrics">
        <div><dt>Waiting</dt><dd>{data.summary.waiting}</dd></div>
        <div><dt>Active offers</dt><dd>{data.summary.offered}</dd></div>
        <div><dt>Cancelled slots filled</dt><dd>{data.summary.recovered}</dd></div>
      </dl>
      <nav className="staff-waitlist-filters" aria-label="Waitlist status filters">
        {filters.map((item) => <button key={item.key} type="button" aria-pressed={filter === item.key}
          onClick={() => { setFilter(item.key); setSelectedId(null); }}><span>{item.label}</span><strong>{item.count}</strong></button>)}
      </nav>
      {entries.length === 0 ? <p className="staff-waitlist-empty">No waitlist requests yet.</p> :
        <div className="staff-waitlist-layout">
          <div className="staff-waitlist-queue">
            <h2>Requests <span>{filtered.length}</span></h2>
            {filtered.length === 0 ? <p>No requests with this status.</p> : <ul aria-label="Waitlist requests">
              {filtered.map((entry) => <li key={entry.id}>
                <button type="button" aria-pressed={entry.id === selected?.id} onClick={() => setSelectedId(entry.id)}>
                  <span><strong>{entry.service_name}</strong><small>{entry.email}</small><small>{preference(entry)}</small></span>
                  <em>{state(entry)}</em>
                </button>
              </li>)}
            </ul>}
          </div>
          {selected && <section className="staff-waitlist-detail" aria-label="Selected waitlist request">
            <span className="staff-waitlist-detail-label">REQUEST DETAIL</span>
            <h2>{selected.service_name}</h2>
            <p>{selected.email}</p>
            <dl>
              <div><dt>Status</dt><dd>{state(selected)}</dd></div>
              <div><dt>Available</dt><dd>{preference(selected)}</dd></div>
              <div><dt>Latest offer</dt><dd>{selected.offer_status ? labels[selected.offer_status] : "No offer yet"}</dd></div>
              {selected.starts_at && <div><dt>Appointment time</dt><dd>{formatDateTime(selected.starts_at, timezone)}</dd></div>}
              {selected.sent_at && <div><dt>Email sent</dt><dd>{formatDateTime(selected.sent_at, timezone)}</dd></div>}
            </dl>
            <p className="staff-waitlist-note">Offers are held for up to 10 minutes. A booking appears in Schedule only after the customer confirms it.</p>
          </section>}
        </div>}
    </>}
  </section>;
}

const offerPath = "/public/waitlist/offers";

export function WaitlistOffer({ code, workspace, onClose }: { code: string; workspace: string; onClose: () => void }) {
  const [offer, setOffer] = useState<Offer>();
  const [booking, setBooking] = useState<Booking>();
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState("");
  const heading = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    heading.current?.focus();
    let active = true;
    api<Offer>(offerPath + "/review", undefined, { workspace, code })
      .then((result) => { if (active) setOffer(result); })
      .catch((failure: Error) => { if (active) setError(failure.message); })
      .finally(() => { if (active) setBusy(false); });
    return () => { active = false; };
  }, [workspace, code]);

  async function respond(action: "claim" | "pass") {
    setBusy(true);
    setError("");
    try {
      if (action === "claim") {
        setBooking(await api<Booking>(offerPath + "/claim", undefined, { workspace, code, approved: true }));
      } else {
        await api(offerPath + "/pass", undefined, { workspace, code });
      }
      setOffer((current) => current && { ...current, status: action === "claim" ? "claimed" : "passed" });
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "The offer could not be updated.");
    } finally {
      setBusy(false);
    }
  }

  return <section className="panel recovery-panel" aria-labelledby="offer-heading">
    <div className="section-head"><IconTile name="calendar" /><div>
      <h2 id="offer-heading" ref={heading} tabIndex={-1}>Waitlist offer</h2>
      {offer && <p>{offer.service_name} · {offer.resource_name}</p>}
    </div><button type="button" onClick={onClose} disabled={busy}>Close</button></div>
    {offer && <div className="detail">
      <strong>{formatDateTime(offer.starts_at, offer.timezone)}</strong>
      {offer.status === "offered" && <>
        <p>Held until {formatDateTime(offer.expires_at, offer.timezone)}.</p>
        <div className="actions">
          <button className="primary" disabled={busy} onClick={() => void respond("claim")}>Confirm appointment</button>
          <button disabled={busy} onClick={() => void respond("pass")}>Pass on offer</button>
        </div>
      </>}
      {offer.status === "claimed" && <div role="status"><h3>Booking confirmed</h3>
        {booking && <p>Booking reference {booking.id}</p>}
        <p>Use Find my bookings to manage this appointment.</p></div>}
      {offer.status === "passed" && <p role="status">You passed on this offer.</p>}
      {(offer.status === "expired" || offer.status === "delivery_failed") &&
        <p role="status">This offer is no longer available.</p>}
    </div>}
    {busy && <p role="status">Loading offer…</p>}
    {error && <p role="alert" className="error">{error}</p>}
  </section>;
}
