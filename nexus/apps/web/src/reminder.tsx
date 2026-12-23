import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { api, formatDateTime, formatTime, localDate } from "./api";
import type { Booking, Hold, Slot, Workspace } from "./api";
import { TimeChange } from "./appointments";
import { BookingRecovery } from "./recovery";
import { Icon } from "./ui";

export type ReminderAction = "confirm" | "reschedule" | "cancel";
export type ReminderLink = { code: string; workspace: string; action: ReminderAction };
const base = "/public/appointment-reminders";

export function AppointmentReminder({ link, workspace, onClose }: {
  link: ReminderLink; workspace: Workspace; onClose: () => void;
}) {
  const [booking, setBooking] = useState<Booking>();
  const [action, setAction] = useState(link.action);
  const [date, setDate] = useState(() => localDate(workspace.timezone));
  const [slots, setSlots] = useState<Slot[] | null>(null);
  const [hold, setHold] = useState<Hold | null>(null);
  const [complete, setComplete] = useState<"rescheduled" | "cancelled" | null>(null);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState("");
  const [recover, setRecover] = useState(false);
  const title = useRef<HTMLHeadingElement>(null);
  const proof = { workspace: link.workspace, code: link.code };

  useEffect(() => {
    title.current?.focus();
    let active = true;
    api<Booking>(base + "/review", undefined, { workspace: link.workspace, code: link.code })
      .then((result) => { if (active) setBooking(result); })
      .catch((failure: Error) => { if (active) setError(failure.message); })
      .finally(() => { if (active) setBusy(false); });
    return () => { active = false; };
  }, [link.workspace, link.code]);

  async function run(task: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await task();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "The appointment could not be updated.");
    } finally {
      setBusy(false);
    }
  }

  function select(next: ReminderAction) {
    setAction(next);
    setHold(null);
    setSlots(null);
    setError("");
  }

  function changeDate(event: FormEvent) {
    event.preventDefault();
    void run(async () => setSlots(await api<Slot[]>(base + "/availability", undefined, { ...proof, date })));
  }

  function reserve(slot: Slot) {
    void run(async () => {
      setHold(await api<Hold>(base + "/reschedule/hold", undefined, {
        ...proof, resource_id: slot.resource_id, starts_at: slot.starts_at,
      }));
      setSlots(null);
    });
  }

  function save() {
    void run(async () => {
      const path = action === "reschedule" ? "/reschedule/confirm" : "/" + action;
      const body = { ...proof, approved: true, ...(action === "reschedule" ? {
        confirmation_token: hold?.confirmation_token,
      } : {}) };
      setBooking(await api<Booking>(base + path, undefined, body));
      if (action === "reschedule") setComplete("rescheduled");
      if (action === "cancel") setComplete("cancelled");
    });
  }

  if (recover) return <BookingRecovery workspace={workspace} purpose="bookings" onClose={onClose} />;

  return <section className="panel reminder-panel" aria-labelledby="reminder-heading">
    <div className="reminder-heading">
      <div><h1 ref={title} tabIndex={-1} id="reminder-heading">Review your appointment</h1><p>{workspace.name}</p></div>
      <button type="button" onClick={onClose}>Back to workspace</button>
    </div>
    {booking && <div className="reminder-layout">
      <div className="reminder-summary">
        <Icon name="calendar" />
        <h2>{booking.service_name}</h2>
        <p>{formatDateTime(booking.starts_at, booking.timezone)}</p>
        <p>{booking.resource_name}</p>
        <small>Booking reference {booking.id}</small>
      </div>
      <div className="reminder-controls">
        {complete ? <div role="status">
          <h2>{complete === "rescheduled" ? "Appointment rescheduled" : "Appointment cancelled"}</h2>
          <p>{complete === "rescheduled" ? "Your booking reference stays the same." : "Your previous time has been released."}</p>
        </div> : <>
          <div role="group" aria-label="Appointment actions" className="reminder-nav">
            <button disabled={busy} aria-pressed={action === "confirm"} onClick={() => select("confirm")}>Keep time</button>
            <button disabled={busy} aria-pressed={action === "reschedule"} onClick={() => select("reschedule")}>Change time</button>
            <button disabled={busy} aria-pressed={action === "cancel"} onClick={() => select("cancel")}>Cancel</button>
          </div>
          {action === "confirm" && <div className="reminder-action">
            {booking.attendance_confirmed_at ?
              <p role="status" className="appointment-notice"><Icon name="check" />Attendance confirmed</p> :
              <><p>Let the team know you’ll attend at this time.</p>
                <button className="primary" disabled={busy} onClick={save}>Confirm attendance</button></>}
          </div>}
          {action === "cancel" && <div className="reminder-action">
            <h2>Cancel this appointment?</h2>
            <p>We’ll release the time so someone else can book it.</p>
            <button className="danger" disabled={busy} onClick={save}>Confirm cancellation</button>
          </div>}
          {action === "reschedule" && <div className="reminder-action">
            {!hold ? <>
              <p>Your current booking stays in place while you choose a new time.</p>
              <form className="filters" onSubmit={changeDate}>
                <label>New date<input type="date" min={localDate(booking.timezone)} value={date} required disabled={busy}
                  onChange={(event) => { setDate(event.target.value); setSlots(null); }} /></label>
                <button className="primary" disabled={busy}>Find new times</button>
              </form>
              {slots?.length === 0 && <p role="status">No available times on this date.</p>}
              {slots && slots.length > 0 && <ul className="slots" aria-label="Reschedule times">
                {slots.map((slot) => <li key={slot.resource_id + slot.starts_at}>
                  <div><strong>{formatTime(slot.starts_at, booking.timezone)}</strong><small>{slot.resource_name}</small></div>
                  <button disabled={busy} onClick={() => reserve(slot)}>Hold {formatTime(slot.starts_at, booking.timezone)}</button>
                </li>)}
              </ul>}
            </> : <>
              <TimeChange booking={booking} hold={hold} />
              <div className="actions"><button className="primary" disabled={busy} onClick={save}>Confirm reschedule</button>
                <button disabled={busy} onClick={() => setHold(null)}>Choose another time</button></div>
            </>}
          </div>}
        </>}
      </div>
    </div>}
    {busy && <p role="status" className="progress"><span aria-hidden="true" />{booking ? "Updating appointment…" : "Loading appointment…"}</p>}
    {error && <p role="alert" className="error">{error}</p>}
    {!busy && (!booking || complete) && <button className="reminder-recovery" onClick={() => setRecover(true)}>Find my bookings <Icon name="arrow" /></button>}
  </section>;
}
