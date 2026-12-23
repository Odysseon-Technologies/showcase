import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { api, formatDateTime } from "./api";

type Customer = { id: string; email: string; booking_count: number; created_at: string };
type Lead = { id: string; email: string; stage: string; source: string; created_at: string };
type Ticket = { id: string; topic: string; state: string; priority: string; updated_at: string };
type ServiceSetting = { id: string; name: string; duration_minutes: number; version: number };
type Hours = { resource_id: string; name: string; weekday: number; opens: string; closes: string; version: number };
type Membership = { user_id: string; email: string; role: string; updated_at: string };
type SettingsData = { timezone: string; services: ServiceSetting[]; schedule: Hours[] };

export function Records({ token, timezone }: { token: string; timezone: string }) {
  const [data, setData] = useState<{customers: Customer[]; leads: Lead[]; tickets: Ticket[]} | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    Promise.all([api<Customer[]>("/customers", token), api<Lead[]>("/leads", token), api<Ticket[]>("/tickets", token)])
      .then(([customers, leads, tickets]) => { if (active) setData({ customers, leads, tickets }); })
      .catch((failure: Error) => { if (active) setError(failure.message); });
    return () => { active = false; };
  }, [token]);
  return <section aria-labelledby="records-heading">
    <h3 id="records-heading">Customer records</h3>
    {error && <p role="alert" className="error">{error}</p>}
    {!data && !error && <p role="status">Loading customer records…</p>}
    {data && <>
      <div className="detail"><h4>Customers</h4>
        {data.customers.length ? <ul className="sources">{data.customers.map((customer) =>
          <li key={customer.id}>{customer.email} · {customer.booking_count} bookings</li>)}</ul> : <p>No customers yet.</p>}
      </div>
      <div className="detail"><h4>Leads</h4>
        {data.leads.length ? <ul className="sources">{data.leads.map((lead) =>
          <li key={lead.id}>{lead.email} · {lead.stage} · {lead.source} · {formatDateTime(lead.created_at, timezone)}</li>)}
          </ul> : <p>No leads yet.</p>}
      </div>
      <div className="detail"><h4>Tickets</h4>
        {data.tickets.length ? <ul className="sources">{data.tickets.map((ticket) =>
          <li key={ticket.id}>{ticket.topic} · {ticket.priority} · {ticket.state} · {formatDateTime(ticket.updated_at, timezone)}</li>)}
          </ul> : <p>No tickets yet.</p>}
      </div>
    </>}
  </section>;
}

export function Settings({ token, role, catalogueChanged }: {
  token: string; role: string; catalogueChanged: () => Promise<void>;
}) {
  const [data, setData] = useState<SettingsData | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const edit = role === "admin" || role === "supervisor";
  useEffect(() => {
    let active = true;
    api<SettingsData>("/settings", token).then((value) => { if (active) setData(value); })
      .catch((failure: Error) => { if (active) setError(failure.message); });
    return () => { active = false; };
  }, [token]);

  function submit(event: FormEvent<HTMLFormElement>, path: string, fields: (input: FormData) => object) {
    event.preventDefault();
    const input = new FormData(event.currentTarget);
    setBusy(true);
    setError("");
    setNotice("");
    void api(path, token, fields(input), "PATCH")
      .then(async () => {
        setData(await api<SettingsData>("/settings", token));
        await catalogueChanged();
        setNotice("Settings saved.");
      }).catch((failure: Error) => setError(failure.message)).finally(() => setBusy(false));
  }

  return <section aria-labelledby="settings-heading"><h3 id="settings-heading">Workspace settings</h3>
    {error && <p role="alert" className="error">{error}</p>}
    {notice && <p role="status">{notice}</p>}
    {!data && !error && <p role="status">Loading workspace settings…</p>}
    {data && <>
      <p>{data.timezone}</p>
      <h4 className="bookings-head">Service catalogue</h4>
      {data.services.map((service) => <form className="settings-row" key={service.id + "/" + service.version}
        onSubmit={(event) => submit(event, "/settings/services/" + service.id, (input) => ({
          version: service.version, name: input.get("name"), duration_minutes: Number(input.get("duration")),
        }))}>
        <label>Service name<input name="name" maxLength={120} required defaultValue={service.name} readOnly={!edit} /></label>
        <label>Duration in minutes<input name="duration" type="number" min={5} max={480} required
          defaultValue={service.duration_minutes} readOnly={!edit} /></label>
        {edit && <button disabled={busy}>Save service</button>}
      </form>)}
      <h4 className="bookings-head">Opening hours</h4>
      {data.schedule.map((item) => <form className="settings-row" key={item.resource_id + "/" + item.weekday + "/" + item.version}
        onSubmit={(event) => submit(event, "/settings/resources/" + item.resource_id + "/hours/" + item.weekday, (input) => ({
          version: item.version, opens: input.get("opens"), closes: input.get("closes"),
        }))}>
        <p>{["Monday","Tuesday","Wednesday","Thursday","Friday","Saturday","Sunday"][item.weekday]} · {item.name}</p>
        <label>Opens<input name="opens" type="time" required defaultValue={item.opens.slice(0,5)} readOnly={!edit} /></label>
        <label>Closes<input name="closes" type="time" required defaultValue={item.closes.slice(0,5)} readOnly={!edit} /></label>
        {edit && <button disabled={busy}>Save hours</button>}
      </form>)}
    </>}
  </section>;
}

export function Memberships({ token }: { token: string }) {
  const [members, setMembers] = useState<Membership[] | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    let active = true;
    api<Membership[]>("/settings/memberships", token).then((value) => {
      if (active) setMembers(value);
    }).catch((failure: Error) => { if (active) setError(failure.message); });
    return () => { active = false; };
  }, [token]);

  function change(event: FormEvent<HTMLFormElement>, member: Membership) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setBusy(true);
    setError("");
    setNotice("");
    void api("/settings/memberships/" + member.user_id, token, {
      role: form.get("role"), last_updated: member.updated_at,
    }, "PATCH").then(async () => {
      const updated = await api<Membership[]>("/settings/memberships", token);
      setMembers(updated);
      setNotice("Workspace role saved.");
    }).catch((failure: Error) => setError(failure.message)).finally(() => setBusy(false));
  }

  return <section className="conversation" aria-labelledby="memberships-heading">
    <h4 id="memberships-heading">Workspace roles</h4>
    {error && <p role="alert" className="error">{error}</p>}
    {notice && <p role="status">{notice}</p>}
    {!members && !error && <p role="status">Loading workspace members…</p>}
    {members?.map((member) => <form className="settings-row" key={member.user_id + "/" + member.updated_at}
      onSubmit={(event) => change(event, member)}>
      <label>{member.email}<select name="role" defaultValue={member.role}>
        <option value="admin">Administrator</option><option value="supervisor">Supervisor</option>
        <option value="operator">Operator</option><option value="viewer">Viewer</option>
      </select></label>
      <button disabled={busy}>Save role</button>
    </form>)}
  </section>;
}
