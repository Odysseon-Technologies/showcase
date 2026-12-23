import { useCallback, useEffect, useRef, useState, type DragEvent } from 'react'
import { api, type Me, type Problem, type Queue as QueueData, type QueueRow, type State } from './api'
import { Flow } from './Flow'
import { amount, failureText, moment, STATE_LABEL, typeLabel } from './format'
import { Link, Status } from './ui'

const STATES: State[] = ['needs_review', 'ready_for_review', 'awaiting_approval', 'approved', 'rejected', 'exported', 'processing', 'queued', 'failed']
type Upload = { name: string; state: 'sending' | 'accepted' | 'refused'; message?: string }

export function Queue({ me, onSignedOut }: { me: Me; onSignedOut: () => void }) {
  const [filter, setFilter] = useState<State | null>(null)
  const [data, setData] = useState<QueueData | null>(null)
  const [error, setError] = useState('')
  const [uploads, setUploads] = useState<Upload[]>([])
  const [dragging, setDragging] = useState(false)
  const picker = useRef<HTMLInputElement>(null)
  const latest = useRef(0)
  const [tabs, setTabs] = useState<HTMLElement | null>(null)

  const load = useCallback(async () => {
    const ticket = ++latest.current
    try {
      const reply = await api.queue(filter)
      if (ticket === latest.current) {
        setData(reply)
        setError('')
      }
    } catch (problem) {
      if ((problem as Problem).status === 401) onSignedOut()
      else if (ticket === latest.current) setError((problem as Problem).message)
    }
  }, [filter, onSignedOut])

  useEffect(() => {
    load()
  }, [load])

  const active = data ? data.counts.queued + data.counts.processing > 0 : false
  useEffect(() => {
    if (!active) return
    const timer = setInterval(load, 1500)
    return () => clearInterval(timer)
  }, [active, load])

  const send = async (files: Iterable<File>) => {
    for (const file of files) {
      setUploads((all) => [{ name: file.name, state: 'sending' }, ...all])
      let outcome: Upload
      try {
        await api.upload(file)
        outcome = { name: file.name, state: 'accepted', message: 'Accepted and added to the queue.' }
      } catch (problem) {
        outcome = { name: file.name, state: 'refused', message: (problem as Problem).message }
      }
      setUploads((all) => all.map((u) => (u.name === file.name && u.state === 'sending' ? outcome : u)))
      load()
    }
  }

  const drop = (event: DragEvent) => {
    event.preventDefault()
    setDragging(false)
    if (me.can_upload) send(event.dataTransfer.files)
  }

  const more = async () => {
    if (!data?.next_cursor) return
    latest.current++
    const next = await api.queue(filter, data.next_cursor)
    setData({ ...next, documents: [...data.documents, ...next.documents] })
  }

  const counts = data?.counts
  const total = counts ? Object.values(counts).reduce((a, b) => a + b, 0) : 0
  const shown = counts ? STATES.filter((s) => counts[s] > 0 || s === filter) : []
  const [first, second] = summary(counts, total, me)
  return (
    <main
      className="queue"
      onDragOver={(e) => (e.preventDefault(), me.can_upload && setDragging(true))}
      onDragLeave={(e) => !e.currentTarget.contains(e.relatedTarget as Node | null) && setDragging(false)}
      onDrop={drop}
    >
      <section className="mast">
        {counts && <Flow states={shown.filter((s) => counts[s] > 0)} counts={counts} selected={filter} tabs={tabs} />}
        <h1>
          {first} {second && <em>{second}</em>}
        </h1>
      </section>

      <div className="queue-tools">
        <div className="filters" role="group" aria-label="Filter by status" ref={setTabs}>
          {total > 0 && (
            <button aria-pressed={filter === null} onClick={() => setFilter(null)}>
              All <span>{total}</span>
            </button>
          )}
          {shown.map((state) => (
            <button key={state} data-state={state} aria-pressed={filter === state} onClick={() => setFilter(state)}>
              {STATE_LABEL[state]} <span>{counts![state]}</span>
            </button>
          ))}
        </div>
        {me.can_upload && (
          <>
            <button className="primary" onClick={() => picker.current?.click()}>
              Upload documents
            </button>
            <input
              ref={picker}
              type="file"
              multiple
              hidden
              accept=".pdf,.png,.jpg,.jpeg"
              onChange={(e) => {
                send([...(e.target.files ?? [])])
                e.target.value = ''
              }}
            />
          </>
        )}
      </div>

      {uploads.length > 0 && (
        <section className="uploads" aria-label="Uploads" aria-live="polite">
          <ul>
            {uploads.map((u, i) => (
              <li key={i} className={u.state}>
                <b>{u.name}</b> {u.state === 'sending' ? 'Checking the file' : u.message}
              </li>
            ))}
          </ul>
          <button className="quiet" onClick={() => setUploads([])}>
            Clear
          </button>
        </section>
      )}

      {error && (
        <p className="error-text note" role="alert">
          {error} <button onClick={load}>Try again</button>
        </p>
      )}
      {data && data.documents.length === 0 && total > 0 && <p className="note">No documents have this status now.</p>}
      {data && data.documents.length > 0 && (
        <table className="documents">
          <thead>
            <tr>
              <th scope="col">Document</th>
              <th scope="col">Number</th>
              <th scope="col" className="number">
                Total
              </th>
              <th scope="col">Status</th>
              <th scope="col">Uploaded</th>
            </tr>
          </thead>
          <tbody>
            {data.documents.map((d) => (
              <Row key={d.id} d={d} />
            ))}
          </tbody>
        </table>
      )}
      {data?.next_cursor && !active && (
        <button className="secondary" onClick={more}>
          Show more
        </button>
      )}
      {me.can_upload && <p className="hint">You can also drop PDF, PNG or JPEG files anywhere on this page.</p>}
      {dragging && (
        <div className="drop" aria-hidden="true">
          <p>Drop to upload</p>
        </div>
      )}
    </main>
  )
}

