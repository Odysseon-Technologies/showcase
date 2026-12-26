import { useEffect, useId, useRef, useState } from "react";
import type { FormEvent, ReactNode } from "react";
import { createRoot } from "react-dom/client";
import { api, availabilityPath, formatDateTime, formatTime, localDate, onSessionEnded, publicPreview } from "./api";
import type { Booking, BookingDetail, Hold, Identity, PublicSession, Service, Slot, Workspace } from "./api";
import { Chat } from "./chat";
import { BookingRecovery, savedRecovery } from "./recovery";
import { AppointmentReminder } from "./reminder";
import type { ReminderLink } from "./reminder";
import { StaffWaitlist, WaitlistOffer } from "./waitlist";
import { AppointmentHistory, Appointments } from "./appointments";
import { Knowledge } from "./knowledge";
import { Inbox } from "./inbox";
import { Today } from "./today";
import { AppointmentWorkflow } from "./appointment-workflow";
import { CobaltLinework } from "./cobalt-linework";
import type { ReplyTarget } from "./today";
import { Analytics } from "./analytics";
import { Memberships, Records, Settings } from "./records";
import { forget, readSaved, save } from "./saved";
import { EmptyState, Icon, IconTile } from "./ui";
import type { IconName } from "./ui";
import "@fontsource/manrope/latin-400.css";
import "@fontsource/manrope/latin-600.css";
import "@fontsource/space-grotesk/latin-600.css";
import "@fontsource/space-mono/latin-400.css";
import "./styles.css";
import "./customer-workspace.css";
import "./staff-schedule.css";

const publicPath = (session: PublicSession) => "/public/sessions/" + session.id;

const staffPages = [
  { key: "today", name: "Today", icon: "clock" },
  { key: "schedule", name: "Schedule", icon: "calendar" },
  { key: "waitlist", name: "Waitlist", icon: "clock" },
  { key: "workflow", name: "Workflow", icon: "arrow" },
  { key: "inbox", name: "Inbox", icon: "inbox" },
  { key: "records", name: "Records", icon: "people" },
  { key: "analytics", name: "Analytics", icon: "chart" },
  { key: "knowledge", name: "Knowledge", icon: "book" },
  { key: "settings", name: "Settings", icon: "settings" },
] as const satisfies readonly { key: string; name: string; icon: IconName }[];
type StaffPage = (typeof staffPages)[number]["key"];

type Screen = "customer" | "staff";
type SavedView = { slug: string; screen: Screen };
type SavedCustomer = { session: PublicSession; service: string; day: string; hold: Hold | null };
type SavedStaff = { token: string; page: StaffPage };

function useOperation() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function run(task: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await task();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "The request could not be completed.");
    } finally {
      setBusy(false);
    }
  }
  return { busy, error, run };
}

function Feedback({ error, busy }: { error: string; busy: boolean }) {
  return <>
    {busy && <p role="status" className="progress"><span aria-hidden="true" />Loading…</p>}
    {error && <p className="error" role="alert">{error}</p>}
  </>;
}

function ServiceDate({
  service, services, day, timezone, change, submit, busy,
}: {
  service: string; services: Service[]; day: string; timezone: string;
  change: (service: string, day: string) => void; submit: (event: FormEvent) => void; busy: boolean;
}) {
  const serviceInput = useId();
  return <form className="filters" onSubmit={submit}>
    <div className="field"><label htmlFor={serviceInput}>Service</label>
      <select id={serviceInput} disabled={busy || !services.length} value={service} onChange={(event) => change(event.target.value, day)} required>
        {services.map((item) => <option key={item.id} value={item.id}>
          {item.name} · {item.duration_minutes} min
        </option>)}
      </select>
    </div>
    <label>Date
      <input type="date" min={localDate(timezone)} required disabled={busy} value={day}
        onChange={(event) => change(service, event.target.value)} />
    </label>
    <button className="primary" disabled={busy || !service}>Check availability</button>
  </form>;
}

