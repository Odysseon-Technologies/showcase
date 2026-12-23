import { useState } from "react";
import type { FormEvent } from "react";

import { apiDelete, apiPost, apiPut } from "../api/client";
import type { Decimal } from "../api/types";
import { useAuth } from "../auth";
import { Members } from "../components/Members";
import type { BasicMember } from "../components/Members";
import { SecondFactor } from "../components/SecondFactor";
import { SkuField, useSkuList } from "../components/SkuField";
import type { Named } from "../components/SkuField";
import { Button, DataTable, DateInput, EmptyState, Field, LoadState, More, Pager, Panel, Stat } from "../components/ui";
import type { Column } from "../components/ui";
import { formatDate, formatMoney, formatQty } from "../format";
import { useAction } from "../hooks/useAction";
import type { Action } from "../hooks/useAction";
import { useApi } from "../hooks/useApi";
import { can } from "../roles";

interface Policy {
  id: number;
  sku_id: number | null;
  sku_code: string | null;
  location_id: number | null;
  location_code: string | null;
  review_interval_days: number;
  service_buffer_days: Decimal;
}

interface SupplierItem {
  id: number;
  supplier_code: string;
  sku_code: string;
  lead_time_days: number;
  moq: number;
  pack_qty: number;
  unit_cost: Decimal;
  currency: string;
  capacity_qty: number | null;
}

interface CalendarEvent {
  id: number;
  date: string;
  kind: string;
  name: string;
  known_at: string;
  location_id: number | null;
  location_code: string | null;
}

interface WorkspaceSettings {
  tenant: {
    id: number;
    slug: string;
    name: string;
    currency: string;
    timezone: string;
    second_factor_required: boolean;
    industry_pack: {
      key: string;
      label: string;
      demand_grain: string;
      default_horizon_days: number;
      review_interval_days: number;
      service_buffer_days: number;
      allowed_units: string[];
      perishable: boolean;
      notes: string;
    };
  };
  default_policy: Policy | null;
  policy_overrides: Policy[];
  supplier_items: SupplierItem[];
  calendar_events: CalendarEvent[];
  members: BasicMember[];
}

const PAGE_SIZE = 50;

const SUPPLIER_COLUMNS: Column<SupplierItem>[] = [
  { key: "sku_code", header: "SKU" },
  { key: "supplier_code", header: "Supplier" },
  { key: "lead_time_days", header: "Lead time (days)", align: "right" },
  { key: "pack_qty", header: "Pack size", align: "right", format: formatQty },
  { key: "moq", header: "Minimum order", align: "right", format: formatQty },
  { key: "capacity_qty", header: "Most per order", align: "right", format: (value) => (value === null ? "No limit" : formatQty(value)) },
  { key: "unit_cost", header: "Unit cost", align: "right", cell: (item) => formatMoney(item.unit_cost, item.currency) },
];

function ErrorNotice({ error }: { error: string | null }) {
  return error ? (
    <div className="notice notice-err" role="alert">
      <p>{error}</p>
    </div>
  ) : null;
}

interface SectionProps {
  data: WorkspaceSettings;
  editable: boolean;
  action: Action;
  /** Run a change, then load the settings again. */
  change: (work: () => Promise<unknown>) => void;
}

/** Select a location, or leave it at all of them. */
function LocationField() {
  const locations = useApi<{ items: Named[] }>("/locations");
  return (
    <Field label="Location">
      <select className="input" name="location">
        <option value="">All locations</option>
        {locations.data?.items.map((item) => (
          <option key={item.id} value={item.id}>
            {item.code} · {item.name}
          </option>
        ))}
      </select>
    </Field>
  );
}

const idOrNull = (value: FormDataEntryValue | null) => (value ? Number(value) : null);

/** Other values for one SKU, one location, or one SKU at one location. The most specific exception counts. */
function PolicyException({ interval, buffer, action, change }: Pick<SectionProps, "action" | "change"> & { interval: number; buffer: Decimal }) {
  const skus = useSkuList();
  const [note, setNote] = useState<string | null>(null);

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const sku = idOrNull(form.get("sku"));
    const location = idOrNull(form.get("location"));
    if (sku === null && location === null) {
      setNote("Choose a SKU, a location or both.");
      return;
    }
    setNote(null);
    change(() =>
      apiPut("/settings/policy", {
        sku_id: sku,
        location_id: location,
        review_interval_days: Number(form.get("interval")),
        service_buffer_days: String(form.get("buffer")),
      }),
    );
  }

  return (
    <form className="toolbar" onSubmit={submit} aria-label="Policy exception">
      <SkuField list={skus} all="All SKUs" />
      <LocationField />
      <Field label="Days between orders">
        <input className="input" name="interval" type="number" min={1} max={90} defaultValue={interval} required />
      </Field>
      <Field label="Safety stock (days)">
        <input className="input" name="buffer" type="number" min={0} max={60} step="0.01" defaultValue={Number(buffer)} required />
      </Field>
      <Button type="submit" variant="secondary" disabled={action.busy}>
        Save exception
      </Button>
      {note ? <p role="alert">{note}</p> : null}
    </form>
  );
}

