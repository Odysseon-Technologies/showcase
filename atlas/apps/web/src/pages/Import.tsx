import { useState } from "react";
import type { FormEvent } from "react";

import { apiDownload, apiPost, apiUpload } from "../api/client";
import { useAuth } from "../auth";
import { Badge, Button, DataTable, EmptyState, Field, LoadState, Older, Pager, Panel, Stat } from "../components/ui";
import type { BadgeTone, Column } from "../components/ui";
import { count, formatDate, formatQty } from "../format";
import { useAction } from "../hooks/useAction";
import { useApi, useLatest } from "../hooks/useApi";
import { can } from "../roles";
import { useSignal } from "../signal";

interface Batch {
  id: number;
  kind: string;
  filename: string | null;
  status: "staged" | "validated" | "committed" | "rejected";
  rows_total: number;
  rows_valid: number;
  rows_rejected: number;
  warnings: string[];
  /** Sales only: days without a row, about which nobody has said that nothing was sold. */
  missing_days: number;
  created_at: string;
}

interface RowError {
  row: number;
  column: string | null;
  code: string;
  message: string;
}

interface Validation {
  batch: Batch;
  total: number;
  items: RowError[];
}

const PAGE_SIZE = 50;

/** In the order they must be imported: each kind refers to the ones above it. */
const KINDS = [
  ["skus", "SKUs"],
  ["locations", "Locations"],
  ["supplier_items", "Supplier terms"],
  ["sales", "Sales history"],
  ["inventory", "Stock counts"],
  ["open_purchase_orders", "Open purchase orders"],
] as const;
const kindLabel = (kind: string) => KINDS.find(([key]) => key === kind)?.[1] ?? kind;

const TONE: Record<Batch["status"], BadgeTone> = { staged: "neutral", validated: "warn", committed: "ok", rejected: "err" };
const STATUS: Record<Batch["status"], string> = {
  staged: "Uploaded",
  validated: "Waiting for you",
  committed: "Imported",
  rejected: "Refused",
};

const ERROR_COLUMNS: Column<RowError>[] = [
  { key: "row", header: "Row", align: "right", format: (row) => (row === 0 ? "File" : String(row)) },
  { key: "column", header: "Column", format: (column) => column ?? "" },
  { key: "message", header: "Problem" },
];

interface FileColumns {
  matches: boolean;
  headers: string[];
  columns: { name: string; required: boolean; suggestion: string | null }[];
}

interface ColumnChoiceProps {
  found: FileColumns;
  busy: boolean;
  onConfirm: (mapping: Record<string, string>) => void;
  onCancel: () => void;
}

/** A file with other column names. The suggestions come from known names; the person decides. */
function ColumnChoice({ found, busy, onConfirm, onCancel }: ColumnChoiceProps) {
  const [chosen, setChosen] = useState<Record<string, string>>(() => Object.fromEntries(found.columns.map((column) => [column.name, column.suggestion ?? ""])));
  const used = Object.values(chosen).filter(Boolean);
  const missing = found.columns.filter((column) => column.required && !chosen[column.name]);
  const twice = used.find((header, index) => used.indexOf(header) !== index);
  const problem = missing.length > 0 ? `Still to choose: ${missing.map((column) => column.name).join(", ")}.` : twice ? `"${twice}" is chosen twice.` : null;

  return (
    <Panel title="Match the columns">
      <p>The file uses other column names. Check the suggestions before you go on.</p>
      <form
        className="stack"
        onSubmit={(event) => {
          event.preventDefault();
          onConfirm(Object.fromEntries(Object.entries(chosen).filter(([, header]) => header)));
        }}
      >
        <div className="column-choice">
          {found.columns.map((column) => (
            <Field key={column.name} label={column.required ? column.name : `${column.name} (optional)`}>
              <select
                className="input"
                value={chosen[column.name]}
                onChange={(event) => setChosen((before) => ({ ...before, [column.name]: event.target.value }))}
              >
                <option value="">{column.required ? "Choose a column" : "Not in the file"}</option>
                {found.headers.map((header) => (
                  <option key={header} value={header}>
                    {header}
                  </option>
                ))}
              </select>
            </Field>
          ))}
        </div>
        {problem ? <p className="field-hint">{problem}</p> : null}
        <div className="toolbar">
          <Button type="submit" disabled={busy || problem !== null}>
            {busy ? "Checking…" : "Use these columns"}
          </Button>
          <Button variant="ghost" onClick={onCancel}>
            Cancel
          </Button>
        </div>
      </form>
    </Panel>
  );
}