function BookingTable({ bookings, timezone, selectedId, onCancel, onDetails }: {
  bookings: Booking[]; timezone: string; onCancel?: (booking: Booking) => void;
  selectedId?: string;
  onDetails: (booking: Booking) => void;
}) {
  if (!bookings.length) return <EmptyState icon="calendar"><strong>No bookings to display.</strong>
    <p>Confirmed appointments for this workspace appear here.</p></EmptyState>;
  return <div className="table-scroll" role="region" aria-label="Booking details" tabIndex={0}><table>
    <thead><tr><th scope="col">Appointment</th><th scope="col">Resource</th>
      <th scope="col">Time</th><th scope="col">Status</th><th scope="col">Actions</th></tr></thead>
    <tbody>{bookings.map((booking) => <tr key={booking.id} data-selected={booking.id === selectedId}>
      <td>{booking.service_name}</td><td>{booking.resource_name}</td>
      <td>{formatDateTime(booking.starts_at, timezone)} – {formatTime(booking.ends_at, timezone)}</td>
      <td><span className={"status " + booking.status}>{booking.status}</span></td>
      <td><div className="actions">
        <button type="button" aria-pressed={booking.id === selectedId} onClick={() => onDetails(booking)}>Details</button>
        {onCancel && booking.status === "confirmed" && <button className="danger" type="button" onClick={() => onCancel(booking)}>Cancel</button>}
      </div></td>
    </tr>)}</tbody>
  </table></div>;
}

function Slots({ slots, timezone, action }: {
  slots: Slot[] | null; timezone: string; action?: (slot: Slot) => ReactNode;
}) {
  if (slots === null) return null;
  if (!slots.length) return <div role="status"><EmptyState icon="calendar"><strong>No available appointments on this date.</strong>
    <p>Choose another date or service to check other times.</p></EmptyState></div>;
  return <ul className="slots" aria-label="Available appointments">{slots.map((slot) =>
    <li key={slot.resource_id + slot.starts_at}>
      <div><strong>{formatTime(slot.starts_at, timezone)} – {formatTime(slot.ends_at, timezone)}</strong>
        <small>{slot.resource_name}</small></div>{action?.(slot)}
    </li>
  )}</ul>;
}

