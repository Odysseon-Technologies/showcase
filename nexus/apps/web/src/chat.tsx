import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { api, publicPreview } from "./api";
import type { PublicSession } from "./api";
import { Icon, IconTile } from "./ui";

export type Citation = {
  document_id: string; title: string; section: string; page: number | null; version: number; ordinal: number;
};

export type Message = {
  id: number; author: "customer" | "assistant" | "system" | "operator"; body: string;
  citations: Citation[]; action: string | null; created_at: string;
};

async function sendStream(path: string, token: string, text: string) {
  const response = await fetch("/api/v1" + path + "/messages/stream", {
    method: "POST", credentials: "omit",
    headers: { "Content-Type": "application/json", "Authorization": "Bearer " + token, "Accept": "text/event-stream" },
    body: JSON.stringify({ text }),
  });
  if (!response.ok || !response.body) throw new Error("Could not open the conversation stream.");
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  let receivedResult = false;
  try {
    while (true) {
      const message = await reader.read();
      if (message.done) {
        if (receivedResult) return;
        throw new Error("The conversation stream ended before a reply. Refresh the thread to check its state.");
      }
      buffer += message.value;
      const events = buffer.split("\n\n");
      buffer = events.pop() ?? "";
      if (events.some((event) => event.startsWith("event: result\n"))) receivedResult = true;
    }
  } finally {
    await reader.cancel();
    reader.releaseLock();
  }
}

type ModelStatus = { status: string; model: string | null; retrieval: string };
type Preview = { questions: Record<string, string[]> };
type Events = { state: string; messages: Message[] };

export function Chat({ session }: { session: PublicSession }) {
  const [status, setStatus] = useState<ModelStatus | null>(null);
  const [events, setEvents] = useState<Events | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [question, setQuestion] = useState("");
  const [sampleQuestions, setSampleQuestions] = useState<string[]>([]);
  const path = "/public/sessions/" + session.id;
  const workspace = session.workspace.slug;

  useEffect(() => {
    if (!publicPreview) return;
    let active = true;
    api<Preview>("/preview").then((value) => {
      if (active) setSampleQuestions(value.questions[workspace] ?? []);
    }).catch(() => { if (active) setError("Could not load sample questions."); });
    return () => { active = false; };
  }, [workspace]);

  useEffect(() => {
    let active = true;
    api<ModelStatus>("/model-status")
      .then((value) => { if (active) setStatus(value); })
      .catch(() => { if (active) setError("Could not read assistant status."); });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    let active = true;
    function poll() {
      void api<Events>(path + "/events", session.access_token).then((value) => {
        if (active) setEvents((current) => current && current.messages.length > value.messages.length ? current : value);
      }).catch(() => { if (active) setError("Could not refresh this conversation."); });
    }
    poll();
    if (publicPreview) return () => { active = false; };
    const timer = window.setInterval(poll, 5000);
    return () => { active = false; window.clearInterval(timer); };
  }, [path, session.access_token]);

  async function send(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      if (!publicPreview && status?.status === "configured") await sendStream(path, session.access_token, question);
      else await api(path + "/messages", session.access_token, { text: question });
      setQuestion("");
      setEvents(await api<Events>(path + "/events", session.access_token));
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Could not send the message.");
    } finally {
      setBusy(false);
    }
  }

  return <section className="panel chat-panel" aria-labelledby="chat-heading">
    <div className="section-head"><IconTile name="message" /><div><h2 id="chat-heading" tabIndex={-1}>Workspace assistant</h2>
      <p>{status?.status === "configured" ? "Local AI · " + status.model
        : status ? "AI assistant " + status.status : "Checking assistant status…"}</p></div></div>
    {events?.messages.length === 0 && <p className="chat-empty">Ask about services, appointments, or workspace policies.</p>}
    <ol className="messages" aria-label="Conversation" aria-live="polite">
      {events?.messages.map((message) => <li key={message.id} className={"message " + message.author}>
        <strong>{({ customer: "You", assistant: "AI assistant", operator: "Staff", system: "NEXUS" })[message.author]}</strong>
        <p>{message.body}</p>
        {message.citations.length > 0 && <ul className="sources" aria-label="Answer sources">
          {message.citations.map((citation) => <li key={citation.document_id + "/" + citation.ordinal}>
            <Icon name="document" /><span>{citation.title} · {citation.section} · version {citation.version}
            {citation.page !== null ? " · page " + citation.page : ""}</span>
          </li>)}
        </ul>}
        {message.action === "open_booking" && <a href="#booking-form">Go to appointment booking</a>}
      </li>)}
    </ol>
    {events?.state === "queued" && <p role="status">Your conversation is waiting for staff.</p>}
    {events?.state === "human" && <p role="status">A staff member is handling your conversation.</p>}
    <form onSubmit={(event) => void send(event)} className="message-form">
      {publicPreview ? <label>Sample question<select value={question} required
        onChange={(event) => setQuestion(event.target.value)}><option value="">Choose a question</option>
        {sampleQuestions.map((sample) => <option key={sample} value={sample}>{sample}</option>)}
      </select></label> : <label>Message<textarea value={question} onChange={(event) => setQuestion(event.target.value)}
        required maxLength={1200} rows={2} /></label>}
      <button className="primary" disabled={busy || !question.trim()}>{busy ? "Sending…" : "Send message"}<Icon name="arrow" /></button>
    </form>
    {!publicPreview && events?.state === "open" && <button className="handoff" disabled={busy} onClick={() => {
      setBusy(true);
      setError("");
      void api(path + "/handoff", session.access_token, {})
        .then(async () => setEvents(await api<Events>(path + "/events", session.access_token)))
        .catch((failure: Error) => setError(failure.message)).finally(() => setBusy(false));
    }}>Talk to a person</button>}
    {error && <p role="alert" className="error">{error}</p>}
  </section>;
}
