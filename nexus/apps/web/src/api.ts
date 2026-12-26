export const publicPreview = import.meta.env.VITE_PUBLIC_PREVIEW === "1";
export type Workspace = { slug: string; name: string; timezone: string; is_demo: boolean };
export type Service = { id: string; slug: string; name: string; duration_minutes: number };
export type Slot = { resource_id: string; resource_name: string; starts_at: string; ends_at: string };
export type Booking = Pick<Slot, "resource_name" | "starts_at" | "ends_at"> & {
  id: string; service_id: string; service_name: string; timezone: string; status: "confirmed" | "cancelled"; version: number; attendance_confirmed_at?: string | null;
};
export type BookingEvent = {
  id: number; kind: string; actor_kind: string | null; created_at: string;
  slot_start: string | null; slot_end: string | null;
  previous_slot_start: string | null; previous_slot_end: string | null;
};
export type BookingDetail = { booking: Booking; events: BookingEvent[] };
export type PublicSession = { id: string; access_token: string; workspace: Workspace };
export type Identity = Workspace & { role: string; user_id: string };
export type Hold = { confirmation_token: string; expires_at: string; slot: Slot };

const sessionEnded = "nexus:session-ended";

export function onSessionEnded(token: string, ended: () => void) {
  function listen(event: Event) {
    if ((event as CustomEvent<string>).detail === token) ended();
  }
  window.addEventListener(sessionEnded, listen);
  return () => window.removeEventListener(sessionEnded, listen);
}

export async function api<T>(path: string, authorization?: string, body?: unknown, method?: "PATCH"): Promise<T> {
  const response = await fetch("/api/v1" + path, {
    credentials: "omit",
    method: method ?? (body === undefined ? "GET" : "POST"),
    headers: {
      ...(authorization ? { Authorization: "Bearer " + authorization } : {}),
      ...(body !== undefined ? { "Content-Type": "application/json" } : {}),
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!response.ok) {
    const error = await response.json().catch(() => null);
    if (response.status === 401 && authorization) {
      window.dispatchEvent(new CustomEvent(sessionEnded, { detail: authorization }));
    }
    throw new Error(typeof error?.detail === "string" ? error.detail : "The request could not be completed.");
  }
  return (response.status === 204 ? undefined : await response.json()) as T;
}

export function localDate(timeZone: string): string {
  const parts = new Intl.DateTimeFormat("en-GB", {
    timeZone, year: "numeric", month: "2-digit", day: "2-digit",
  }).formatToParts();
  const part = (type: string) => parts.find((entry) => entry.type === type)?.value;
  return [part("year"), part("month"), part("day")].join("-");
}

export function formatDateTime(value: string, timeZone: string) {
  return new Intl.DateTimeFormat(undefined, {
    timeZone, dateStyle: "medium", timeStyle: "short",
  }).format(new Date(value));
}

export function formatTime(value: string, timeZone: string) {
  return new Intl.DateTimeFormat(undefined, { timeZone, hour: "numeric", minute: "2-digit" })
    .format(new Date(value));
}

export function availabilityPath(base: string, service: string, day: string) {
  return base + "/availability?" + new URLSearchParams({ service_id: service, start: day, end: day });
}
