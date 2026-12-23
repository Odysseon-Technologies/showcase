import { useEffect, useRef, useState } from "react";
import type { ButtonHTMLAttributes, InputHTMLAttributes, ReactNode } from "react";

import { NUMBER_LOCALE } from "../format";
import { noteFor } from "../notes";

/**
 * Shared UI primitives for the ATLAS working application.
 *
 * These components only render data handed to them by the caller. They never
 * synthesise values, so every visible number, count and label traces back to
 * an API response.
 */

export type ButtonVariant = "primary" | "secondary" | "ghost";

const BUTTON_CLASS: Record<ButtonVariant, string> = {
  primary: "btn-primary",
  secondary: "btn-secondary",
  ghost: "btn-ghost",
};

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
}

export function Button({
  variant = "primary",
  type = "button",
  className,
  children,
  ...rest
}: ButtonProps) {
  const classes = ["btn", BUTTON_CLASS[variant]];
  if (className) classes.push(className);
  const note = noteFor(children);
  return (
    <button type={type} className={classes.join(" ")} data-note={note} aria-description={note} {...rest}>
      {children}
    </button>
  );
}

export type BadgeTone = "ok" | "warn" | "err" | "neutral";

const BADGE_CLASS: Record<BadgeTone, string> = {
  ok: "badge-ok",
  warn: "badge-warn",
  err: "badge-err",
  neutral: "badge-neutral",
};

export interface BadgeProps {
  tone?: BadgeTone;
  className?: string;
  children: ReactNode;
}

export function Badge({ tone = "neutral", className, children }: BadgeProps) {
  const classes = ["badge", BADGE_CLASS[tone]];
  if (className) classes.push(className);
  return <span className={classes.join(" ")}>{children}</span>;
}

export interface EmptyStateProps {
  title: string;
  description?: string;
  action?: ReactNode;
}

export function EmptyState({ title, description, action }: EmptyStateProps) {
  return (
    <div className="empty-state" role="status">
      <h2>{title}</h2>
      {description ? <p>{description}</p> : null}
      {action}
    </div>
  );
}

export type ColumnAlign = "left" | "right" | "center";

interface ColumnFor<T extends object, K extends keyof T & string> {
  key: K;
  header: string;
  align?: ColumnAlign;
  /**
   * Optional explicit formatter. When omitted, numbers are rendered with
   * `Intl.NumberFormat` and other primitives with `String`.
   */
  format?: (value: T[K]) => string;
  /** Full control over the cell, for badges, links and buttons. Wins over `format`. */
  cell?: (row: T) => ReactNode;
  /** A line under the number, 0 to 1 long, that lets the eye find the large and the bad ones. The number says the same. */
  bar?: (row: T) => { share: number; alert?: boolean } | null;
}

/** Each column's formatter is typed by its own key, so a numeric column gets a number. */
export type Column<T extends object> = {
  [K in keyof T & string]: ColumnFor<T, K>;
}[keyof T & string];

const DEFAULT_NUMBER_FORMAT = new Intl.NumberFormat(NUMBER_LOCALE, {
  maximumFractionDigits: 2,
});

export function formatNumber(value: number): string {
  return DEFAULT_NUMBER_FORMAT.format(value);
}

function cellClass(align: ColumnAlign | undefined): string | undefined {
  return align === "right" ? "num" : undefined;
}

function renderCell<T extends object>(column: Column<T>, row: T): ReactNode {
  if (column.cell) return column.cell(row);
  const value = row[column.key];
  if (column.format) return (column.format as (v: T[keyof T]) => string)(value);
  if (typeof value === "number") return formatNumber(value);
  if (value === null || value === undefined) return "";
  return String(value);
}

