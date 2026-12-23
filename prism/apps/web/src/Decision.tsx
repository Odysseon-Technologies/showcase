import { useState, type FormEvent } from 'react'
import { api, type Action, type Detail, type Issue, type Problem } from './api'
import { moment } from './format'
import { Link } from './ui'

function useAction(doc: Detail, onSaved: (doc: Detail) => void) {
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<Problem | null>(null)
  const run = async (action: Action, more: { reason?: string; code?: string; row?: number | null } = {}) => {
    setBusy(true)
    setProblem(null)
    try {
      onSaved(await api.act(doc.id, action, { expected_version: doc.version, ...more }))
    } catch (caught) {
      setProblem(caught as Problem)
      setBusy(false)
    }
  }
  return { busy, problem, run }
}

/** What was decided, or why a decision no longer stands. */
export function DecisionNote({ doc: { decision, state, shipment } }: { doc: Detail }) {
  if (!decision) return null
  if (decision.status === 'cancelled') {
    return (
      <div className="finding warning decided">
        <p>
          {decision.decided_by ? `The approval by ${decision.decided_by} was cancelled` : 'This invoice is no longer waiting for approval'}, because of{' '}
          {decision.cancelled_because}. It needs to be sent for approval again.
        </p>
      </div>
    )
  }
  if (decision.status === 'rejected') {
    if (state !== 'rejected') return null // it was opened again
    return (
      <div className="finding decided">
        <p>Rejected: {decision.reason}</p>
        <small>
          {decision.decided_by}, {moment(decision.decided_at!)}
        </small>
      </div>
    )
  }
  if (decision.status === 'submitted') return null
  return (
    <>
      {decision.outdated_because && (
        <div className="finding decided">
          <p>Something changed after this invoice was exported: {decision.outdated_because}. Check whether your accounting needs a correction.</p>
        </div>
      )}
      <div className="finding passed decided">
        <p>Approved by {decision.decided_by}.</p>
        <small>
          {moment(decision.decided_at!)}, sent by {decision.submitted_by}. {shipment ? 'Its shipment now counts' : 'The goods on this invoice now count'} as billed.
        </small>
      </div>
    </>
  )
}

/** The one place where an invoice moves on. */
export function DecisionBar({ doc, onSaved, onReload }: { doc: Detail; onSaved: (doc: Detail) => void; onReload: () => void }) {
  const { busy, problem, run } = useAction(doc, onSaved)
  const [asking, setAsking] = useState<'reject' | 'reopen' | null>(null)
  const [reason, setReason] = useState('')
  const can = (action: Action) => doc.actions.includes(action)
  if (!doc.not_yours && !['submit', 'approve', 'reject', 'reopen'].some((a) => can(a as Action)) && !['awaiting_approval', 'approved'].includes(doc.state)) return null

  const text = doc.not_yours
    ? doc.not_yours
    : doc.state === 'awaiting_approval'
      ? `Sent by ${doc.decision?.submitted_by}, ${moment(doc.decision!.submitted_at)}.${can('approve') ? '' : ' An approver decides next.'}`
      : doc.state === 'approved'
        ? 'Ready to export.'
        : can('submit')
          ? 'An approver has the last word.'
          : doc.state === 'ready_for_review'
            ? 'A reviewer has not sent this for approval yet.'
            : ''
  const send = (event: FormEvent) => {
    event.preventDefault()
    if (asking) run(asking, { reason })
  }

  return (
    <aside className="decision" aria-label="Decision">
      {asking ? (
        <form onSubmit={send}>
          <label>
            {asking === 'reject' ? 'Why is it rejected?' : 'Why is it opened again?'}
            <input autoFocus value={reason} required minLength={3} maxLength={500} onChange={(e) => setReason(e.target.value)} />
          </label>
          <button type="button" className="quiet" onClick={() => setAsking(null)}>
            Cancel
          </button>
          <button className="primary" disabled={busy}>
            {asking === 'reject' ? 'Reject invoice' : 'Open again'}
          </button>
        </form>
      ) : (
        <div>
          <p>
            {text}{' '}
            {doc.state === 'approved' && (
              <Link to="/export" className="text-link">
                Go to export
              </Link>
            )}
          </p>
          {can('reject') && (
            <button className="secondary" disabled={busy} onClick={() => setAsking('reject')}>
              Reject
            </button>
          )}
          {can('reopen') && (
            <button className="secondary" onClick={() => setAsking('reopen')}>
              Open again
            </button>
          )}
          {can('submit') && (
            <button className="primary" disabled={busy} onClick={() => run('submit')}>
              Send for approval
            </button>
          )}
          {can('approve') && (
            <button className="primary" disabled={busy} onClick={() => run('approve')}>
              Approve
            </button>
          )}
        </div>
      )}
      {problem && (
        <p className="error-text" role="alert">
          {problem.message}{' '}
          {problem.status === 409 && (
            <button type="button" onClick={onReload}>
              Reload document
            </button>
          )}
        </p>
      )}
    </aside>
  )
}

/** Allows a known difference, such as an agreed price rise. It covers these exact numbers only. */
export function Accept({ doc, issue, onSaved }: { doc: Detail; issue: Issue; onSaved: (doc: Detail) => void }) {
  const { busy, problem, run } = useAction(doc, onSaved)
  const [open, setOpen] = useState(false)
  const [reason, setReason] = useState('')
  if (!open) return <button onClick={() => setOpen(true)}>Accept this difference</button>
  return (
    <form
      className="accept"
      onSubmit={(event) => {
        event.preventDefault()
        run('accept', { code: issue.code, row: issue.row, reason })
      }}
    >
      <label>
        Why is this all right?
        <input autoFocus value={reason} required minLength={3} maxLength={500} placeholder="e.g. New price agreed on 1 December" onChange={(e) => setReason(e.target.value)} />
      </label>
      <button className="secondary" disabled={busy}>
        Accept
      </button>
      {problem && (
        <p className="error-text" role="alert">
          {problem.message}
        </p>
      )}
    </form>
  )
}
