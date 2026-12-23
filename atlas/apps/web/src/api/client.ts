/**
 * Same-origin JSON client for the ATLAS API.
 *
 * The session lives only in the HttpOnly cookie set by the server. No token is
 * readable from JavaScript, so an injected script cannot steal it.
 */

const API_BASE = "/api/v1";

export const UNAUTHORIZED_EVENT = "atlas:unauthorized";

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export type QueryValue = string | number | boolean | null | undefined;

/** Append the parameters that have a value. */
export function withQuery(path: string, params: Record<string, QueryValue> = {}): string {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== null && value !== undefined && value !== "") query.set(key, String(value));
  }
  const suffix = query.toString();
  return suffix ? `${path}?${suffix}` : path;
}

export function apiPath(path: string, params?: Record<string, QueryValue>): string {
  return API_BASE + withQuery(path, params);
}

/** FastAPI sends `detail` as a string, or as a list of field errors for invalid input. */
function errorMessage(body: unknown, status: number): string {
  const detail = (body as { detail?: unknown } | null)?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((item: { loc?: (string | number)[]; msg?: string }) => `${item.loc?.at(-1) ?? "input"}: ${item.msg ?? "invalid"}`)
      .join("; ");
  }
  return `Request failed (HTTP ${status})`;
}

async function send(url: string, init: RequestInit): Promise<Response> {
  let response: Response;
  try {
    response = await fetch(url, { credentials: "same-origin", ...init });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new ApiError(0, "Cannot reach the ATLAS server. Check your connection and try again.");
  }
  if (response.ok) return response;
  const body: unknown = await response.json().catch(() => null);
  if (response.status === 401) window.dispatchEvent(new Event(UNAUTHORIZED_EVENT));
  throw new ApiError(response.status, errorMessage(body, response.status));
}

async function json<T>(response: Response): Promise<T> {
  return (response.status === 204 ? undefined : await response.json()) as T;
}

function withBody(method: string, body: unknown): RequestInit {
  return { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body ?? {}) };
}

export async function apiGet<T>(
  path: string,
  params?: Record<string, QueryValue>,
  signal?: AbortSignal,
): Promise<T> {
  return json<T>(await send(apiPath(path, params), { signal }));
}

export async function apiPost<T>(path: string, body?: unknown): Promise<T> {
  return json<T>(await send(apiPath(path), withBody("POST", body)));
}

export async function apiPut<T>(path: string, body: unknown): Promise<T> {
  return json<T>(await send(apiPath(path), withBody("PUT", body)));
}

export async function apiPatch<T>(path: string, body: unknown): Promise<T> {
  return json<T>(await send(apiPath(path), withBody("PATCH", body)));
}

export async function apiDelete(path: string): Promise<void> {
  await send(apiPath(path), { method: "DELETE" });
}

export async function apiUpload<T>(path: string, form: FormData): Promise<T> {
  return json<T>(await send(apiPath(path), { method: "POST", body: form }));
}

/** Fetch a file and hand it to the browser as a download, using the server's file name when it sends one. */
export async function apiDownload(path: string, fallbackName: string): Promise<void> {
  const response = await send(apiPath(path), {});
  const name = /filename="?([^";]+)"?/.exec(response.headers.get("Content-Disposition") ?? "")?.[1];
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = name ?? fallbackName;
  link.click();
  URL.revokeObjectURL(url);
}
