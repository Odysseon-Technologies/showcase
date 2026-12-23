export type State = 'queued' | 'processing' | 'needs_review' | 'ready_for_review' | 'awaiting_approval' | 'approved' | 'rejected' | 'exported' | 'failed'

export type Me = {
  name: string
  email: string
  role: string
  workspace: string
  is_demo: boolean
  can_upload: boolean
  can_correct: boolean
  can_import: boolean
  can_export: boolean
  can_download: boolean
  uses_orders: boolean
}

export type Summary = {
  id: string
  filename: string
  state: State
  document_type: string | null
  page_count: number
  version: number
  failure_code: string | null
  created_at: string
}

export type QueueRow = Summary & {
  uploaded_by: string
  blocking_issues: number
  warnings: number
  vendor_name: string | null
  number: string | null
  currency: string | null
  total: string | null
}

export type Queue = { counts: Record<State, number>; next_cursor: string | null; documents: QueueRow[] }

export type Kind = 'text' | 'reference' | 'date' | 'currency' | 'money' | 'quantity'

export type Field = {
  id: string
  key: string
  label: string
  kind: Kind
  required: boolean
  raw: string | null
  read_value: string | null
  value: string | null
  status: 'extracted' | 'unresolved' | 'corrected' | 'confirmed'
  page: number | null
  box: [number, number, number, number] | null
  evidence: 'box' | 'page' | 'none'
  method: string | null
  engine_score: number | null
}

export type Issue = {
  code: string
  severity: 'blocking' | 'warning'
  message: string
  field_keys: string[]
  row: number | null
  details: Record<string, string>
  /** This person may accept it as a known difference. */
  acceptable: boolean
}

export type Page = { index: number; width: number; height: number; text_source: 'native' | 'ocr'; mean_engine_score: number | null }

/** One order line and everything that has happened to it. Quantities are exact decimal text. */
export type Tally = {
  sku: string | null
  description: string
  unit: string | null
  order_price: string
  ordered: string
  accepted: string
  rejected: string
  billed_before: string
  waiting: string
  left: string
}

export type Compared = { row: number; order_line: number | null; how: string | null; quantity: string | null; price: string | null } & Partial<Tally>

export type Receipt = { reference: string; received_on: string; source: string; document_id: string | null }

export type Match = {
  order: { id: string; reference: string; vendor: string; currency: string }
  receipts: Receipt[]
  lines: Compared[]
}

type OrderHead = {
  id: string
  reference: string
  vendor: string
  currency: string
  source: string
  document_id: string | null
  created_at: string
}

export type OrderRow = OrderHead & { items: number; complete_items: number; started_items: number; waiting_invoices: number }

export type Order = OrderHead & {
  lines: ({ line: number } & Tally)[]
  receipts: Receipt[]
  not_counted: string[]
  problems: string[]
  invoices: { document_id: string; number: string; state: State }[]
}

export type Imported = {
  kind: 'orders' | 'receipts'
  added: string[]
  updated: string[]
  unchanged: number
  refused: { row: number; reference: string; reason: string }[]
}

export type Action = 'submit' | 'approve' | 'reject' | 'reopen' | 'accept'

export type Decision = {
  status: 'submitted' | 'approved' | 'rejected' | 'cancelled'
  submitted_by: string | null
  submitted_at: string
  decided_by: string | null
  decided_at: string | null
  reason: string | null
  cancelled_because: string | null
  outdated_because: string | null
}

export type ReadyInvoice = {
  id: string
  version: number
  vendor: string
  number: string
  currency: string
  total: string
  approved_by: string
  approved_at: string
}

export type Exports = {
  ready: ReadyInvoice[]
  exports: { id: string; number: number; created_by: string; created_at: string; invoices: number }[]
}

export type Detail = Summary & {
  actions: Action[]
  /** Why this person may not decide, when they worked on the invoice themselves. */
  not_yours: string | null
  decision: Decision | null
  sha256: string
  schema_label: string | null
  can_correct: boolean
  run: { schema_version: number | null; engines: Record<string, string | null>; duration_ms: number } | null
  pages: Page[]
  fields: Field[]
  line_columns: { key: string; label: string; kind: Kind }[]
  lines: { row: number; cells: Record<string, Field> }[]
  issues: Issue[]
  /** True when this workspace compares invoices with orders and this is an invoice. */
  matching: boolean
  match: Match | null
  /** The order that a purchase order or goods receipt counts towards. */
  order: { id: string; reference: string } | null
  /** Logistics: the delivery notes of a freight bill, or the bills of a delivery note. */
  shipment: { reference: string | null; documents: { id: string; filename: string; type: string; state: State }[] } | null
  can_choose_type: boolean
  chosen_type: string | null
  types: { key: string; label: string }[]
  /** The file, page pictures and page text were deleted then. The values stay. */
  content_deleted_at: string | null
}