type DaysWithoutRow = "no_sale" | "unknown";

/** A sales file often lists only the days with a sale. Only the person knows what the other days mean, so nothing is preselected. */
function DaysQuestion({ days, answer, onAnswer }: { days: number; answer: DaysWithoutRow | null; onAnswer: (answer: DaysWithoutRow) => void }) {
  const options: [DaysWithoutRow, string, string][] = [
    ["no_sale", "Nothing was sold on those days", "Right only when the file holds every sale of its locations in this period. The days are stored as zero, also for items that are not in the file."],
    ["unknown", "I do not know", "The forecast leaves those days out. An item that sells once a week then looks as if it sells that much every day."],
  ];
  return (
    <fieldset className="choice">
      <legend>About {formatQty(days)} days have no row for an item that sells there. What do they mean?</legend>
      {options.map(([value, label, hint]) => (
        <label key={value}>
          <input type="radio" name="days_without_row" value={value} checked={answer === value} onChange={() => onAnswer(value)} />
          <span>
            {label}
            <small>{hint}</small>
          </span>
        </label>
      ))}
    </fieldset>
  );
}

interface ReviewProps {
  batchId: number;
  editable: boolean;
  onCommitted: () => void;
}

function Review({ batchId, editable, onCommitted }: ReviewProps) {
  const [offset, setOffset] = useState(0);
  const { data, loading, error, reload } = useApi<Validation>(`/imports/${batchId}/validation`, { limit: PAGE_SIZE, offset });
  const commit = useAction();
  const [answer, setAnswer] = useState<DaysWithoutRow | null>(null);

  if (!data) return <LoadState loading={loading} error={error} onRetry={reload} />;
  const { batch } = data;
  const waiting = batch.status === "validated" && batch.rows_valid > 0;
  const asks = batch.missing_days > 0;

  return (
    <Panel
      title={`${kindLabel(batch.kind)}: ${batch.filename ?? `import ${batch.id}`}`}
      actions={<Badge tone={TONE[batch.status]}>{STATUS[batch.status]}</Badge>}
    >
      <div className="stats">
        <Stat label="Rows in file" value={formatQty(batch.rows_total)} />
        <Stat label="Valid rows" value={formatQty(batch.rows_valid)} />
        <Stat label="Rows with problems" value={formatQty(batch.rows_rejected)} />
      </div>
      {batch.warnings.map((warning) => (
        <div className="notice notice-warn" key={warning}>
          <p>{warning}</p>
        </div>
      ))}
      {waiting && editable && asks ? <DaysQuestion days={batch.missing_days} answer={answer} onAnswer={setAnswer} /> : null}
      {batch.status === "committed" && asks ? (
        <div className="notice">
          <p>
            About {formatQty(batch.missing_days)} days without a row are treated as unknown. If nothing was sold on them, upload the file again and choose that.
          </p>
        </div>
      ) : null}
      {waiting && editable ? (
        <div className="notice">
          <p>
            {batch.rows_rejected > 0
              ? `Importing writes the ${count(batch.rows_valid, "valid row")} and leaves out ${formatQty(batch.rows_rejected)}. To include them, correct the file and upload it again.`
              : "Every row passed. Nothing is written until you import."}
            {asks && answer === null ? " First answer the question above." : ""}
          </p>
          <Button
            disabled={commit.busy || (asks && answer === null)}
            onClick={() =>
              void commit.run(async () => {
                await apiPost(`/imports/${batch.id}/commit`, answer ? { days_without_row: answer } : undefined);
                reload();
                onCommitted();
              })
            }
          >
            {commit.busy ? "Importing…" : `Import ${count(batch.rows_valid, "row")}`}
          </Button>
        </div>
      ) : null}
      {commit.error ? (
        <div className="notice notice-err" role="alert">
          <p>{commit.error}</p>
        </div>
      ) : null}
      {data.total > 0 ? (
        <>
          <DataTable label="Problems by row" columns={ERROR_COLUMNS} data={data.items} />
          <Pager total={data.total} offset={offset} pageSize={PAGE_SIZE} onMove={setOffset} />
        </>
      ) : null}
    </Panel>
  );
}

