import type { Field, Kind, State } from './api'

export const STATE_LABEL: Record<State, string> = {
  queued: 'Waiting',
  processing: 'Reading',
  needs_review: 'Needs review',
  ready_for_review: 'Checks passed',
  awaiting_approval: 'Waiting for approval',
  approved: 'Approved',
  rejected: 'Rejected',
  exported: 'Exported',
  failed: 'Failed',
}

export const ROLE_LABEL: Record<string, string> = {
  tenant_admin: 'Admin',
  uploader: 'Uploader',
  reviewer: 'Reviewer',
  approver: 'Approver',
  auditor: 'Auditor',
}

const TYPE_LABEL: Record<string, string> = {
  invoice: 'Supplier invoice',
  purchase_order: 'Purchase order',
  goods_receipt: 'Goods receipt',
  delivery_note: 'Delivery note',
}
export const typeLabel = (type: string | null) => (type ? (TYPE_LABEL[type] ?? type) : 'Unknown type')

const FAILURE: Record<string, string> = {
  PROCESSING_TIMEOUT: 'Reading took too long and was stopped.',
  PROCESSING_MEMORY_LIMIT: 'The file needed too much memory.',
  PROCESSING_CRASHED: 'The reader stopped unexpectedly on this file.',
  WORKER_LOST: 'Processing was interrupted.',
}
export const failureText = (code: string | null) => (code ? (FAILURE[code] ?? 'The file could not be read.') : '')

/** Adds grouping and at least two decimals to the exact decimal text. It never converts to a floating-point number. */
export function amount(value: string, currency?: string | null): string {
  const negative = value.startsWith('-')
  const [whole = '0', fraction = ''] = value.replace('-', '').split('.')
  const pattern = currency === 'INR' ? /\B(?=(\d{2})*\d{3}$)/g : /\B(?=(\d{3})+$)/g
  return `${negative ? '-' : ''}${whole.replace(pattern, ',')}.${fraction.padEnd(2, '0')}`
}

const DATE = new Intl.DateTimeFormat('en-IN', { day: '2-digit', month: 'short', year: 'numeric', timeZone: 'UTC' })
const MOMENT = new Intl.DateTimeFormat('en-IN', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' })

export function display(kind: Kind, value: string | null, currency?: string | null): string {
  if (value === null) return ''
  if (kind === 'money') return amount(value, currency)
  if (kind === 'date') return DATE.format(new Date(`${value}T00:00:00Z`))
  return value
}

export const moment = (iso: string) => MOMENT.format(new Date(iso))
export const isNumeric = (kind: Kind) => kind === 'money' || kind === 'quantity'
export const slot = (field: Pick<Field, 'key'>, row: number | null) => (row === null ? field.key : `${row}.${field.key}`)
