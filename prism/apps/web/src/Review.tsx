import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent, type KeyboardEvent } from 'react'
import { api, type Detail, type Field, type HistoryEvent, type Issue, Problem } from './api'
import { ABOUT_ORDER, Compare, isCompared } from './Compare'
import { display, failureText, isNumeric, moment, slot, typeLabel } from './format'
import { AddLine, ChooseType } from './Change'
import { Accept, DecisionBar, DecisionNote } from './Decision'
import { Thread } from './Thread'
import { Link, ribbon, Status, useSize } from './ui'

type Item = { field: Field; row: number | null; id: string }
type View = 'values' | 'order' | 'history'

const WIDE = '(min-width: 60.01rem)'

export function Review({ id, onSignedOut }: { id: string; onSignedOut: () => void }) {
  const [doc, setDoc] = useState<Detail | null>(null)
  const [problem, setProblem] = useState<Problem | null>(null)
  const [selected, setSelected] = useState<string | null>(null)
  const [page, setPage] = useState(0)
  const [view, setView] = useState<View>('values')

  const load = useCallback(async () => {
    try {
      setDoc(await api.document(id))
      setProblem(null)
    } catch (caught) {
      if ((caught as Problem).status === 401) onSignedOut()
      else setProblem(caught as Problem)
    }
  }, [id, onSignedOut])

  useEffect(() => {
    load()
  }, [load])

  const waiting = doc?.state === 'queued' || doc?.state === 'processing'
  useEffect(() => {
    if (!waiting) return
    const timer = setInterval(load, 1200)
    return () => clearInterval(timer)
  }, [waiting, load])

  const items = useMemo<Item[]>(() => {
    if (!doc) return []
    return [
      ...doc.fields.filter((f) => f.kind !== 'money').map((field) => ({ field, row: null, id: slot(field, null) })),
      ...doc.lines.flatMap((line) =>
        doc.line_columns.flatMap((c) => {
          const field = line.cells[c.key]
          return field ? [{ field, row: line.row, id: slot(field, line.row) }] : []
        }),
      ),
      ...doc.fields.filter((f) => f.kind === 'money').map((field) => ({ field, row: null, id: slot(field, null) })),
    ]
  }, [doc])

  const flagged = useMemo(() => {
    const ids = new Set<string>()
    for (const issue of doc?.issues ?? [])
      if (issue.severity === 'blocking') for (const key of issue.field_keys) ids.add(slot({ key }, issue.row))
    return ids
  }, [doc])

  const select = useCallback(
    (itemId: string) => {
      setSelected(itemId)
      setView((now) => (now === 'order' && doc && isCompared(doc, itemId) ? 'order' : 'values'))
      const target = items.find((i) => i.id === itemId)?.field
      if (target?.page != null) setPage(target.page)
    },
    [items, doc],
  )

  /** Goes to the first problem of `next`, in the view that explains it. Returns false when there is none. */
  const showProblem = (next: Detail, trace: boolean) => {
    for (const issue of next.issues) {
      const target = issueTarget(issue, items)
      const about = ABOUT_ORDER.has(issue.code) && next.match !== null
      if (!target && !about) continue
      setView(about ? 'order' : 'values')
      const visible = target && (!about || isCompared(next, target)) ? target : null
      setSelected(trace ? visible : null)
      const page = items.find((i) => i.id === visible)?.field.page
      if (trace && page != null) setPage(page)
      return true
    }
    return false
  }

  // Start at the first problem, already traced to the page.
  const opened = useRef(false)
  const scroller = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (opened.current || !doc || waiting) return
    opened.current = true
    showProblem(doc, matchMedia(WIDE).matches)
  })

  // Opening the panel shrinks the list, so bring the chosen value back into sight.
  useEffect(() => {
    if (selected) document.getElementById(`value-${selected}`)?.scrollIntoView({ block: 'nearest' })
  }, [selected])

  if (problem && !doc) {
    return (
      <main className="message">
        <h1>{problem.status === 404 ? 'Document not found' : 'This document could not be loaded'}</h1>
        <p>{problem.status === 404 ? 'It does not exist, or it belongs to another workspace.' : problem.message}</p>
        <Link to="/" className="button primary">
          Back to the work queue
        </Link>
      </main>
    )
  }
  if (!doc) return <main className="message" aria-busy="true" />

  const current = items.find((i) => i.id === selected) ?? null
  const currency = doc.fields.find((f) => f.key === 'currency')?.value ?? null

  // After a correction, go to the next problem, or back to the top when none is left.
  const saved = (next: Detail) => {
    setDoc(next)
    if (!showProblem(next, true)) {
      setSelected(null)
      scroller.current?.scrollTo({ top: 0, behavior: 'smooth' })
    }
  }

  // A line that was just added is empty, so open its first missing value.
  const added = (next: Detail) => {
    const line = next.lines.at(-1)!
    const empty = next.line_columns.find((c) => line.cells[c.key]?.required)
    setDoc(next)
    setView('values')
    setSelected(empty ? slot(empty, line.row) : null)
  }

  const vendor = doc.fields.find((f) => f.key === 'vendor_name')?.value
  const read = !waiting && doc.state !== 'failed'
  const views: [View, string][] = [['values', 'Values'], ...(read && doc.matching ? [['order', 'Order'] as [View, string]] : []), ['history', 'History']]
  const findings = (issues: Issue[]) => <Issues doc={doc} issues={issues} items={items} selected={selected} onSelect={select} onSaved={saved} />
  const tracing = view !== 'history'

  return (
    <main className="review" onKeyDown={(e) => e.key === 'Escape' && setSelected(null)}>
      {doc.pages.length > 0 ? (
        <PageView doc={doc} items={items} flagged={flagged} current={current} page={page} onPage={setPage} onSelect={select} />
      ) : (
        <section className="page-pane empty">
          {waiting && <Reading />}
          <p>
            {waiting
              ? 'The page appears here when PRISM has finished reading it.'
              : doc.content_deleted_at
                ? `The file and its pictures were deleted on ${moment(doc.content_deleted_at)}, as this workspace asks. The values and the history stay.`
                : 'No page picture is available.'}
          </p>
        </section>
      )}

      <section className="value-pane" aria-label="Extracted values">
        <div className="review-head">
          <h1>{vendor ?? doc.filename}</h1>
          <Status state={doc.state} />
          <p>{[vendor && doc.filename, read && typeLabel(doc.document_type)].filter(Boolean).join(', ')}</p>
          <div className="switch" role="group" aria-label="View">
            {views.map(([key, label]) => (
              <button key={key} aria-pressed={view === key} onClick={() => (setView(key), key === 'order' && selected && !isCompared(doc, selected) && setSelected(null))}>
                {label}
              </button>
            ))}
          </div>
        </div>
        <div className="scroll" ref={scroller}>
          {view === 'history' ? (
            <History id={doc.id} version={doc.version} items={items} currency={currency} />
          ) : waiting ? (
            <p className="note" role="status">
              {doc.state === 'queued' ? 'Waiting for the reader.' : 'Reading the document. Scans take a few seconds per page.'}
            </p>
          ) : doc.state === 'failed' ? (
            <div className="note">
              <p>{failureText(doc.failure_code)} No values were saved.</p>
              <button className="primary" onClick={() => api.retry(doc.id).then(load, setProblem)}>
                Try again
              </button>
              {problem && <p className="error-text">{problem.message}</p>}
            </div>
          ) : view === 'order' ? (
            <>
              <DecisionNote doc={doc} />
              <Compare
              doc={doc}
              cell={(field, row) => (
                <Value field={field} row={row} currency={currency} flagged={flagged} selected={selected} onSelect={select} />
              )}
              findings={findings}
              onSaved={saved}
              onReload={load}
            />
            </>
          ) : (
            <>
              <DecisionNote doc={doc} />
              {(doc.issues.length > 0 || !['approved', 'rejected', 'exported'].includes(doc.state)) && findings(doc.issues)}
              {doc.can_choose_type && doc.document_type === null && <ChooseType doc={doc} onSaved={setDoc} />}
              {doc.fields.length > 0 && (
                <Values doc={doc} items={items} flagged={flagged} selected={selected} currency={currency} onSelect={select} onAdded={added} />
              )}
              {doc.can_choose_type && doc.document_type !== null && <ChooseType key={doc.version} doc={doc} onSaved={setDoc} />}
            </>
          )}
        </div>
        {tracing && current && (
          <Inspector
            key={`${current.id}-${doc.version}`}
            doc={doc}
            item={current}
            currency={currency}
            onSaved={saved}
            onReload={load}
            onClose={() => setSelected(null)}
          />
        )}
        {doc.document_type === 'invoice' && !(tracing && current && doc.can_correct) && (
          <DecisionBar key={doc.version} doc={doc} onSaved={(next) => (setDoc(next), setSelected(null))} onReload={load} />
        )}
      </section>
      {tracing && current?.field.box && <Thread key={`${view}${current.id}`} id={current.id} />}
    </main>
  )
}