export default function Import() {
  const editable = can(useAuth().me?.role, "import_data");
  const history = useLatest<Batch>("/imports");
  const sum = (count: (batch: Batch) => number) => history.data?.reduce((so, batch) => so + count(batch), 0);
  useSignal(sum((batch) => batch.rows_valid), sum((batch) => batch.rows_total), "rows of the files below are valid");
  const [kind, setKind] = useState<string>(KINDS[0][0]);
  const [open, setOpen] = useState<{ id: number; upload: number } | null>(null); // a file uploaded again keeps its id but is checked again
  const [unmatched, setUnmatched] = useState<{ form: FormData; found: FileColumns; attempt: number } | null>(null);
  const upload = useAction();
  const template = useAction();

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const element = event.currentTarget;
    const form = new FormData(element);
    const file = element.elements.namedItem("file") as HTMLInputElement;
    setOpen(null);
    setUnmatched(null);
    void upload.run(async () => {
      const found = await apiUpload<FileColumns>("/imports/columns", form);
      if (found.matches) await check(form);
      else setUnmatched({ form, found, attempt: Date.now() });
      file.value = "";
    });
  }

  async function check(form: FormData) {
    const batch = await apiUpload<Batch>("/imports", form);
    setOpen((before) => ({ id: batch.id, upload: (before?.upload ?? 0) + 1 }));
    setUnmatched(null);
    history.reload();
  }

  function confirmColumns(form: FormData, mapping: Record<string, string>) {
    form.set("mapping", JSON.stringify(mapping));
    void upload.run(() => check(form));
  }

  const columns: Column<Batch>[] = [
    {
      key: "filename",
      header: "File",
      cell: (batch) => (
        <button type="button" className="link" onClick={() => setOpen({ id: batch.id, upload: 0 })}>
          {batch.filename ?? `Import ${batch.id}`}
        </button>
      ),
    },
    { key: "kind", header: "Data", format: kindLabel },
    { key: "status", header: "Status", cell: (batch) => <Badge tone={TONE[batch.status]}>{STATUS[batch.status]}</Badge> },
    { key: "rows_total", header: "Rows", align: "right", format: formatQty },
    { key: "rows_rejected", header: "Problems", align: "right", format: formatQty },
    { key: "created_at", header: "Uploaded", format: formatDate },
  ];
  const error = upload.error ?? template.error;

  return (
    <div className="stack">
      {editable ? (
        <Panel title="Upload a file">
          <form className="toolbar" onSubmit={submit}>
            <Field label="Data">
              <select className="input" name="kind" value={kind} onChange={(event) => setKind(event.target.value)}>
                {KINDS.map(([key, label], index) => (
                  <option key={key} value={key}>
                    {index + 1}. {label}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="CSV or XLSX file, up to 20 MB">
              <input className="input" name="file" type="file" accept=".csv,.xlsx" required />
            </Field>
            <Button type="submit" disabled={upload.busy}>
              {upload.busy ? "Checking…" : "Check file"}
            </Button>
            <Button
              variant="ghost"
              disabled={template.busy}
              onClick={() => void template.run(() => apiDownload(`/imports/templates/${kind}.csv`, `${kind}-template.csv`))}
            >
              Download template
            </Button>
          </form>
          <p className="field-hint">Import in the numbered order. Sales rows of the same item, location and day in one file are added up; a later file replaces the day. Negative quantities count as returns. Columns may have other names: you then match them. Dates may look like 2026-12-23 or 23/12/2026. Each file is checked first, and nothing is written until you confirm.</p>
          {error ? (
            <div className="notice notice-err" role="alert">
              <p>{error}</p>
            </div>
          ) : null}
        </Panel>
      ) : (
        <div className="notice">
          <p>Your role can see imports but not add them.</p>
        </div>
      )}

      {unmatched ? (
        <ColumnChoice
          key={unmatched.attempt}
          found={unmatched.found}
          busy={upload.busy}
          onConfirm={(mapping) => confirmColumns(unmatched.form, mapping)}
          onCancel={() => setUnmatched(null)}
        />
      ) : null}

      {open ? <Review key={`${open.id}-${open.upload}`} batchId={open.id} editable={editable} onCommitted={history.reload} /> : null}

      <Panel title="Latest imports" actions={<Older onShow={history.showOlder} />}>
        <LoadState loading={history.loading && !history.data} error={history.error} onRetry={history.reload} />
        {history.data ? (
          <DataTable
            label="Files and their results"
            columns={columns}
            data={history.data}
            rowKey={(batch) => String(batch.id)}
            emptyState={<EmptyState title="Nothing imported yet" description="Start with the SKUs file." />}
          />
        ) : null}
      </Panel>
    </div>
  );
}
