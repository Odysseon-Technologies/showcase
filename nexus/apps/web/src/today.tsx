import { useCallback, useEffect, useRef, useState } from "react";
import { api, formatDateTime, formatTime } from "./api";
import type { Booking, BookingDetail } from "./api";
import { AppointmentHistory } from "./appointments";
import { Icon } from "./ui";
import { CobaltLinework } from "./cobalt-linework";
import "./today.css";

export type ReplyTarget = { id: string; state: "queued" | "human" };
type Reply = ReplyTarget & {
  topic: string | null; preview: string | null; waiting_since: string; assignee_email: string | null;
};
type Gap = Pick<Booking, "starts_at" | "ends_at" | "resource_name"> & { resource_id: string };
type Cancellation = Booking & { cancelled_at: string; actor_kind: string | null; waitlist_status: string | null };
type Day = {
  date: string; timezone: string; upcoming: Booking[]; gaps: Gap[];
  cancellations: Cancellation[]; replies: Reply[];
};
type Queue = "all" | "upcoming" | "gaps" | "cancellations" | "replies";

export function Today({ token, onReply, onWaitlist }: {
  token: string; onReply: (item: ReplyTarget) => void; onWaitlist: () => void;
}) {
  const [day, setDay] = useState<Day>();
  const [detail, setDetail] = useState<BookingDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [opening, setOpening] = useState(false);
  const [error, setError] = useState("");
  const [allReplies, setAllReplies] = useState(false);
  const [queue, setQueue] = useState<Queue>("all");
  const detailHeading = useRef<HTMLHeadingElement>(null);
  const detailTrigger = useRef<HTMLButtonElement>(null);

  const load = useCallback(async (active: { value: boolean }) => {
    setLoading(true);
    setError("");
    try {
      const result = await api<Day>("/staff/today", token);
      if (active.value) setDay(result);
    } catch (failure) {
      if (active.value) setError(failure instanceof Error ? failure.message : "Today could not be loaded.");
    } finally {
      if (active.value) setLoading(false);
    }
  }, [token]);

  useEffect(() => {
    const active = { value: true };
    void load(active);
    return () => { active.value = false; };
  }, [load]);

  useEffect(() => {
    if (detail) detailHeading.current?.focus();
  }, [detail]);

  async function bookingDetails(booking: Booking, trigger: HTMLButtonElement) {
    setOpening(true);
    setError("");
    detailTrigger.current = trigger;
    try {
      setDetail(await api<BookingDetail>("/bookings/" + booking.id, token));
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "The appointment could not be opened.");
    } finally {
      setOpening(false);
    }
  }

  function timeRange(start: string, end: string, timezone: string) {
    return formatTime(start, timezone) + " – " + formatTime(end, timezone);
  }

  const queues: { key: Queue; label: string; count: number }[] = day ? [
    { key: "all", label: "All activity", count: day.upcoming.length + day.gaps.length + day.cancellations.length + day.replies.length },
    { key: "upcoming", label: "Appointments", count: day.upcoming.length },
    { key: "gaps", label: "Open time", count: day.gaps.length },
    { key: "cancellations", label: "Cancellations", count: day.cancellations.length },
    { key: "replies", label: "Needs a reply", count: day.replies.length },
  ] : [];

  return <section className="today" aria-labelledby="today-heading">
    <div className="today-hero">
      <CobaltLinework className="today-linework" />
      <div className="today-hero-copy">
        <span className="today-overline">STAFF / DAILY WORKSPACE</span>
        <h1 id="today-heading">Today</h1>
        <p>{day ? `${day.upcoming.length} upcoming appointment${day.upcoming.length === 1 ? "" : "s"}. ${day.replies.length} conversation${day.replies.length === 1 ? "" : "s"} waiting for a reply.` : "Your working day, as it stands."}</p>
        {day && <small>{new Intl.DateTimeFormat(undefined, { dateStyle: "full", timeZone: "UTC" })
          .format(new Date(day.date + "T00:00:00Z"))} · {day.timezone.replaceAll("_", " ")}</small>}
      </div>
      <button type="button" className="today-refresh" disabled={loading || opening} onClick={() => {
        setDetail(null);
        void load({ value: true });
      }}><Icon name="refresh" />Refresh Today</button>
    </div>
    {loading && <p role="status">Loading today’s activity…</p>}
    {opening && <p role="status">Opening appointment…</p>}
    {error && <p role="alert" className="error">{error}</p>}
    {day && <nav className="today-queues" aria-label="Today activity filters">
      {queues.map((item) => <button type="button" key={item.key} aria-pressed={queue === item.key}
        onClick={() => { setDetail(null); setQueue(item.key); }}><span>{item.label}</span><strong>{item.count}</strong></button>)}
    </nav>}
    {detail && <section className="detail today-detail" aria-labelledby="today-detail-heading">
      <div className="section-head"><h2 id="today-detail-heading" tabIndex={-1} ref={detailHeading}>Appointment details</h2>
        <button type="button" onClick={() => { setDetail(null); detailTrigger.current?.focus(); }}>Close details</button>
      </div>
      <AppointmentHistory detail={detail} />
    </section>}
    {day && <div className={"today-grid" + (queue === "all" ? "" : " today-grid-filtered")}>
      <div className="today-column">
        {(queue === "all" || queue === "upcoming") && <section aria-labelledby="today-upcoming">
          <h2 id="today-upcoming">Upcoming appointments</h2>
          {day.upcoming.length === 0 ? <p>No more appointments scheduled today.</p> :
            <ul>{day.upcoming.map((booking) => <li key={booking.id}>
              <div><strong>{booking.service_name}</strong>
                <small>{timeRange(booking.starts_at, booking.ends_at, day.timezone)} · {booking.resource_name}</small>
              {booking.attendance_confirmed_at && <small className="attendance-mark"><Icon name="check" />Attendance confirmed</small>}
              </div>
              <button disabled={opening} onClick={(event) => void bookingDetails(booking, event.currentTarget)}>Details</button>
            </li>)}</ul>}
        </section>}
        {(queue === "all" || queue === "gaps") && <section aria-labelledby="today-gaps">
          <h2 id="today-gaps">Schedule gaps</h2>
          {day.gaps.length === 0 ? <p>No open time in the remaining working hours.</p> :
            <ul>{day.gaps.map((gap) => <li key={gap.resource_id + gap.starts_at}>
              <div><strong>{timeRange(gap.starts_at, gap.ends_at, day.timezone)}</strong>
                <small>{gap.resource_name}</small></div>
            </li>)}</ul>}
        </section>}
        {(queue === "all" || queue === "cancellations") && <section aria-labelledby="today-cancellations">
          <h2 id="today-cancellations">Cancelled today</h2>
          {day.cancellations.length === 0 ? <p>No bookings cancelled today.</p> :
            <ul>{day.cancellations.map((booking) => <li key={booking.id}>
              <div><strong>{booking.service_name}</strong>
                <small>{formatDateTime(booking.starts_at, day.timezone)} · {booking.resource_name}</small>
                <small>Cancelled at {formatTime(booking.cancelled_at, day.timezone)}
                  {booking.actor_kind === "staff" ? " by staff" : booking.actor_kind === "public_session" ? " by customer" : ""}
                </small>
                {(booking.waitlist_status === "offered" || booking.waitlist_status === "claimed") &&
                  <button className="today-context-link" onClick={onWaitlist}>
                    {booking.waitlist_status === "claimed" ? "Filled from waitlist" : "Waitlist offer active"}<Icon name="arrow" />
                  </button>}
              </div>
              <button disabled={opening} onClick={(event) => void bookingDetails(booking, event.currentTarget)}>Details</button>
            </li>)}</ul>}
        </section>}
      </div>
      <div className="today-column">
        {(queue === "all" || queue === "replies") && <section aria-labelledby="today-replies">
          <h2 id="today-replies">Needs a reply</h2>
          {day.replies.length === 0 ? <p>No customer conversations waiting on staff.</p> :
            <ul>{(allReplies ? day.replies : day.replies.slice(0, 5)).map((reply) => <li key={reply.id}>
              <div><strong>{reply.preview ?? reply.topic ?? "Customer message"}</strong>
                <small>{formatDateTime(reply.waiting_since, day.timezone)} · {reply.assignee_email ?? "Unassigned"}</small>
              </div>
              <button onClick={() => onReply(reply)}>Open conversation</button>
            </li>)}</ul>}
          {day.replies.length > 5 && <button type="button" className="today-more" aria-expanded={allReplies}
            onClick={() => setAllReplies(!allReplies)}>{allReplies ? "Show fewer messages" :
              "Show " + (day.replies.length - 5) + " more messages"}</button>}
        </section>}
      </div>
    </div>}
  </section>;
}