/** A table wider than the screen scrolls inside this box. Only then does it take a tab stop, for scrolling with the keys. */
export function TableWrap({ label, className, children }: { label?: string; className?: string; children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  const [scrolls, setScrolls] = useState(false);
  useEffect(() => {
    const box = ref.current;
    if (!box || typeof ResizeObserver === "undefined") return;
    const measure = () => setScrolls(box.scrollWidth > box.clientWidth + 1 || box.scrollHeight > box.clientHeight + 1);
    const observer = new ResizeObserver(measure);
    observer.observe(box);
    if (box.firstElementChild) observer.observe(box.firstElementChild);
    return () => observer.disconnect();
  }, []);
  return (
    <div ref={ref} className={className ? `table-wrap ${className}` : "table-wrap"} role="region" aria-label={label} tabIndex={scrolls ? 0 : undefined}>
      {children}
    </div>
  );
}

function Bar({ value }: { value: { share: number; alert?: boolean } | null }) {
  if (!value || !Number.isFinite(value.share)) return null;
  const width = `${Math.max(0, Math.min(1, value.share)) * 100}%`;
  return (
    <span className="bar" aria-hidden="true">
      <span className={value.alert ? "bar-alert" : undefined} style={{ width }} />
    </span>
  );
}

export interface DataTableProps<T extends object> {
  columns: ReadonlyArray<Column<T>>;
  data: ReadonlyArray<T>;
  /** Accessible name for the table region. */
  label?: string;
  /** Stable row key; falls back to row index. */
  rowKey?: (row: T, index: number) => string;
  /** Overrides the default empty state. */
  emptyState?: ReactNode;
}

export function DataTable<T extends object>({
  columns,
  data,
  label,
  rowKey,
  emptyState,
}: DataTableProps<T>) {
  if (data.length === 0) {
    return (
      emptyState ?? (
        <EmptyState
          title="No data yet — import a dataset to begin"
          description="This table renders only from imported API data."
        />
      )
    );
  }

  return (
    <TableWrap label={label}>
      <table className="table">
        <thead>
          <tr>
            {columns.map((column) => (
              <th
                key={column.header}
                scope="col"
                className={cellClass(column.align)}
              >
                <span data-note={noteFor(column.header)}>{column.header}</span>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {data.map((row, index) => (
            <tr key={rowKey ? rowKey(row, index) : String(index)}>
              {columns.map((column) => (
                <td key={column.header} className={cellClass(column.align)}>
                  {renderCell(column, row)}
                  <Bar value={column.bar?.(row) ?? null} />
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </TableWrap>
  );
}

export interface FieldProps {
  label: string;
  hint?: string;
  /** Exactly one form control. */
  children: ReactNode;
}

export function Field({ label, hint, children }: FieldProps) {
  return (
    <label className="field">
      <span className="field-label">
        <span data-note={noteFor(label)}>{label}</span>
      </span>
      {children}
      {hint ? <span className="field-hint">{hint}</span> : null}
    </label>
  );
}

/**
 * A date that can be typed or picked. A click anywhere in it opens the calendar, not only one on the small icon. The
 * browser puts the cursor on the part that was clicked, often the year, and a date typed from there is refused. So an
 * empty field always starts at its first part, and the limit keeps the year at four digits.
 */
export function DateInput(props: Omit<InputHTMLAttributes<HTMLInputElement>, "type" | "className" | "onClick">) {
  return (
    <input
      min="2000-01-01"
      max="2999-12-31"
      {...props}
      className="input"
      type="date"
      onClick={(event) => {
        const field = event.currentTarget;
        if (field.value === "" && !field.validity.badInput) {
          field.blur();
          field.focus();
        }
        try {
          field.showPicker();
        } catch {
          // An older browser: its own icon and the keyboard still work.
        }
      }}
    />
  );
}

export interface StatProps {
  label: string;
  /** Already formatted, unit included. */
  value: string;
  /** Provenance: as-of date, run id or source. */
  note?: ReactNode;
}

export function Stat({ label, value, note }: StatProps) {
  return (
    <div className="stat" role="group" aria-label={label}>
      <p className="stat-label">
        <span data-note={noteFor(label)}>{label}</span>
      </p>
      <p className="stat-value">{value}</p>
      {note ? <p className="stat-note">{note}</p> : null}
    </div>
  );
}

export interface PagerProps {
  total: number;
  offset: number;
  pageSize: number;
  onMove: (offset: number) => void;
}

/** Which rows are shown, with previous and next. Renders nothing when everything fits on one page. */
export function Pager({ total, offset, pageSize, onMove }: PagerProps) {
  if (total <= pageSize) return null;
  return (
    <nav className="pager" aria-label="Pages">
      <span>
        {formatNumber(offset + 1)} to {formatNumber(Math.min(offset + pageSize, total))} of {formatNumber(total)}
      </span>
      <Button variant="secondary" disabled={offset === 0} onClick={() => onMove(Math.max(0, offset - pageSize))}>
        Previous
      </Button>
      <Button variant="secondary" disabled={offset + pageSize >= total} onClick={() => onMove(offset + pageSize)}>
        Next
      </Button>
    </nav>
  );
}

export function Panel({ title, actions, children }: { title: string; actions?: ReactNode; children: ReactNode }) {
  return (
    <section className="panel" aria-label={title}>
      <header className="panel-head">
        <h2>{title}</h2>
        {actions}
      </header>
      {children}
    </section>
  );
}

/** Shown only while a list has older entries to load. */
export function Older({ onShow }: { onShow: (() => void) | null }) {
  return onShow ? (
    <div>
      <Button variant="ghost" onClick={onShow}>
        Show older
      </Button>
    </div>
  ) : null;
}

/** Detail that most readers do not need at first. Closed until asked for. */
export function More({ label, children }: { label: string; children: ReactNode }) {
  return (
    <details className="more">
      <summary>{label}</summary>
      <div>{children}</div>
    </details>
  );
}

export interface LoadStateProps {
  loading: boolean;
  error: { status: number; message: string } | null;
  onRetry: () => void;
}

/** The one place that renders loading, permission-denied and failed states. Renders nothing once data is ready. */
export function LoadState({ loading, error, onRetry }: LoadStateProps) {
  if (error?.status === 403) {
    return (
      <EmptyState
        title="You do not have access to this"
        description="Your role in this workspace does not include it. Ask a workspace admin if you need it."
      />
    );
  }
  if (error) {
    return (
      <div className="notice notice-err" role="alert">
        <p>{error.message}</p>
        <Button variant="secondary" onClick={onRetry}>
          Try again
        </Button>
      </div>
    );
  }
  return loading ? (
    <p className="loading" role="status">
      Loading…
    </p>
  ) : null;
}