function PolicySection({ data, editable, action, change }: SectionProps) {
  const pack = data.tenant.industry_pack;
  const interval = data.default_policy?.review_interval_days ?? pack.review_interval_days;
  const buffer = data.default_policy?.service_buffer_days ?? pack.service_buffer_days;
  const columns: Column<Policy>[] = [
    { key: "sku_code", header: "SKU", format: (code) => code ?? "All" },
    { key: "location_code", header: "Location", format: (code) => code ?? "All" },
    { key: "review_interval_days", header: "Days between orders", align: "right" },
    { key: "service_buffer_days", header: "Safety stock (days)", align: "right", format: (value) => formatQty(value, 2) },
    ...(editable
      ? [
          {
            key: "id",
            header: "Change",
            cell: (policy) => (
              <Button
                variant="ghost"
                aria-label={`Remove the exception for ${policy.sku_code ?? "all SKUs"} at ${policy.location_code ?? "all locations"}`}
                disabled={action.busy}
                onClick={() => change(() => apiDelete(`/settings/policy/${policy.id}`))}
              >
                Remove
              </Button>
            ),
          } satisfies Column<Policy>,
        ]
      : []),
  ];

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    change(() =>
      apiPut("/settings/policy", {
        review_interval_days: Number(form.get("interval")),
        service_buffer_days: String(form.get("buffer")),
      }),
    );
  }

  return (
    <Panel title="Planning policy">
      <div className="stats">
        <Stat label="Days between orders" value={formatQty(interval)} />
        <Stat
          label="Safety stock (days)"
          value={formatQty(buffer, 2)}
          note={data.default_policy ? "Set by this workspace" : `Default of the ${pack.label} pack`}
        />
      </div>
      {editable ? (
        <form className="toolbar" onSubmit={submit} key={`${interval}-${buffer}`} aria-label="Policy of the workspace">
          <Field label="Days between orders">
            <input className="input" name="interval" type="number" min={1} max={90} defaultValue={interval} required />
          </Field>
          <Field label="Safety stock (days)">
            <input className="input" name="buffer" type="number" min={0} max={60} step="0.01" defaultValue={Number(buffer)} required />
          </Field>
          <Button type="submit" disabled={action.busy}>
            Save policy
          </Button>
        </form>
      ) : null}
      <p className="field-hint">New plans use the change. Existing plans keep the policy they were made with.</p>
      {data.policy_overrides.length > 0 ? (
        <DataTable label="Exceptions to the policy" columns={columns} data={data.policy_overrides} rowKey={(policy) => String(policy.id)} />
      ) : null}
      {editable ? (
        <More label="Set other values for one SKU or location">
          <PolicyException interval={interval} buffer={buffer} action={action} change={change} />
        </More>
      ) : null}
    </Panel>
  );
}

function PasswordSection() {
  const action = useAction();
  const [note, setNote] = useState<string | null>(null);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const element = event.currentTarget;
    const form = new FormData(element);
    setNote(null);
    if (form.get("next") !== form.get("repeat")) {
      setNote("The two new passwords differ.");
      return;
    }
    const saved = await action.run(() =>
      apiPost("/auth/password", { current_password: String(form.get("current")), new_password: String(form.get("next")) }),
    );
    if (saved) {
      element.reset();
      setNote("Password changed. Your other sessions have ended.");
    }
  }

  return (
    <Panel title="Your password">
      <form className="toolbar" onSubmit={(event) => void submit(event)}>
        <Field label="Current password">
          <input className="input" name="current" type="password" autoComplete="current-password" required />
        </Field>
        <Field label="New password (12 or more)">
          <input className="input" name="next" type="password" autoComplete="new-password" minLength={12} maxLength={256} required />
        </Field>
        <Field label="Repeat new password">
          <input className="input" name="repeat" type="password" autoComplete="new-password" required />
        </Field>
        <Button type="submit" disabled={action.busy}>
          Change password
        </Button>
      </form>
      {action.error ? (
        <p className="form-error" role="alert">
          {action.error}
        </p>
      ) : null}
      {note ? <p role="status">{note}</p> : null}
    </Panel>
  );
}

