import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { api, formatDateTime } from "./api";
import type { Identity } from "./api";
import type { Message } from "./chat";
import type { ReplyTarget } from "./today";
import { EmptyState, Icon } from "./ui";
import { CobaltLinework } from "./cobalt-linework";
import "./staff-inbox.css";

type Conversation = {
  id: string; state: "open" | "queued" | "human"; version: number; assignee_id: string | null;
  updated_at: string; topic?: string | null; latest_message?: string | null; assignee_email?: string | null;
};
type Ticket = { id: string; topic: string; priority: string; state: string; version: number };
type Thread = {
  conversation: Conversation; messages: Message[]; tickets: Ticket[];
  contacts: { id: string; email: string }[];
  model_calls: { provider: string; model: string; outcome: string; latency_ms: number; created_at: string }[];
};

const states = { open: "Assistant active", queued: "Waiting for staff", human: "Staff handling" };

export function Inbox({ token, identity, initial }: { token: string; identity: Identity; initial?: ReplyTarget | null }) {
  const [filter, setFilter] = useState<string>(initial?.state ?? "queued");
  const threadHeading = useRef<HTMLHeadingElement>(null);
  const [items, setItems] = useState<Conversation[]>([]);
  const [thread, setThread] = useState<Thread | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [draft, setDraft] = useState("");
  const current = thread?.conversation;
  const operate = identity.role !== "viewer";
  const assignedToMe = current?.assignee_id === identity.user_id;
  const permitted = operate && (!current?.assignee_id || assignedToMe || identity.role !== "operator");

  async function loadInbox(state = filter) {
    return api<Conversation[]>("/conversations" + (state ? "?state=" + state : ""), token);
  }

  useEffect(() => {
    let active = true;
    setLoading(true);
    api<Conversation[]>("/conversations" + (filter ? "?state=" + filter : ""), token)
      .then((results) => { if (active) setItems(results); })
      .catch((failure: Error) => { if (active) setError(failure.message); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [token, filter]);

  useEffect(() => {
    if (!initial) return;
    let active = true;
    setBusy(true);
    api<Thread>("/conversations/" + initial.id, token)
      .then((result) => { if (active) setThread(result); })
      .catch((failure: Error) => { if (active) setError(failure.message); })
      .finally(() => { if (active) setBusy(false); });
    return () => { active = false; };
  }, [token, initial]);

  useEffect(() => {
    if (initial && current?.id === initial.id) threadHeading.current?.focus();
  }, [initial, current?.id]);

  async function run(task: () => Promise<void>) {
    setBusy(true);
    setError("");
    try { await task(); }
    catch (failure) { setError(failure instanceof Error ? failure.message : "Inbox action failed."); }
    finally { setBusy(false); }
  }

  async function open(id: string) {
    setThread(await api<Thread>("/conversations/" + id, token));
  }

  function action(operation: string, fields: object = {}) {
    if (!current) return;
    void run(async () => {
      await api("/conversations/" + current.id + "/" + operation, token, { version: current.version, ...fields });
      await open(current.id);
      setItems(await loadInbox());
      if (operation === "reply") setDraft("");
    });
  }

  function reply(event: FormEvent) {
    event.preventDefault();
    action("reply", { text: draft });
  }

  return <section className="staff-inbox" aria-labelledby="inbox-heading">
    <div className="staff-inbox-hero"><CobaltLinework className="staff-inbox-linework" />
      <div><span className="today-overline">STAFF / CONVERSATIONS</span>
        <h1 id="inbox-heading">Inbox</h1>
        <p>{loading ? "Loading conversations…" : `${items.length} conversation${items.length === 1 ? "" : "s"} in this view.`}</p></div>
      <button disabled={busy} onClick={() => void run(async () => {
        setItems(await loadInbox());
        if (current) await open(current.id);
      })}><Icon name="refresh" />Refresh inbox</button></div>
    <div className="filters staff-inbox-filter">
      <label>Conversation state<select value={filter} onChange={(event) => setFilter(event.target.value)}>
        <option value="queued">Waiting for staff</option><option value="human">Staff handling</option>
        <option value="open">Assistant active</option><option value="">All states</option>
      </select></label>
    </div>
    {loading && <p role="status">Loading inbox…</p>}
    {!loading && !items.length && !error && <EmptyState icon="inbox"><strong>No conversations in this view.</strong>
      <p>Try another conversation state or refresh the inbox.</p></EmptyState>}
    {error && <p role="alert" className="error">{error}</p>}
    <div className="inbox-layout staff-inbox-layout">
      {!!items.length && <ul className="inbox-list" aria-label="Conversations">
        {items.map((item) => <li key={item.id}><button disabled={busy} aria-pressed={current?.id === item.id}
          onClick={() => void run(async () => { setDraft(""); await open(item.id); })}>
          <strong>{item.topic ?? states[item.state]}</strong>
          <span>{item.latest_message ?? "New conversation"}</span>
          <em>{states[item.state]}</em>
          <small>{formatDateTime(item.updated_at, identity.timezone)}</small>
        </button></li>)}
      </ul>}
      {!thread && items.length > 0 && <div className="thread thread-placeholder">
        <EmptyState icon="message"><strong>Select a conversation.</strong>
          <p>Read the exchange, review its ticket, or take over when needed.</p></EmptyState></div>}
      {thread && current && <article className="thread staff-inbox-thread">
        <div className="section-head"><div><h4 ref={threadHeading} tabIndex={-1}>Conversation</h4>
          <p>{states[current.state]}{current.assignee_email && " · " + current.assignee_email}</p></div>
          {permitted && <div className="actions">
            {(current.state !== "human" || !assignedToMe) && <button className="primary" disabled={busy}
              onClick={() => action("takeover")}>Take over</button>}
            {current.state !== "open" && <button disabled={busy} onClick={() => action("resume")}>Resume assistant</button>}
          </div>}
        </div>
        {thread.contacts.map((contact) => <p key={contact.id}>Appointment contact {contact.email}</p>)}
        <ol className="messages" aria-label="Staff conversation">
          {thread.messages.map((message) => <li key={message.id} className={"message " + message.author}>
            <strong>{message.author}</strong><p>{message.body}</p>
          </li>)}
        </ol>
        {assignedToMe && operate && current.state === "human" && <form className="message-form" onSubmit={reply}>
          <label>Staff reply<textarea rows={2} maxLength={1200} value={draft} required
            onChange={(event) => setDraft(event.target.value)} /></label>
          <button className="primary" disabled={busy || !draft.trim()}>Send staff reply</button>
        </form>}
        {!!thread.tickets.length && <div className="detail"><h4>Tickets</h4>
          {thread.tickets.map((ticket) => <div className="actions" key={ticket.id}>
            <span>{ticket.topic} · {ticket.priority} · {ticket.state}</span>
            {permitted && ticket.state === "open" && <button disabled={busy} onClick={() => void run(async () => {
              await api("/tickets/" + ticket.id, token, { state: "resolved", version: ticket.version }, "PATCH");
              await open(current.id);
              setItems(await loadInbox());
            })}>Resolve ticket</button>}
          </div>)}
        </div>}
        {!!thread.model_calls.length && <div className="detail"><h4>Model calls</h4>
          <ul className="sources">{thread.model_calls.map((call) => <li key={call.created_at}>
            {call.model} · {call.outcome} · {call.latency_ms} ms
          </li>)}</ul>
        </div>}
      </article>}
    </div>
  </section>;
}
