import { useState, type FormEvent } from 'react'
import { api, type Detail, type Problem } from './api'
import { typeLabel } from './format'

/** A person says what the document is, and PRISM reads it again with those rules. */
export function ChooseType({ doc, onSaved }: { doc: Detail; onSaved: (doc: Detail) => void }) {
  const unknown = doc.document_type === null
  const [open, setOpen] = useState(unknown)
  const [type, setType] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const send = async (event: FormEvent) => {
    event.preventDefault()
    setBusy(true)
    try {
      onSaved(await api.chooseType(doc.id, type, doc.version))
    } catch (caught) {
      setError((caught as Problem).message)
      setBusy(false)
    }
  }
  if (!open) {
    return (
      <div className="change">
        <button onClick={() => setOpen(true)}>Not a {typeLabel(doc.document_type).toLowerCase()}?</button>
      </div>
    )
  }
  return (
    <div className="change">
      <form onSubmit={send}>
        <label>
          What is this document?
          <select required value={type} onChange={(e) => setType(e.target.value)}>
            <option value="" disabled>
              Choose a type
            </option>
            {doc.types
              .filter((t) => t.key !== doc.document_type)
              .map((t) => (
                <option key={t.key} value={t.key}>
                  {t.label}
                </option>
              ))}
          </select>
        </label>
        <button className="secondary" disabled={busy || !type}>
          Read it again
        </button>
        {!unknown && (
          <button type="button" className="quiet" onClick={() => setOpen(false)}>
            Cancel
          </button>
        )}
        {error && (
          <p className="error-text" role="alert">
            {error}
          </p>
        )}
      </form>
    </div>
  )
}

/** An empty line for something PRISM missed. Its values are then filled in like any other. */
export function AddLine({ doc, onSaved }: { doc: Detail; onSaved: (doc: Detail) => void }) {
  const [open, setOpen] = useState(false)
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const send = async (event: FormEvent) => {
    event.preventDefault()
    setBusy(true)
    try {
      onSaved(await api.addLine(doc.id, reason, doc.version))
    } catch (caught) {
      setError((caught as Problem).message)
      setBusy(false)
    }
  }
  return (
    <div className="change">
      {!open ? (
        <button onClick={() => setOpen(true)}>Add a line</button>
      ) : (
        <form onSubmit={send}>
          <label>
            Why is a line missing?
            <input autoFocus value={reason} required minLength={3} maxLength={500} placeholder="e.g. PRISM missed the last line" onChange={(e) => setReason(e.target.value)} />
          </label>
          <button className="secondary" disabled={busy}>
            Add line
          </button>
          <button type="button" className="quiet" onClick={() => setOpen(false)}>
            Cancel
          </button>
          {error && (
            <p className="error-text" role="alert">
              {error}
            </p>
          )}
        </form>
      )}
    </div>
  )
}
