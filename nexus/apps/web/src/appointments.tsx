import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { api, availabilityPath, formatDateTime, formatTime, localDate } from "./api";
import type { Booking, BookingDetail, Hold, PublicSession, Slot } from "./api";
import { EmptyState, Icon, IconTile } from "./ui";

const eventLabels: Record<string, string> = {
  confirmed: "Appointment confirmed",
  attendance_confirmed: "Customer confirmed attendance",
  rescheduled: "Appointment rescheduled",
  cancelled: "Appointment cancelled",
};

export function AppointmentHistory({ detail }: { detail: BookingDetail }) {
  const { booking, events } = detail;
  return <section className="appointment-history" aria-label="Appointment history">
    <h3>{booking.service_name}</h3>
    <p className="muted">{formatDateTime(booking.starts_at, booking.timezone)} · {booking.resource_name}</p>
    <span className={"status " + booking.status}>{booking.status}</span>
    <small>Booking reference {booking.id}</small>
    <h4>History</h4>
    {events.length ? <ol className="appointment-events">
      {events.map((event) => <li key={event.id}>
        <strong>{eventLabels[event.kind] ?? event.kind}</strong>
        <span>{formatDateTime(event.created_at, booking.timezone)}
          {event.actor_kind === "staff" ? " · Staff" : event.actor_kind === "public_session" ? " · Customer" : ""}</span>
        {event.previous_slot_start && event.slot_start && <span>
          {formatDateTime(event.previous_slot_start, booking.timezone)}
          {" → "}{formatDateTime(event.slot_start, booking.timezone)}
        </span>}
      </li>)}
    </ol> : <p className="muted">No events available for this appointment.</p>}
  </section>;
}

export function TimeChange({ booking, hold }: { booking: Booking; hold: Hold }) {
  return <div className="time-change">
    <div><small>Current time</small><strong>{formatDateTime(booking.starts_at, booking.timezone)}</strong>
      <span>{booking.resource_name}</span></div>
    <Icon name="arrow" />
    <div><small>New time</small><strong>{formatDateTime(hold.slot.starts_at, booking.timezone)}</strong>
      <span>{hold.slot.resource_name}</span></div>
    <p>New time held until {formatTime(hold.expires_at, booking.timezone)}.</p>
  </div>;
}

type Mode = "details" | "reschedule" | "cancel";