export type Cohort = {
  documents: number
  values: number
  correct: number
  empty: number
  wrong: number
  silent_wrong: number
  simple_method: { correct: number; wrong: number }
}

type Speed = { documents: number; p50_ms: number | null; p95_ms: number | null }

export type Insights = {
  documents: number
  first_check_failed: number
  types: { type: string | null; documents: number }[]
  speed: { digital: Speed; scanned: Speed }
  values: { extracted: number; confirmed: number; corrected: number }
  problems: { code: string; documents: number }[]
  settings: Record<string, string | number>
  schemas: { key: string; label: string; version: number }[]
  engines: Record<string, string | null> | null
  evaluation: Record<string, Cohort> | null
}

export type HistoryEvent = { id: number; action: string; actor: string | null; details: Record<string, unknown>; at: string }

export class Problem extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
  ) {
    super(message)
  }
}

async function call<T>(path: string, init: RequestInit = {}): Promise<T> {
  let response: Response
  try {
    response = await fetch(`/api/v1${path}`, { ...init, headers: { 'X-PRISM-Request': '1', ...init.headers } })
  } catch {
    throw new Problem(0, 'OFFLINE', 'PRISM is not reachable. Check that it is running, then try again.')
  }
  if (response.status === 204) return undefined as T
  const body = await response.json().catch(() => null)
  if (!response.ok) {
    throw new Problem(response.status, body?.error?.code ?? 'UNKNOWN', body?.error?.message ?? 'Something went wrong.')
  }
  return body as T
}

const json = (method: string, body: unknown): RequestInit => ({
  method,
  body: JSON.stringify(body),
  headers: { 'Content-Type': 'application/json' },
})

export const api = {
  me: () => call<Me>('/auth/me'),
  demoAccounts: () =>
    call<{ accounts: { email: string; name: string; role: string; workspace: string }[] }>('/auth/demo-accounts'),
  signIn: (email: string, password: string) => call<Me>('/auth/sign-in', json('POST', { email, password })),
  signOut: () => call<void>('/auth/sign-out', { method: 'POST' }),
  queue: (state: State | null, cursor?: string) => {
    const query = new URLSearchParams()
    if (state) query.set('state', state)
    if (cursor) query.set('cursor', cursor)
    return call<Queue>(`/documents?${query}`)
  },
  document: (id: string) => call<Detail>(`/documents/${id}`),
  history: (id: string) => call<{ events: HistoryEvent[] }>(`/documents/${id}/history`),
  upload: (file: File) => {
    const body = new FormData()
    body.append('file', file)
    return call<Summary>('/documents', { method: 'POST', body })
  },
  retry: (id: string) => call<{ job_id: string }>(`/documents/${id}/process`, { method: 'POST' }),
  correct: (id: string, field: string, value: string, reason: string, expected_version: number) =>
    call<Detail>(`/documents/${id}/fields/${field}`, json('PATCH', { value, reason, expected_version })),
  chooseLine: (id: string, row: number, order_line: number, reason: string, expected_version: number) =>
    call<Detail>(`/documents/${id}/lines/${row}/order-line`, json('POST', { order_line, reason, expected_version })),
  act: (id: string, action: Action, body: { expected_version: number; reason?: string; code?: string; row?: number | null }) =>
    call<Detail>(`/documents/${id}/${action}`, json('POST', body)),
  addLine: (id: string, reason: string, expected_version: number) => call<Detail>(`/documents/${id}/lines`, json('POST', { reason, expected_version })),
  removeLine: (id: string, row: number, reason: string, expected_version: number) =>
    call<Detail>(`/documents/${id}/lines/${row}/remove`, json('POST', { reason, expected_version })),
  chooseType: (id: string, document_type: string, expected_version: number) =>
    call<Detail>(`/documents/${id}/type`, json('POST', { document_type, expected_version })),
  insights: () => call<Insights>('/insights'),
  exports: () => call<Exports>('/exports'),
  createExport: (request_key: string, invoices: { id: string; version: number }[]) =>
    call<{ id: string; number: number }>('/exports', json('POST', { request_key, invoices })),
  exportFile: (id: string, format: 'csv' | 'json') => `/api/v1/exports/${id}/download?format=${format}`,
  orders: (q: string) => call<{ total: number; orders: OrderRow[] }>(`/orders?${new URLSearchParams({ q })}`),
  order: (id: string) => call<Order>(`/orders/${id}`),
  importList: (file: File) => {
    const body = new FormData()
    body.append('file', file)
    return call<Imported>('/procurement/imports', { method: 'POST', body })
  },
  pageImage: (id: string, page: number) => `/api/v1/documents/${id}/pages/${page}/image`,
}