function Row({ d }: { d: QueueRow }) {
  const waiting = d.state === 'queued' || d.state === 'processing'
  const title = d.vendor_name ?? (waiting ? 'Not read yet' : 'Supplier not found')
  return (
    <tr>
      <td>
        <Link to={`/documents/${d.id}`} className={d.vendor_name ? undefined : 'unnamed'} label={`${title}, ${d.filename}`}>
          {title}
        </Link>
        <small>
          {d.document_type && d.document_type !== 'invoice' && `${typeLabel(d.document_type)}, `}
          {d.filename}
          {d.page_count > 1 && `, ${d.page_count} pages`}
        </small>
      </td>
      <td>{d.number ?? <Blank />}</td>
      <td className="number">
        {d.total ? (
          <>
            <span className="currency">{d.currency}</span> {amount(d.total, d.currency)}
          </>
        ) : (
          <Blank />
        )}
      </td>
      <td>
        <Status state={d.state} />
        {d.state === 'needs_review' && (
          <small>
            {d.blocking_issues} {d.blocking_issues === 1 ? 'issue' : 'issues'} to resolve
          </small>
        )}
        {d.state === 'ready_for_review' && d.warnings > 0 && (
          <small>
            {d.warnings} {d.warnings === 1 ? 'warning' : 'warnings'}
          </small>
        )}
        {d.state === 'failed' && <small>{failureText(d.failure_code)}</small>}
      </td>
      <td>
        {moment(d.created_at)}
        <small>{d.uploaded_by}</small>
      </td>
    </tr>
  )
}

/** The headline says what needs doing, straight from the counts. */
function summary(counts: Record<State, number> | undefined, total: number, me: Me): [string, string] {
  if (!counts) return ['Work queue', '']
  if (total === 0) return ['No documents yet.', me.can_upload ? 'Upload an invoice to begin.' : '']
  if (me.role === 'approver') {
    const n = counts.awaiting_approval
    return [
      n === 0 ? 'Nothing waits for you.' : n === 1 ? '1 invoice waits for approval.' : `${n} invoices wait for approval.`,
      counts.approved > 0 ? `${counts.approved} ready to export.` : counts.needs_review > 0 ? `${counts.needs_review} still need review.` : '',
    ]
  }
  const reading = counts.processing + counts.queued
  const first =
    counts.needs_review === 0
      ? 'Nothing to review.'
      : counts.needs_review === 1
        ? '1 document needs review.'
        : `${counts.needs_review} documents need review.`
  const second =
    reading > 0
      ? `${reading} still being read.`
      : counts.awaiting_approval > 0
        ? `${counts.awaiting_approval} waiting for approval.`
      : counts.ready_for_review > 0
        ? `${counts.ready_for_review} passed every check.`
        : ''
  return [first, second]
}

function Blank() {
  return (
    <span className="blank" aria-label="Not available">
      –
    </span>
  )
}