export function Appointments({ session, latest, onChange, onClose }: {
  session: PublicSession; latest: Booking | null; onChange?: (booking: Booking) => void; onClose?: () => void;
}) {
  const [bookings, setBookings] = useState<Booking[]>([]);
  const [detail, setDetail] = useState<BookingDetail | null>(null);
  const [mode, setMode] = useState<Mode>("details");
  const [date, setDate] = useState(() => localDate(session.workspace.timezone));
  const [slots, setSlots] = useState<Slot[] | null>(null);
  const [hold, setHold] = useState<Hold | null>(null);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const recovered = Boolean(onClose);
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    if (recovered) heading.current?.focus();
  }, [recovered]);
  const token = session.access_token;
  const base = "/public/sessions/" + session.id;

  useEffect(() => {
    let active = true;
    api<Booking[]>(base + "/bookings", token)
      .then((result) => { if (active) setBookings(result); })
      .catch((failure: Error) => { if (active) setError(failure.message); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [base, latest, token]);

  async function run(task: () => Promise<void>) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await task();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "The appointment could not be updated.");
    } finally {
      setBusy(false);
    }
  }

  function selectMode(next: Mode) {
    setMode(next);
    setSlots(null);
    setHold(null);
    setError("");
    setNotice("");
  }

  function bookingPath(id: string) {
    return base + "/bookings/" + id;
  }

  function showDetail(id: string) {
    selectMode("details");
    void run(async () => setDetail(await api<BookingDetail>(bookingPath(id), token)));
  }

  function checkTimes(event: FormEvent, booking: Booking) {
    event.preventDefault();
    setHold(null);
    setSlots(null);
    void run(async () => {
      setSlots(await api<Slot[]>(availabilityPath(base, booking.service_id, date), token));
    });
  }

  function holdTime(booking: Booking, slot: Slot) {
    void run(async () => {
      setHold(await api<Hold>(bookingPath(booking.id) + "/reschedule/holds", token, {
        resource_id: slot.resource_id, starts_at: slot.starts_at, version: booking.version,
      }));
      setSlots(null);
    });
  }

  function confirmChange(booking: Booking, action: "cancel" | "reschedule") {
    if (action === "reschedule" && hold === null) return;
    const suffix = action === "cancel" ? "/cancel" : "/reschedule/confirmations/" + hold?.confirmation_token;
    const body = action === "cancel" ? { approved: true, version: booking.version } : { approved: true };
    void run(async () => {
      const updated = await api<Booking>(bookingPath(booking.id) + suffix, token, body);
      setBookings((current) => current.map((item) => item.id === updated.id ? updated : item));
      onChange?.(updated);
      setDetail(null);
      selectMode("details");
      setNotice(action === "cancel" ? "Appointment cancelled." : "Appointment rescheduled.");
      setDetail(await api<BookingDetail>(bookingPath(updated.id), token));
    });
  }

  const selected = detail?.booking;
  const canManage = selected?.status === "confirmed" && Date.parse(selected.starts_at) > Date.now();

  return <section className="panel appointments-panel" aria-labelledby={recovered ? "recovered-appointments-heading" : "appointments-heading"}>
    <div className="section-head"><IconTile name="calendar" /><div>
      <h2 id={recovered ? "recovered-appointments-heading" : "appointments-heading"}
        ref={heading} tabIndex={-1}>{recovered ? "Recovered bookings" : "Your appointments"}</h2>
      <p>{recovered ? "Email verified for this workspace." : "Manage bookings made in this session."}</p>
    </div><div className="actions"><button disabled={busy} onClick={() => void run(async () => {
      setBookings(await api<Booking[]>(base + "/bookings", token));
      if (selected) {
        setDetail(await api<BookingDetail>(bookingPath(selected.id), token));
        selectMode("details");
      }
    })}><Icon name="refresh" />Refresh appointments</button>
      {onClose && <button type="button" onClick={onClose} disabled={busy}>Close</button>}
    </div></div>
    {loading && <p role="status">Loading appointments…</p>}
    {!loading && bookings.length === 0 && !error && <EmptyState icon="calendar">
      <strong>No appointments found.</strong>
      <p>{recovered ? "No bookings in this workspace match this email address." :
        "Appointments you confirm in this session will appear here."}</p>
    </EmptyState>}
    {bookings.length > 0 && <ul className="appointment-list" aria-label="Appointments">
      {bookings.map((booking) => <li key={booking.id}>
        <div><strong>{booking.service_name}</strong>
          <small>{formatDateTime(booking.starts_at, booking.timezone)} · {booking.resource_name}</small></div>
        <span className={"status " + booking.status}>{booking.status}</span>
        <button type="button" disabled={busy} aria-pressed={selected?.id === booking.id}
          onClick={() => showDetail(booking.id)}>View appointment</button>
      </li>)}
    </ul>}
    {selected && detail && <div className="detail">
      <AppointmentHistory detail={detail} />
      {canManage && mode === "details" && <div className="actions">
        <button className="primary" disabled={busy} onClick={() => selectMode("reschedule")}>Reschedule</button>
        <button className="danger" disabled={busy} onClick={() => selectMode("cancel")}>Cancel appointment</button>
      </div>}
      {canManage && mode === "cancel" && <div className="change-form">
        <h4>Cancel this appointment?</h4>
        <p>The reserved time will be released.</p>
        <div className="actions">
          <button className="danger" disabled={busy} onClick={() => confirmChange(selected, "cancel")}>Confirm cancellation</button>
          <button disabled={busy} onClick={() => selectMode("details")}>Keep appointment</button>
        </div>
      </div>}
      {canManage && mode === "reschedule" && <div className="change-form">
        <h4>Choose a new time</h4>
        <p>Your current booking stays in place until you confirm the change.</p>
        {!hold && <form className="filters" onSubmit={(event) => checkTimes(event, selected)}>
          <label>New date<input type="date" required min={localDate(selected.timezone)} value={date} disabled={busy}
            onChange={(event) => { setDate(event.target.value); setSlots(null); }} /></label>
          <button className="primary" disabled={busy}>Find new times</button>
        </form>}
        {slots?.length === 0 && <p role="status">No available times on this date.</p>}
        {slots && slots.length > 0 && <ul className="slots" aria-label="Reschedule times">
          {slots.map((slot) => <li key={slot.resource_id + slot.starts_at}>
            <div><strong>{formatTime(slot.starts_at, selected.timezone)}</strong><small>{slot.resource_name}</small></div>
            <button disabled={busy} onClick={() => holdTime(selected, slot)}>Hold {formatTime(slot.starts_at, selected.timezone)}</button>
          </li>)}
        </ul>}
        {hold && <div className="detail">
          <TimeChange booking={selected} hold={hold} />
          <button className="primary" disabled={busy} onClick={() => confirmChange(selected, "reschedule")}>Confirm reschedule</button>
        </div>}
        <button disabled={busy} onClick={() => selectMode("details")}>Back to details</button>
      </div>}
    </div>}
    {busy && <p role="status">Updating appointments…</p>}
    {error && <p role="alert" className="error">{error}</p>}
    {notice && <p className="appointment-notice" role="status">{notice}</p>}
  </section>;
}