function Customer({ workspace }: { workspace: Workspace }) {
  const savedKey = "customer." + workspace.slug;
  const [session, setSession] = useState<PublicSession | null>(null);
  const [services, setServices] = useState<Service[]>([]);
  const [service, setService] = useState("");
  const [day, setDay] = useState(localDate(workspace.timezone));
  const [slots, setSlots] = useState<Slot[] | null>(null);
  const [selected, setSelected] = useState<Slot | null>(null);
  const [hold, setHold] = useState<Hold | null>(null);
  const [booking, setBooking] = useState<Booking | null>(null);
  const op = useOperation();
  const timezone = workspace.timezone;

  const [recoveryOpen, setRecoveryOpen] = useState<"bookings" | "waitlist" | null>(
    () => savedRecovery(workspace.slug)?.purpose ?? null);
  const recoveryButton = useRef<HTMLButtonElement>(null);
  const waitlistButton = useRef<HTMLButtonElement>(null);
  const focusTarget = useRef<"booking-form" | "chat-heading" | null>(null);
  const [ended, setEnded] = useState(false);

  useEffect(() => {
    if (session && focusTarget.current) document.getElementById(focusTarget.current)?.focus();
  }, [session]);

  useEffect(() => {
    const saved = readSaved<SavedCustomer>(savedKey);
    if (saved) void op.run(() => resume(saved));
  }, []);

  useEffect(() => {
    if (!session) return;
    save(savedKey, { session, service, day, hold } satisfies SavedCustomer);
    return onSessionEnded(session.access_token, endSession);
  }, [savedKey, session, service, day, hold]);

  function endSession() {
    forget(savedKey);
    setSession(null);
    setSlots(null);
    setSelected(null);
    setHold(null);
    setBooking(null);
    setEnded(true);
  }

  async function resume(saved: SavedCustomer) {
    const stopListening = onSessionEnded(saved.session.access_token, endSession);
    try {
      const catalogue = await api<Service[]>(publicPath(saved.session) + "/services", saved.session.access_token);
      const today = localDate(timezone);
      setServices(catalogue);
      setService(catalogue.some((item) => item.id === saved.service) ? saved.service : catalogue[0]?.id ?? "");
      setDay(saved.day < today ? today : saved.day);
      setHold(saved.hold && Date.parse(saved.hold.expires_at) > Date.now() ? saved.hold : null);
      setSession(saved.session);
    } finally {
      stopListening();
    }
  }

  function openSession(target: "booking-form" | "chat-heading") {
    if (session) {
      document.getElementById(target)?.focus();
      return;
    }
    focusTarget.current = target;
    void op.run(start);
  }

  async function start() {
    setEnded(false);
    const saved = readSaved<SavedCustomer>(savedKey);
    if (saved) return resume(saved);
    const publicSession = await api<PublicSession>("/public/sessions", undefined, { workspace: workspace.slug });
    const catalogue = await api<Service[]>(publicPath(publicSession) + "/services", publicSession.access_token);
    setServices(catalogue);
    setService(catalogue[0]?.id ?? "");
    setSession(publicSession);
  }

  function check(event: FormEvent) {
    event.preventDefault();
    if (!session) return;
    setSelected(null);
    setHold(null);
    void op.run(async () => {
      setSlots(null);
      setSlots(await api<Slot[]>(availabilityPath(publicPath(session), service, day), session.access_token));
    });
  }

  function reserve(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!session || !selected) return;
    const form = new FormData(event.currentTarget);
    void op.run(async () => {
      setHold(await api<Hold>(publicPath(session) + "/holds", session.access_token, {
        service_id: service, resource_id: selected.resource_id, starts_at: selected.starts_at,
        email: publicPreview ? "visitor@example.test" : form.get("email"), consent: form.has("consent"),
      }));
      setSlots(null);
      setSelected(null);
    });
  }

  function confirmBooking() {
    if (!session || !hold) return;
    void op.run(async () => {
      const result = await api<Booking>(publicPath(session) + "/confirmations/" + hold.confirmation_token,
        session.access_token, { approved: true });
      setBooking(result);
      setHold(null);
    });
  }

  return <div className="customer-view">
    <section className="customer-hero" aria-labelledby="business-heading">
      <CobaltLinework className="customer-linework" />
      <div className="hero-copy">
        <h1 id="business-heading">{workspace.name}</h1>
        <p>Book an appointment at a time that works for you.</p>
        <button className="primary customer-book" disabled={op.busy && !session}
          onClick={() => openSession("booking-form")}>{session ? "Go to booking" : "Start booking"}<Icon name="arrow" /></button>
        {!session && (ended ? <p className="error" role="alert">Your booking session has ended. Start booking to open a new one.</p> :
          <Feedback {...op} />)}
      </div>
    </section>
    {booking && !publicPreview && <div className="customer-current-booking" role="status">
      <span className="customer-current-label">LATEST APPOINTMENT</span>
      <strong>{booking.status === "cancelled" ? "Cancelled" : booking.version > 1 ? "Rescheduled" : "Confirmed"}</strong>
      <span>{booking.service_name} · {formatDateTime(booking.starts_at, timezone)}</span>
      <button type="button" onClick={() => document.getElementById("appointments-heading")?.focus()}>
        View appointment<Icon name="arrow" />
      </button>
    </div>}
    <div className="customer-task-rail" aria-label="Appointment options">
      {!publicPreview && <button type="button" ref={recoveryButton} aria-label="Find my bookings"
        aria-expanded={recoveryOpen === "bookings"} onClick={() => setRecoveryOpen("bookings")}>
        <span><strong>Find my bookings</strong><small>Review or change an existing appointment.</small></span><Icon name="arrow" />
      </button>}
      {!publicPreview && <button type="button" ref={waitlistButton} aria-label="Join the waitlist"
        aria-expanded={recoveryOpen === "waitlist"} onClick={() => setRecoveryOpen("waitlist")}>
        <span><strong>Join the waitlist</strong><small>Get an email if a suitable time opens.</small></span><Icon name="arrow" />
      </button>}
      <button type="button" aria-label="Ask a question" disabled={op.busy && !session} onClick={() => openSession("chat-heading")}>
        <span><strong>Ask a question</strong><small>Get help before your visit.</small></span><Icon name="arrow" />
      </button>
    </div>
    {!publicPreview && recoveryOpen && <BookingRecovery key={recoveryOpen} workspace={workspace} purpose={recoveryOpen} onClose={() => {
      setRecoveryOpen(null);
      (recoveryOpen === "waitlist" ? waitlistButton : recoveryButton).current?.focus();
    }} />}
    {session && <div className="customer-workspace">
      <section className="panel booking-panel" aria-labelledby="booking-form">
        <div className="section-head"><IconTile name="calendar" /><div><h2 id="booking-form" tabIndex={-1}>Book an appointment</h2>
          <p>All times are shown in {timezone.replaceAll("_", " ")}.</p></div></div>
        <ol className="booking-progress" aria-label="Booking progress">
          <li aria-current={!slots && !selected && !hold ? "step" : undefined}>Service and date</li>
          <li aria-current={slots && !selected ? "step" : undefined}>Choose a time</li>
          <li aria-current={selected || hold ? "step" : undefined}>Review and confirm</li>
        </ol>
        {!hold && <ServiceDate service={service} services={services} day={day} timezone={timezone}
          change={(id, date) => { setService(id); setDay(date); setSelected(null); setSlots(null); }}
          submit={check} busy={op.busy} />}
        {slots && slots.length > 0 && <h3 className="slots-heading">Available times</h3>}
        <Slots slots={slots} timezone={timezone} action={(slot) =>
          <button type="button" disabled={op.busy} aria-pressed={slot === selected}
            onClick={() => setSelected(slot)}>Select {formatTime(slot.starts_at, timezone)}</button>} />
        {slots?.length === 0 && !publicPreview && <button type="button" className="customer-next-link"
          onClick={() => setRecoveryOpen("waitlist")}>Join the waitlist for another time <Icon name="arrow" /></button>}
        {selected && <form className="detail customer-review" onSubmit={reserve}>
          <h3>Reserve {formatDateTime(selected.starts_at, timezone)}</h3>
          {publicPreview ? <p>Demo contact · visitor@example.test</p> :
            <label>Contact email<input name="email" type="email" autoComplete="email" maxLength={254} required /></label>}
          <label className="checkbox"><input name="consent" type="checkbox" required />
            {publicPreview ? "I agree to reserve this synthetic appointment." :
              workspace.is_demo ? "I agree to receive appointment updates at this email. Use an example.test address in the demo." :
                "I agree to receive appointment updates and reminders by email."}
          </label>
          <button className="primary" disabled={op.busy}>Review appointment</button>
        </form>}
        {hold && <div className="detail customer-review">
          <h3>Confirm appointment</h3>
          <p>{services.find((item) => item.id === service)?.name} · {formatDateTime(hold.slot.starts_at, timezone)}</p>
          <p className="muted">The hold expires at {formatTime(hold.expires_at, timezone)}.</p>
          <div className="actions"><button className="primary" disabled={op.busy} onClick={confirmBooking}>Confirm booking</button>
            <button disabled={op.busy} onClick={() => setHold(null)}>Choose another time</button></div>
        </div>}
        {booking && <div className={"detail" + (booking.status === "confirmed" ? " success" : "")} role="status">
          <div className={booking.status === "confirmed" ? "success-title" : undefined}>
              {booking.status === "confirmed" && <Icon name="check" />}
              <h3>{booking.status === "cancelled" ? "Booking cancelled" : booking.version > 1 ? "Booking rescheduled" : "Booking confirmed"}</h3>
            </div>
          <p><strong>{booking.service_name}</strong><br />{formatDateTime(booking.starts_at, timezone)} · {booking.resource_name}</p>
          <small>Booking reference {booking.id}</small>
        </div>}
        <Feedback {...op} />
      </section>
      <Chat session={session} />
      {!publicPreview && <Appointments session={session} latest={booking}
        onChange={(updated) => setBooking((receipt) => receipt?.id === updated.id ? updated : receipt)} />}
    </div>}
  </div>;
}