/** Shown while the reader works on the file. */
function Reading() {
  const lines = ribbon(
    [[0, 40], [150, 0], [230, 130], [330, 100], [430, 70], [500, 100], [600, 100]],
    [[0, 170], [160, 190], [220, 60], [330, 110], [440, 160], [500, 100], [600, 100]],
    20,
  )
  return (
    <svg className="reading" viewBox="0 0 600 200" aria-hidden="true">
      {lines.map((d, i) => (
        <path key={i} d={d} pathLength={1} style={{ animationDelay: `${i * 45}ms` }} />
      ))}
    </svg>
  )
}

function PageView(props: {
  doc: Detail
  items: Item[]
  flagged: Set<string>
  current: Item | null
  page: number
  onPage: (page: number) => void
  onSelect: (id: string) => void
}) {
  const { doc, items, flagged, current, page, onPage, onSelect } = props
  const [zoom, setZoom] = useState(1)
  const marker = useRef<HTMLButtonElement>(null)
  const info = doc.pages[page]!

  useEffect(() => {
    marker.current?.scrollIntoView({ block: 'center', inline: 'center', behavior: 'smooth' })
  }, [current?.id, page, zoom])

  return (
    <section className="page-pane" aria-label="Document page">
      <div className="page-tools">
        {doc.pages.length > 1 &&
          doc.pages.map((p) => (
            <button key={p.index} aria-pressed={p.index === page} onClick={() => onPage(p.index)}>
              Page {p.index + 1}
            </button>
          ))}
        <p>{info.text_source === 'ocr' ? 'Scanned page, read with OCR' : 'Digital page, text read directly'}</p>
        <button onClick={() => setZoom((z) => Math.max(1, z - 0.5))} disabled={zoom === 1} aria-label="Zoom out">
          <svg viewBox="0 0 16 16" aria-hidden="true">
            <path d="M3 8h10" />
          </svg>
        </button>
        <span className="zoom">{zoom * 100}%</span>
        <button onClick={() => setZoom((z) => Math.min(3, z + 0.5))} disabled={zoom === 3} aria-label="Zoom in">
          <svg viewBox="0 0 16 16" aria-hidden="true">
            <path d="M3 8h10M8 3v10" />
          </svg>
        </button>
      </div>
      <div className="page-scroll">
        <div className="sheet" style={{ width: `${zoom * 100}%`, aspectRatio: `${info.width} / ${info.height}` }}>
          <img src={api.pageImage(doc.id, page)} alt={`Page ${page + 1} of ${doc.filename}`} />
          {items.map(({ field, id }) => {
            if (field.page !== page || !field.box) return null
            const [x0, y0, x1, y1] = field.box
            const active = current?.id === id
            return (
              <button
                key={id}
                ref={active ? marker : undefined}
                data-id={id}
                tabIndex={-1}
                aria-hidden="true"
                title={field.label}
                className={`mark${active ? ' active' : ''}${flagged.has(id) ? ' flagged' : ''}`}
                style={{ left: `${x0 * 100}%`, top: `${y0 * 100}%`, width: `${(x1 - x0) * 100}%`, height: `${(y1 - y0) * 100}%` }}
                onClick={() => onSelect(id)}
              />
            )
          })}
        </div>
      </div>
    </section>
  )
}

