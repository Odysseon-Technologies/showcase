import { useEffect, useState } from 'react'
import { api, type Cohort, type Insights as Data, type Problem } from './api'
import { typeLabel } from './format'
import { Mast } from './Orders'

const PROBLEM: Record<string, string> = {
  UNKNOWN_DOCUMENT_TYPE: 'Type not recognised',
  REQUIRED_FIELD_MISSING: 'Something required is missing',
  LOW_ENGINE_SCORE: 'Hard to read',
  NO_LINE_ITEMS: 'No line items found',
  LINE_INCOMPLETE: 'A line is incomplete',
  LINE_TOTAL_MISMATCH: 'A line does not multiply',
  SUBTOTAL_MISMATCH: 'Lines do not add up',
  TOTAL_MISMATCH: 'Total does not add up',
  DUPLICATE_FILE: 'Same file twice',
  DUPLICATE_INVOICE: 'Possible duplicate invoice',
  ORDER_NOT_FOUND: 'Order not found',
  ORDER_MISSING: 'No order number',
  PRICE_HIGHER: 'Price higher than ordered',
  NOT_ON_ORDER: 'Item not on the order',
  MORE_THAN_RECEIVED: 'Billed more than arrived',
  RECEIPT_COUNT_MISMATCH: 'Received goods do not add up',
  DELIVERY_DIFFERENCE: 'Delivery was short',
  SHIPMENT_MISSING: 'No shipment number',
  NO_PROOF_OF_DELIVERY: 'No proof of delivery',
  DELIVERY_NOT_CLEAR: 'Delivery note has an open question',
  SHIPMENT_ALREADY_BILLED: 'Shipment billed twice',
}
const SETTING: Record<string, [string, (value: string) => string]> = {
  currency: ['Usual currency', String],
  date_order: ['Dates such as 05-12-2026', (v) => (v === 'DMY' ? 'Day first' : 'Month first')],
  amount_tolerance: ['Totals may differ by', String],
  line_tolerance: ['A line may differ by', String],
  price_tolerance: ['Prices may be higher by', String],
  price_tolerance_percent: ['and by at most', (v) => `${v}%`],
  matching: ['Comparing with orders', (v) => (v === 'required' ? 'Required' : v)],
  shipments: ['Proof of delivery', (v) => (v === 'required' ? 'Required' : v)],
  retention_days: ['Files of finished documents', (v) => `May be deleted after ${v} days`],
}
const plain = (code: string) => PROBLEM[code] ?? code.toLowerCase().replaceAll('_', ' ').replace(/^./, (c) => c.toUpperCase())
const seconds = (ms: number | null) => (ms === null ? '–' : `${(ms / 1000).toFixed(1)} s`)
const share = (part: number, all: number) => (all === 0 ? '–' : `${Math.round((100 * part) / all)}%`)

export function Insights({ onSignedOut }: { onSignedOut: () => void }) {
  const [data, setData] = useState<Data | null>(null)
  const [error, setError] = useState('')
  useEffect(() => {
    api.insights().then(setData, (problem: Problem) => (problem.status === 401 ? onSignedOut() : setError(problem.message)))
  }, [onSignedOut])

  const passed = data ? data.documents - data.first_check_failed : 0
  const changed = data ? data.values.corrected : 0
  const all = data ? data.values.corrected + data.values.confirmed + data.values.extracted : 0
  const most = Math.max(1, ...(data?.problems.map((p) => p.documents) ?? []))
  return (
    <main className="queue">
      <Mast>
        {!data ? 'Insights' : data.documents === 0 ? 'Nothing read yet.' : `${data.documents} ${data.documents === 1 ? 'document' : 'documents'} read.`}{' '}
        {data && data.documents > 0 && <em>{passed === 0 ? 'None' : passed} passed every check straight away.</em>}
      </Mast>
      {error && (
        <p className="error-text note" role="alert">
          {error}
        </p>
      )}
      {data && (
        <div className="order insights">
          <div>
            <section>
              <h2>Open problems now</h2>
              {data.problems.length === 0 ? (
                <p className="note">None.</p>
              ) : (
                <table className="bars">
                  <tbody>
                    {data.problems.map((p) => (
                      <tr key={p.code}>
                        <th scope="row">{plain(p.code)}</th>
                        <td className="number">{p.documents}</td>
                        <td aria-hidden="true">
                          <i style={{ width: `${(100 * p.documents) / most}%` }} />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
              <p className="hint">Documents with each problem. One document can have several.</p>
            </section>
            {data.evaluation && <Accuracy known={data.evaluation['known layouts']} unseen={data.evaluation['unseen layouts']} />}
          </div>
          <aside>
            <h2>Reading</h2>
            <ul>
              {data.types.map((t) => (
                <li key={t.type ?? 'unknown'}>
                  <span>{typeLabel(t.type)}</span> {t.documents}
                </li>
              ))}
              <li>
                <span>Values corrected by a person</span> {changed} of {all}
              </li>
              {(['digital', 'scanned'] as const).map((kind) => (
                <li key={kind}>
                  <span>{kind === 'digital' ? 'Digital PDF' : 'Scan or photo'}, usual time</span> {seconds(data.speed[kind].p50_ms)}
                  <small>
                    {data.speed[kind].documents} read, slowest 5% over {seconds(data.speed[kind].p95_ms)}
                  </small>
                </li>
              ))}
            </ul>
            <h2>How it reads</h2>
            <ul>
              {data.schemas.map((s) => (
                <li key={s.key}>
                  <span>{s.label}</span> rules v{s.version}
                </li>
              ))}
              <li>
                <span>Scans</span> {data.engines?.ocr ?? 'RapidOCR, on this computer'}
              </li>
              <li>
                <span>Language model</span> Not used
              </li>
            </ul>
            <h2>Settings</h2>
            <ul>
              {Object.entries(data.settings).map(([key, value]) => (
                <li key={key}>
                  <span>{SETTING[key]?.[0] ?? key}</span> {SETTING[key]?.[1](String(value)) ?? String(value)}
                </li>
              ))}
            </ul>
          </aside>
        </div>
      )}
    </main>
  )
}

function Accuracy({ known, unseen }: { known?: Cohort; unseen?: Cohort }) {
  if (!known || !unseen) return null
  const rows: [string, (c: Cohort) => string][] = [
    ['Values read correctly', (c) => `${share(c.correct, c.values)}`],
    ['Left empty for a person', (c) => `${share(c.empty, c.values)}`],
    ['Read wrongly', (c) => `${c.wrong} of ${c.values}`],
    ['Wrong and not noticed', (c) => String(c.silent_wrong)],
    ['Simple text search, for comparison', (c) => `${share(c.simple_method.correct, c.values)}`],
  ]
  return (
    <section>
      <h2>Accuracy test</h2>
      <div className="table-wrap" role="region" aria-label="Accuracy test" tabIndex={0}>
        <table className="lines">
          <thead>
            <tr>
              <th scope="col">Made-up documents, tested before release</th>
              <th scope="col" className="number">
                Known designs ({known.documents})
              </th>
              <th scope="col" className="number">
                Unseen designs ({unseen.documents})
              </th>
            </tr>
          </thead>
          <tbody>
            {rows.map(([label, of]) => (
              <tr key={label}>
                <th scope="row">{label}</th>
                <td className="number">{of(known)}</td>
                <td className="number">{of(unseen)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="hint">This says how PRISM did on our own test documents. It is not a promise about yours: a new supplier design needs to be set up first.</p>
    </section>
  )
}