function Staff({ workspace }: { workspace: Workspace }) {
  const savedKey = "staff." + workspace.slug;
  const [restored] = useState(() => readSaved<SavedStaff>(savedKey));
  const [staffView, setStaffView] = useState<StaffPage>(
    staffPages.find((page) => page.key === restored?.page)?.key ?? "today");
  const [inboxTarget, setInboxTarget] = useState<ReplyTarget | null>(null);
  const [token, setToken] = useState(restored?.token ?? "");
  const [ended, setEnded] = useState(false);
  const [identity, setIdentity] = useState<Identity | null>(null);
  const [services, setServices] = useState<Service[]>([]);
  const [service, setService] = useState("");
  const [day, setDay] = useState(localDate(workspace.timezone));
  const [slots, setSlots] = useState<Slot[] | null>(null);
  const [bookings, setBookings] = useState<Booking[]>([]);
  const [expandedBookings, setExpandedBookings] = useState(false);
  const [bookingStatus, setBookingStatus] = useState<Booking["status"] | "">("");
  const [appointment, setAppointment] = useState<BookingDetail | null>(null);
  const [cancelTarget, setCancelTarget] = useState<Booking | null>(null);
  const op = useOperation();

  useEffect(() => {
    if (token && !identity) resume();
  }, []);

  useEffect(() => {
    if (token) return onSessionEnded(token, () => { clearSession(); setEnded(true); });
  }, [token]);

  useEffect(() => {
    if (token) save(savedKey, { token, page: staffView } satisfies SavedStaff);
  }, [savedKey, token, staffView]);

  async function openWorkspace(credential: string) {
    const [me, catalogue, existing] = await Promise.all([
      api<Identity>("/staff/me", credential), api<Service[]>("/services", credential),
      api<Booking[]>("/bookings", credential),
    ]);
    setIdentity(me);
    setServices(catalogue);
    setService(catalogue[0]?.id ?? "");
    setBookings(existing);
    setToken(credential);
  }

  function resume() {
    void op.run(() => openWorkspace(token));
  }

  function clearSession() {
    forget(savedKey);
    setIdentity(null);
    setToken("");
    setSlots(null);
    setBookings([]);
    setAppointment(null);
    setBookingStatus("");
    setCancelTarget(null);
    setInboxTarget(null);
  }

  function signIn(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    setEnded(false);
    void op.run(async () => {
      const signed = await api<{ access_token: string }>("/auth/login", undefined, {
        workspace: workspace.slug, email: data.get("email"), password: data.get("password"),
      });
      await openWorkspace(signed.access_token);
    });
  }

  function bookingList(status: Booking["status"] | "" = bookingStatus) {
    return api<Booking[]>("/bookings" + (status ? "?status=" + status : ""), token);
  }

  function filterBookings(status: Booking["status"] | "") {
    void op.run(async () => {
      setBookings(await bookingList(status));
      setExpandedBookings(false);
      setBookingStatus(status);
      setAppointment(null);
      setCancelTarget(null);
    });
  }

  function showAppointment(booking: Booking) {
    setCancelTarget(null);
    void op.run(async () => {
      setAppointment(await api<BookingDetail>("/bookings/" + booking.id, token));
    });
  }

  function signOut() {
    void op.run(async () => {
      await api<void>("/auth/logout", token, {});
      clearSession();
      setStaffView("today");
    });
  }

  if (!identity && token) return <section className="panel" aria-label="Staff sign-in">
    {op.error ? <>
      <p className="error" role="alert">Your staff workspace could not be reopened. {op.error}</p>
      <div className="actions"><button className="primary" onClick={resume}>Try again</button>
        <button onClick={clearSession}>Use another sign-in</button></div>
    </> : <p role="status" className="progress"><span aria-hidden="true" />Reopening your staff workspace…</p>}
  </section>;

  if (!identity) return <section className="staff-login panel" aria-labelledby="staff-login-heading">
    <div className="staff-login-copy">
      <IconTile name="lock" />
      <h1 id="staff-login-heading">Staff sign-in</h1>
      <p className="muted">Sign in to {workspace.name}.</p>
      <form className="login" onSubmit={signIn}>
        <label>Staff email<input name="email" type="email" defaultValue={"admin." + workspace.slug + "@example.test"}
          autoComplete="username" required /></label>
        <label>Password<input name="password" type="password" autoComplete="current-password" required /></label>
        <button className="primary" disabled={op.busy}>Sign in<Icon name="arrow" /></button>
      </form>
      {ended ? <p className="error" role="alert">Your sign-in has ended. Sign in again to continue.</p> : <Feedback {...op} />}
    </div>
  </section>;

  return <section className="staff-shell" aria-label="Staff workspace">
    <aside className="staff-sidebar">
      <div className="staff-sidebar-head"><strong>{workspace.name}</strong><small>{identity.role}</small></div>
      <nav className="staff-nav" aria-label="Staff workspace views">
        {staffPages.map((page) => <button key={page.key} id={"staff-page-" + page.key} aria-pressed={staffView === page.key}
          onClick={() => { setInboxTarget(null); setStaffView(page.key); }}><Icon name={page.icon} />{page.name}</button>)}
      </nav>
      <button className="sign-out" disabled={op.busy} onClick={signOut}><Icon name="exit" />Sign out</button>
    </aside>
    <div className="staff-content">
      <div className="panel staff-panel">
        {staffView === "today" && <Today token={token} onWaitlist={() => setStaffView("waitlist")} onReply={(item) => {
          setInboxTarget(item);
          setStaffView("inbox");
        }} />}
        {staffView === "workflow" && <AppointmentWorkflow onOpen={(screen) => {
          setStaffView(screen);
          document.getElementById("staff-page-" + screen)?.focus();
        }} />}
        {staffView === "waitlist" && <StaffWaitlist token={token} timezone={workspace.timezone} />}
        {staffView === "knowledge" && <Knowledge role={identity.role} token={token} />}
        {staffView === "analytics" && <Analytics token={token} timezone={workspace.timezone} />}
        {staffView === "inbox" && <Inbox key={inboxTarget?.id ?? "inbox"} identity={identity} token={token} initial={inboxTarget} />}
        {staffView === "records" && <Records token={token} timezone={workspace.timezone} />}
        {staffView === "settings" && <Settings token={token} role={identity.role}
          catalogueChanged={async () => { setServices(await api<Service[]>("/services", token)); setSlots(null); }} />}
        {staffView === "settings" && identity.role === "admin" && <Memberships token={token} />}
        <section className="staff-schedule" data-show-all={expandedBookings} hidden={staffView !== "schedule"} aria-labelledby="schedule-heading">
          <div className="staff-schedule-hero">
            <CobaltLinework className="staff-schedule-linework" />
            <div><span className="today-overline">STAFF / APPOINTMENTS</span>
              <h2 id="schedule-heading">Schedule</h2>
              <p>Find open time and review each booking.</p></div>
          </div>
          <div className="staff-schedule-facts" aria-label="Schedule selection">
            <div><span>Selected service</span><strong>{services.find((item) => item.id === service)?.name ?? "No service selected"}</strong></div>
            <div><span>Selected date</span><strong>{new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeZone: "UTC" }).format(new Date(day + "T00:00:00Z"))}</strong></div>
            <div><span>Bookings loaded</span><strong>{bookings.length}</strong></div>
          </div>
          <div className="staff-schedule-availability"><h3>Find availability</h3>
          <ServiceDate service={service} services={services} day={day} timezone={workspace.timezone}
            change={(id, date) => { setService(id); setDay(date); setSlots(null); }}
            submit={(event) => {
              event.preventDefault();
              void op.run(async () => setSlots(await api<Slot[]>(availabilityPath("", service, day), token)));
            }} busy={op.busy} />
          <Slots slots={slots} timezone={workspace.timezone} />
          </div>
          <div className="section-head bookings-head"><div><h3>Bookings</h3>
            <p>Up to 50 matching appointments, newest start time first.</p></div>
            <button disabled={op.busy} onClick={() => void op.run(async () => {
              setBookings(await bookingList());
              if (appointment) setAppointment(await api<BookingDetail>("/bookings/" + appointment.booking.id, token));
              setSlots(null);
            })}><Icon name="refresh" />Refresh bookings</button></div>
          <div className="booking-controls">
            <label>Booking status<select value={bookingStatus} disabled={op.busy}
              onChange={(event) => filterBookings(event.target.value as Booking["status"] | "")}>
              <option value="">All statuses</option><option value="confirmed">Confirmed</option>
              <option value="cancelled">Cancelled</option>
            </select></label>
          </div>
          {appointment && <div className="detail">
            <AppointmentHistory detail={appointment} />
            <button onClick={() => setAppointment(null)}>Close details</button>
          </div>}
          {cancelTarget && <div className="detail" aria-labelledby="cancel-heading">
            <h4 id="cancel-heading">Cancel this booking?</h4>
            <p>{cancelTarget.service_name} · {formatDateTime(cancelTarget.starts_at, workspace.timezone)}</p>
            <div className="actions"><button className="primary" disabled={op.busy} onClick={() => void op.run(async () => {
              await api("/bookings/" + cancelTarget.id + "/cancel", token, { version: cancelTarget.version, approved: true });
              setBookings(await bookingList());
              if (appointment) setAppointment(await api<BookingDetail>("/bookings/" + appointment.booking.id, token));
              setCancelTarget(null);
              setSlots(null);
            })}>Confirm cancellation</button><button onClick={() => setCancelTarget(null)}>Keep booking</button></div>
          </div>}
          <BookingTable bookings={bookings} timezone={workspace.timezone} selectedId={appointment?.booking.id} onDetails={showAppointment}
            onCancel={identity.role === "viewer" ? undefined : setCancelTarget} />
          {bookings.length > 10 && <button type="button" className="staff-schedule-more" aria-expanded={expandedBookings}
            onClick={() => setExpandedBookings(!expandedBookings)}>{expandedBookings ? "Show first 10 bookings" :
              "Show " + (bookings.length - 10) + " more bookings"}</button>}
        </section>
        <Feedback {...op} />
      </div>
    </div>
  </section>;
}