const issueTarget = (issue: Issue, items: Item[]) =>
  issue.field_keys.map((key) => slot({ key }, issue.row)).find((id) => items.some((item) => item.id === id))

const PASSED: Record<string, string> = {
  invoice: 'The amounts add up and nothing required is missing.',
  purchase_order: 'The amounts add up and nothing required is missing.',
  goods_receipt: 'The quantities add up and nothing required is missing.',
  delivery_note: 'Everything that was sent arrived in good order.',
}

function Issues(props: { doc: Detail; issues: Issue[]; items: Item[]; selected: string | null; onSelect: (id: string) => void; onSaved: (doc: Detail) => void }) {
  const { doc, issues, items, selected, onSelect, onSaved } = props
  if (issues.length === 0) {
    return (
      <div className="finding passed">
        <p>Every check passed.</p>
        <small>
          {PASSED[doc.document_type ?? '']}
          {doc.match && ` It agrees with order ${doc.match.order.reference} and with the goods that arrived.`}
          {doc.document_type === 'invoice' && doc.shipment && ` Shipment ${doc.shipment.reference} has a clear delivery note.`}
          {doc.order && (
            <>
              {' '}
              It counts towards{' '}
              <Link to={`/orders/${doc.order.id}`} className="text-link">
                order {doc.order.reference}
              </Link>
              .
            </>
          )}
        </small>
      </div>
    )
  }
  return (
    <ul className="findings">
      {issues.map((issue, i) => {
        const target = issueTarget(issue, items)
        return (
          <li key={i} className={`finding ${issue.severity}`}>
            <p>{issue.message}</p>
            {target && target !== selected && <button onClick={() => onSelect(target)}>Show value</button>}
            {issue.details.document_id && <Link to={`/documents/${issue.details.document_id}`}>Open the other document</Link>}
            {issue.details.accepted_by && (
              <small>
                Accepted by {issue.details.accepted_by}: {issue.details.accepted_reason}
              </small>
            )}
            {issue.acceptable && <Accept key={doc.version} doc={doc} issue={issue} onSaved={onSaved} />}
          </li>
        )
      })}
    </ul>
  )
}

