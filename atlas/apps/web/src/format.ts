import type { Decimal } from "./api/types";

/** The one place that decides how numbers and dates are written. */
export const NUMBER_LOCALE = "en-IN";
export const DATE_LOCALE = "en-GB";

/** Shown wherever a figure does not exist, so a missing value never looks like zero. */
export const NOT_AVAILABLE = "N/A";

type Maybe<T> = T | null | undefined;

function toNumber(value: Maybe<Decimal>): number | null {
  if (value === null || value === undefined || value === "") return null;
  const number = Number(value);
  return Number.isFinite(number) ? number : null;
}

export function formatQty(value: Maybe<Decimal>, digits = 0): string {
  const number = toNumber(value);
  return number === null
    ? NOT_AVAILABLE
    : new Intl.NumberFormat(NUMBER_LOCALE, { maximumFractionDigits: digits }).format(number);
}

export function formatMoney(value: Maybe<Decimal>, currency: Maybe<string>): string {
  const number = toNumber(value);
  if (number === null || !currency) return NOT_AVAILABLE;
  return new Intl.NumberFormat(NUMBER_LOCALE, { style: "currency", currency, currencyDisplay: "code" }).format(number);
}

/** `value` is a ratio: 0.153 renders as 15.3%. */
export function formatPercent(value: Maybe<Decimal>, digits = 1): string {
  const number = toNumber(value);
  return number === null
    ? NOT_AVAILABLE
    : new Intl.NumberFormat(NUMBER_LOCALE, { style: "percent", maximumFractionDigits: digits }).format(number);
}

/** "1 line", "2 lines". */
export const count = (value: Maybe<Decimal>, noun: string) => `${formatQty(value)} ${noun}${toNumber(value) === 1 ? "" : "s"}`;

/** A plain date stays as it is. A moment, which has a time and a zone, shows the day it was where the person is. */
export function formatDate(value: Maybe<string>): string {
  if (value && /T.*(Z|[+-]\d{2}:?\d{2})$/.test(value)) value = localDay(new Date(value));
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(value ?? "");
  if (!match) return NOT_AVAILABLE;
  const date = new Date(Date.UTC(Number(match[1]), Number(match[2]) - 1, Number(match[3])));
  return new Intl.DateTimeFormat(DATE_LOCALE, {
    day: "2-digit",
    month: "short",
    year: "numeric",
    timeZone: "UTC",
  }).format(date);
}

/** The date some days after an ISO date, as an ISO date. */
export function addDays(value: string, days: number): string {
  const date = new Date(`${value.slice(0, 10)}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() + days);
  return date.toISOString().slice(0, 10);
}

/** Whole days from one ISO date to another. */
export const daysBetween = (from: string, to: string) => Math.round((Date.parse(to.slice(0, 10)) - Date.parse(from.slice(0, 10))) / 86_400_000);

/** The day of a moment where the person is, as an ISO date. */
const localDay = (moment: Date) => new Date(moment.getTime() - moment.getTimezoneOffset() * 60_000).toISOString().slice(0, 10);

export const today = () => localDay(new Date());

/** Sentences from the server hold ISO dates. This writes them like every other date on the page. */
export const withDates = (text: string) => text.replace(/\b\d{4}-\d{2}-\d{2}\b/g, (date) => formatDate(date));

/** "late_inbound" reads as "late inbound". */
export const readable = (code: string) => code.replaceAll("_", " ");