function readReminderLink(): ReminderLink | null {
  const fragment = new URLSearchParams(window.location.hash.slice(1));
  const code = fragment.get("reminder");
  const workspace = fragment.get("workspace");
  const action = fragment.get("action");
  return !publicPreview && code && workspace ? {
    code, workspace, action: action === "reschedule" || action === "cancel" ? action : "confirm",
  } : null;
}

function readWaitlistLink() {
  const fragment = new URLSearchParams(window.location.hash.slice(1));
  const code = fragment.get("waitlist");
  const workspace = fragment.get("workspace");
  return !publicPreview && code && workspace ? { code, workspace } : null;
}

function App() {
  const [openedLink] = useState(() => Boolean(readReminderLink() ?? readWaitlistLink()));
  const [reminder, setReminder] = useState(
    () => openedLink ? readReminderLink() : readSaved<ReturnType<typeof readReminderLink>>("reminder"));
  const [offer, setOffer] = useState(
    () => openedLink ? readWaitlistLink() : readSaved<ReturnType<typeof readWaitlistLink>>("offer"));
  useEffect(() => {
    if (reminder) save("reminder", reminder); else forget("reminder");
    if (offer) save("offer", offer); else forget("offer");
    if ((offer || reminder) && window.location.hash) {
      window.history.replaceState(null, "", window.location.pathname + window.location.search);
    }
  }, [offer, reminder]);
  const [workspaces, setWorkspaces] = useState<Workspace[]>([]);
  const [slug, setSlug] = useState("");
  const [savedView] = useState(() => readSaved<SavedView>("view"));
  const [screen, setScreen] = useState<Screen>(
    savedView?.screen === "staff" && !publicPreview && !openedLink ? "staff" : "customer");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  useEffect(() => {
    function openEmailLink() {
      const nextReminder = readReminderLink();
      const nextOffer = readWaitlistLink();
      if (nextReminder || nextOffer) {
        setReminder(nextReminder);
        setOffer(nextOffer);
        setScreen("customer");
      }
    }

    window.addEventListener("hashchange", openEmailLink);
    return () => window.removeEventListener("hashchange", openEmailLink);
  }, []);
  useEffect(() => {
    let active = true;
    api<Workspace[]>("/demo/workspaces").then((available) => {
      if (!active) return;
      setWorkspaces(available);
      setSlug((available.find((entry) => entry.slug === savedView?.slug) ?? available[0])?.slug ?? "");
    }).catch((failure: Error) => { if (active) setError(failure.message); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, []);
  useEffect(() => {
    const linkedWorkspace = reminder?.workspace ?? offer?.workspace;
    if (linkedWorkspace && workspaces.some((entry) => entry.slug === linkedWorkspace)) {
      setSlug(linkedWorkspace);
    }
  }, [workspaces, reminder, offer]);
  useEffect(() => {
    if (slug) save("view", { slug, screen } satisfies SavedView);
  }, [slug, screen]);
  const workspace = workspaces.find((entry) => entry.slug === slug);
  const reminderWorkspace = workspaces.find((entry) => entry.slug === reminder?.workspace);

  return <>
    <a className="skip" href="#main">Skip to content</a>
    <header className="topbar"><div className="shell masthead">
      <div className="wordmark">NEXUS</div>
      {!publicPreview && <nav className="view-nav" aria-label="Workspace views">
        <button aria-pressed={screen === "customer"} onClick={() => setScreen("customer")}>Customer</button>
        <button aria-pressed={screen === "staff"} onClick={() => setScreen("staff")}>Staff</button>
      </nav>}
      {publicPreview && <span className="demo">Public synthetic preview</span>}
    </div></header>
    <main className="shell" id="main" tabIndex={-1}>
      <Feedback error={error} busy={loading} />
      {error && <button onClick={() => window.location.reload()}>Retry</button>}
      {!loading && !error && !workspace && <EmptyState icon="globe"><strong>No demo workspaces are available.</strong></EmptyState>}
      {reminder && reminderWorkspace && screen === "customer" && <AppointmentReminder
        key={reminder.code + reminder.action} link={reminder} workspace={reminderWorkspace} onClose={() => setReminder(null)} />}
      {reminder && !loading && !error && !reminderWorkspace && <div className="panel">
        <p role="alert" className="error">This reminder’s workspace could not be found.</p>
        <button onClick={() => setReminder(null)}>Back to workspace</button>
      </div>}
      {offer && screen === "customer" && <WaitlistOffer code={offer.code} workspace={offer.workspace}
        onClose={() => setOffer(null)} />}
      {workspace && (!reminder || screen === "staff") && <>
        <div className="controls">
          <label className="workspace-picker"><span>Demo workspace</span><select value={slug} onChange={(event) => setSlug(event.target.value)}>
            {workspaces.map((entry) => <option key={entry.slug} value={entry.slug}>{entry.name}</option>)}
          </select></label>
        </div>
        <div hidden={screen !== "customer"}><Customer key={slug} workspace={workspace} /></div>
        {!publicPreview && <div hidden={screen !== "staff"}><Staff key={slug} workspace={workspace} /></div>}
      </>}
    </main>
  </>;
}

const root = document.getElementById("root");
if (!root) throw new Error("NEXUS root element is missing");
createRoot(root).render(<App />);