/** A value that can be selected, which traces it to the page and opens it for correction. */
function Value(props: {
  field: Field
  row: number | null
  currency: string | null
  flagged: Set<string>
  selected: string | null
  onSelect: (id: string) => void
  onKeyDown?: (event: KeyboardEvent) => void
}) {
  const { field, row, currency, flagged, selected, onSelect, onKeyDown } = props
  const id = slot(field, row)
  const missing = field.value === null
  return (
    <button
      id={`value-${id}`}
      className={`value ${field.status}${flagged.has(id) ? ' flagged' : ''}`}
      aria-pressed={selected === id}
      aria-label={`${field.label}${row === null ? '' : `, line ${row + 1}`}: ${missing ? 'not found' : display(field.kind, field.value, currency)}`}
      onClick={() => onSelect(id)}
      onKeyDown={onKeyDown}
    >
      {missing ? 'Not found' : display(field.kind, field.value, currency)}
    </button>
  )
}

function Values(props: {
  doc: Detail
  items: Item[]
  flagged: Set<string>
  selected: string | null
  currency: string | null
  onSelect: (id: string) => void
  onAdded: (doc: Detail) => void
}) {
  const { doc, items, flagged, selected, currency, onSelect, onAdded } = props

  const move = (event: KeyboardEvent, id: string, step: number) => {
    event.preventDefault()
    const next = items[items.findIndex((i) => i.id === id) + step]
    if (!next) return
    onSelect(next.id)
    document.getElementById(`value-${next.id}`)?.focus()
  }

  const cell = (field: Field, row: number | null) => (
    <Value
      field={field}
      row={row}
      currency={currency}
      flagged={flagged}
      selected={selected}
      onSelect={onSelect}
      onKeyDown={(e) => {
        const id = slot(field, row)
        if (e.key === 'ArrowDown') move(e, id, row === null ? 1 : doc.line_columns.length)
        if (e.key === 'ArrowUp') move(e, id, row === null ? -1 : -doc.line_columns.length)
        if (e.key === 'ArrowRight') move(e, id, 1)
        if (e.key === 'ArrowLeft') move(e, id, -1)
      }}
    />
  )

  // An optional field that is absent from the page is not worth a row, unless a check mentions it.
  const shown = doc.fields.filter((f) => f.value !== null || f.required || flagged.has(f.key))
  const absent = doc.fields.filter((f) => !shown.includes(f)).map((f) => f.label.toLowerCase().replace(/^po /, 'PO ').replace(/^(.)gst$/, (m) => m.toUpperCase()))

  const rows = (fields: Field[], className: string) => (
    <table className={className}>
      <tbody>
        {fields.map((field) => (
          <tr key={field.id} data-key={field.key}>
            <th scope="row">
              {field.label}
              {(field.status === 'corrected' || field.status === 'confirmed') && (
                <span className="tag">{field.status === 'corrected' ? 'Corrected' : 'Confirmed'}</span>
              )}
            </th>
            <td className={field.kind === 'money' ? 'number' : undefined}>{cell(field, null)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )

  return (
    <>
      {rows(shown.filter((f) => f.kind !== 'money'), 'fields')}
      {doc.shipment && doc.shipment.documents.length > 0 && (
        <table className="fields related">
          <tbody>
            {doc.shipment.documents.map((other) => (
              <tr key={other.id}>
                <th scope="row">{other.type === 'invoice' ? 'Billed in' : 'Proof of delivery'}</th>
                <td>
                  <Link to={`/documents/${other.id}`} className="text-link">
                    {other.filename}
                  </Link>
                </td>
                <td>
                  <Status state={other.state} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      {doc.lines.length > 0 && (
        <div className="table-wrap">
          <table className="lines">
            <caption>
              {doc.lines.length} line {doc.lines.length === 1 ? 'item' : 'items'}
            </caption>
            <thead>
              <tr>
                {doc.line_columns.map((c) => (
                  <th key={c.key} scope="col" className={isNumeric(c.kind) ? 'number' : undefined}>
                    {c.label}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {doc.lines.map((line) => (
                <tr key={line.row}>
                  {doc.line_columns.map((c) => {
                    const field = line.cells[c.key]
                    return (
                      <td key={c.key} className={isNumeric(c.kind) ? 'number' : undefined}>
                        {field && cell(field, line.row)}
                      </td>
                    )
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {doc.can_correct && <AddLine key={doc.version} doc={doc} onSaved={onAdded} />}
      {rows(shown.filter((f) => f.kind === 'money'), 'fields amounts')}

      <p className="provenance">
        {absent.length > 0 && <>Not on this document: {absent.join(', ')}. </>}
        {doc.run && (
          <>
            Read in {(doc.run.duration_ms / 1000).toFixed(1)} s
            {doc.run.engines.ocr ? ` with ${doc.run.engines.ocr}` : ' from the PDF text'}, using {typeLabel(doc.document_type).toLowerCase()} rules v{doc.run.schema_version}. No
            language model was used.
          </>
        )}
      </p>
    </>
  )
}

const HINT: Record<string, string> = {
  date: 'e.g. 12/12/2026',
  money: 'e.g. 1180.00',
  quantity: 'e.g. 10',
  currency: 'e.g. INR',
}

/** The exact piece of the page the value came from, cut out of the page picture. */
function Crop({ doc, field }: { doc: Detail; field: Field }) {
  const [ref, { width }] = useSize<HTMLDivElement>()
  const page = doc.pages[field.page!]!
  const [x0, y0, x1, y1] = field.box!
  const ratio = page.width / page.height
  const height = Math.min(20 / (y1 - y0), Math.max(width - 48, 1) / ((x1 - x0) * ratio))
  const wide = height * ratio
  const left = width / 2 - ((x0 + x1) / 2) * wide
  const top = 23 - ((y0 + y1) / 2) * height
  return (
    <div className="crop" ref={ref}>
      {width > 0 && (
        <>
          <img src={api.pageImage(doc.id, page.index)} alt={`Cut from page ${page.index + 1}: ${field.raw}`} style={{ left, top, width: wide, height }} />
          <span
            style={{ left: left + x0 * wide - 5, top: top + y0 * height - 4, width: (x1 - x0) * wide + 10, height: (y1 - y0) * height + 8 }}
          />
        </>
      )}
    </div>
  )
}

function Inspector(props: {
  doc: Detail
  item: Item
  currency: string | null
  onSaved: (doc: Detail) => void
  onReload: () => void
  onClose: () => void
}) {
  const { doc, item, currency, onSaved, onReload, onClose } = props
  const { field, row } = item
  const problems = doc.issues.filter((issue) => issue.severity === 'blocking' && issue.row === row && issue.field_keys.includes(field.key)).map((issue) => issue.message)
  const [value, setValue] = useState(field.value ?? '')
  const [reason, setReason] = useState('')
  const [problem, setProblem] = useState<Problem | null>(null)
  const [busy, setBusy] = useState(false)
  const [removing, setRemoving] = useState(false)
  const unchanged = value.trim() === (field.value ?? '')

  const remove = async () => {
    if (reason.trim().length < 3) {
      setProblem(new Problem(0, 'REASON', 'Say in "Reason" why this line does not belong here, then remove it.'))
      return
    }
    setRemoving(true)
    setProblem(null)
    try {
      onSaved(await api.removeLine(doc.id, row!, reason, doc.version))
    } catch (caught) {
      setProblem(caught as Problem)
      setRemoving(false)
    }
  }

  const save = async (event: FormEvent) => {
    event.preventDefault()
    setBusy(true)
    setProblem(null)
    try {
      onSaved(await api.correct(doc.id, field.id, value, reason, doc.version))
    } catch (caught) {
      setProblem(caught as Problem)
      setBusy(false)
    }
  }

  return (
    <aside className="inspector" aria-label="Selected value">
      <header>
        <h2>
          {field.label}
          {row !== null && <span>Line {row + 1}</span>}
        </h2>
        {field.box && field.page !== null && doc.pages.length > 0 && <Crop doc={doc} field={field} />}
        <button className="close" onClick={onClose} aria-label="Close">
          <svg viewBox="0 0 16 16" aria-hidden="true">
            <path d="m3.5 3.5 9 9M12.5 3.5l-9 9" />
          </svg>
        </button>
      </header>
      {problems.map((message) => (
        <p key={message} className="cause">
          {message}
        </p>
      ))}
      <p className="found">
        {field.raw === null ? (
          'Nothing was found on the page.'
        ) : (
          <>
            Page {(field.page ?? 0) + 1} says <b>{field.raw}</b>.{' '}
            {field.read_value === null ? (
              'PRISM could not understand it.'
            ) : (
              <>
                PRISM read <b>{display(field.kind, field.read_value, currency)}</b>
                {field.method && `: ${field.method}`}
                {field.engine_score !== null && `, OCR score ${field.engine_score.toFixed(2)}`}.
              </>
            )}
            {field.evidence === 'page' && ' The exact position is not known.'}
          </>
        )}
      </p>
      {doc.can_correct && (doc.state === 'awaiting_approval' || doc.state === 'approved') && (
        <p className="found">Saving a change here cancels the {doc.state === 'approved' ? 'approval' : 'submission'}.</p>
      )}
      {doc.can_correct ? (
        <form onSubmit={save}>
          <label>
            Correct value
            <input value={value} required maxLength={300} placeholder={HINT[field.kind]} onChange={(e) => setValue(e.target.value)} />
          </label>
          <label>
            Reason
            <input value={reason} required minLength={3} maxLength={500} list="reasons" placeholder="Why this is right" onChange={(e) => setReason(e.target.value)} />
          </label>
          <datalist id="reasons">
            <option value="Misread by PRISM, checked against the page" />
            <option value="Printed wrongly, supplier confirmed the right value" />
            <option value="Checked against the page" />
          </datalist>
          <button className="primary" disabled={busy || removing}>
            {busy ? 'Saving' : unchanged && field.value !== null ? 'Confirm value' : 'Save correction'}
          </button>
          {row !== null && (
            <p className="remove">
              <button type="button" disabled={busy || removing} onClick={remove}>
                Remove line {row + 1}
              </button>{' '}
              if it is not a real line. Give the reason above.
            </p>
          )}
          {problem && (
            <p className="error-text" role="alert">
              {problem.message}{' '}
              {problem.code === 'VERSION_CONFLICT' && (
                <button type="button" onClick={onReload}>
                  Reload document
                </button>
              )}
            </p>
          )}
        </form>
      ) : (
        <p className="note">{doc.state === 'exported' ? 'This invoice was exported, so it can no longer change.' : doc.state === 'rejected' ? 'Reopen the invoice to change it.' : 'Only a reviewer can change values.'}</p>
      )}
    </aside>
  )
}

function History({ id, version, items, currency }: { id: string; version: number; items: Item[]; currency: string | null }) {
  const [events, setEvents] = useState<HistoryEvent[] | null>(null)
  const [error, setError] = useState('')
  useEffect(() => {
    api.history(id).then((reply) => setEvents(reply.events), (problem: Problem) => setError(problem.message))
  }, [id, version])

  if (error) return <p className="error-text note">{error}</p>
  if (!events) return <p className="note">Loading history</p>

  const describe = (event: HistoryEvent) => {
    const d = event.details as Record<string, string | number | null>
    const found = items.find((i) => i.field.key === d.field)?.field
    const label = (found?.label ?? d.field) + (typeof d.row === 'number' ? `, line ${d.row + 1}` : '')
    const shown = (value: unknown) => (value == null ? 'empty' : found ? display(found.kind, String(value), currency) : String(value))
    switch (event.action) {
      case 'document.uploaded':
        return ['Uploaded', d.duplicate_of ? 'The same file was already in this workspace.' : '']
      case 'document.read':
        return ['Read by PRISM', `${((d.duration_ms as number) / 1000).toFixed(1)} s, ${typeLabel(d.document_type as string | null).toLowerCase()}`]
      case 'document.checked':
        return [d.because ? `Checked again because of ${d.because}` : 'Checks run', d.blocking ? `${d.blocking} to resolve` : 'All passed']
      case 'line.added':
        return [`Line ${Number(d.row) + 1} added`, String(d.reason)]
      case 'line.removed':
        return [`Line ${Number(d.row) + 1} removed`, `${d.reason}. It said: ${Object.values(d.values ?? {}).join(', ')}`]
      case 'type.chosen':
        return [`Type set to ${typeLabel(String(d.new)).toLowerCase()}`, `Was ${typeLabel(d.old as string | null).toLowerCase()}. PRISM read it again.`]
      case 'content.deleted':
        return ['File deleted', `Finished for more than ${d.after_days} days. Values and history were kept.`]
      case 'line.chosen':
        return [`Line ${Number(d.row) + 1} tied to ${d.item} on order ${d.order}`, String(d.reason)]
      case 'field.corrected':
        return [`${label} corrected`, `From ${shown(d.old)} to ${shown(d.new)}. ${d.reason}`]
      case 'field.confirmed':
        return [`${label} confirmed`, `${shown(d.new)}. ${d.reason}`]
      case 'processing.failed':
        return ['Reading failed', `${failureText(d.code as string)} ${d.will_retry ? 'PRISM will try again.' : ''}`]
      case 'processing.requested':
        return ['Reading requested again', '']
      case 'document.submitted':
        return ['Sent for approval', '']
      case 'document.approved':
        return ['Approved', '']
      case 'document.rejected':
        return ['Rejected', String(d.reason)]
      case 'document.reopened':
        return ['Opened again', String(d.reason)]
      case 'document.exported':
        return [`Exported in file ${d.export}`, '']
      case 'approval.cancelled':
        return ['Approval cancelled', `Because of ${d.because}`]
      case 'submission.cancelled':
        return ['No longer waiting for approval', `Because of ${d.because}`]
      case 'difference.accepted':
        return ['Difference accepted', `${d.problem} ${d.reason}`]
      case 'export.outdated':
        return ['Something changed after the export', `Because of ${d.because}`]
      default:
        return [event.action, '']
    }
  }
  return (
    <ol className="history">
      {events.map((event) => {
        const [title, text] = describe(event)
        return (
          <li key={event.id}>
            <time dateTime={event.at}>{moment(event.at)}</time>
            <div>
              <b>{title}</b>
              {text && <p>{text}</p>}
              <small>{event.actor ?? 'PRISM'}</small>
            </div>
          </li>
        )
      })}
    </ol>
  )
}