function CalendarSection({ data, editable, action, change }: SectionProps) {
  const columns: Column<CalendarEvent>[] = [
    { key: "date", header: "Date", format: formatDate },
    { key: "name", header: "Event" },
    { key: "kind", header: "Kind" },
    { key: "location_code", header: "Location", format: (code) => code ?? "All" },
    { key: "known_at", header: "Known since", format: formatDate },
    ...(editable
      ? [
          {
            key: "id",
            header: "Change",
            cell: (item) => (
              <Button
                variant="ghost"
                aria-label={`Remove ${item.name}`}
                disabled={action.busy}
                onClick={() => change(() => apiDelete(`/settings/calendar-events/${item.id}`))}
              >
                Remove
              </Button>
            ),
          } satisfies Column<CalendarEvent>,
        ]
      : []),
  ];

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const element = event.currentTarget;
    const form = new FormData(element);
    change(async () => {
      await apiPost("/settings/calendar-events", {
        date: form.get("date"),
        name: form.get("name"),
        kind: form.get("kind"),
        known_at: form.get("known"),
        location_id: idOrNull(form.get("location")),
      });
      element.reset();
    });
  }

  return (
    <Panel title="Calendar">
      <p className="field-hint">Events are kept for reference. The forecasting models do not use them yet.</p>
      <DataTable
        label="Calendar events"
        columns={columns}
        data={data.calendar_events}
        rowKey={(item) => String(item.id)}
        emptyState={<EmptyState title="No events" description="Record holidays, promotions and closures." />}
      />
      {editable ? (
        <form className="toolbar" onSubmit={submit} aria-label="New event">
          <Field label="Date">
            <DateInput name="date" required />
          </Field>
          <Field label="Event name">
            <input className="input" name="name" maxLength={128} required />
          </Field>
          <Field label="Kind">
            <select className="input" name="kind">
              <option value="holiday">Holiday</option>
              <option value="promotion">Promotion</option>
              <option value="closure">Closure</option>
              <option value="other">Other</option>
            </select>
          </Field>
          <LocationField />
          <Field label="Known since">
            <DateInput name="known" required />
          </Field>
          <Button type="submit" variant="secondary" disabled={action.busy}>
            Add event
          </Button>
        </form>
      ) : null}
    </Panel>
  );
}

export default function Settings() {
  const editable = can(useAuth().me?.role, "manage_settings");
  const { data, loading, error, reload } = useApi<WorkspaceSettings>("/settings");
  const action = useAction();
  const [offset, setOffset] = useState(0);

  if (!data) return <LoadState loading={loading} error={error} onRetry={reload} />;
  const pack = data.tenant.industry_pack;
  const section: SectionProps = {
    data,
    editable,
    action,
    change: (work) =>
      void action.run(async () => {
        await work();
        reload();
      }),
  };

  return (
    <div className="stack">
      <ErrorNotice error={action.error} />
      {editable ? null : (
        <div className="notice">
          <p>Only a workspace admin can change these settings.</p>
        </div>
      )}
      <Panel title={data.tenant.name}>
        <dl className="facts">
          <div>
            <dt>Industry pack</dt>
            <dd>{pack.label}</dd>
          </div>
          <div>
            <dt>Currency</dt>
            <dd>{data.tenant.currency}</dd>
          </div>
          <div>
            <dt>Time zone</dt>
            <dd>{data.tenant.timezone}</dd>
          </div>
          <div>
            <dt>Units</dt>
            <dd>{pack.allowed_units.join(", ")}</dd>
          </div>
          <div>
            <dt>Perishable goods</dt>
            <dd>{pack.perishable ? "Yes" : "No"}</dd>
          </div>
        </dl>
        <p className="field-hint">{pack.notes}</p>
      </Panel>
      <PolicySection {...section} />
      <CalendarSection {...section} />
      <Panel title="Supplier terms">
        <DataTable
          label="Terms by SKU and supplier"
          columns={SUPPLIER_COLUMNS}
          data={data.supplier_items.slice(offset, offset + PAGE_SIZE)}
          rowKey={(item) => String(item.id)}
          emptyState={<EmptyState title="No supplier terms" description="Import the supplier terms file. Without it no order can be suggested." />}
        />
        <Pager total={data.supplier_items.length} offset={offset} pageSize={PAGE_SIZE} onMove={setOffset} />
      </Panel>
      <PasswordSection />
      <SecondFactor />
      <Members
        editable={editable}
        members={data.members}
        secondFactorRequired={data.tenant.second_factor_required}
        onRuleChanged={reload}
      />
    </div>
  );
}
