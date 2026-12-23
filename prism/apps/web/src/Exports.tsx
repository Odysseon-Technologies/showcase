import { useCallback, useEffect, useRef, useState } from 'react'
import { api, type Exports as ExportsData, type Me, type Problem } from './api'
import { amount, moment } from './format'
import { Mast, plural } from './Orders'
import { Link } from './ui'

export function Exports({ me, onSignedOut }: { me: Me; onSignedOut: () => void }) {
  const [data, setData] = useState<ExportsData | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [made, setMade] = useState<number | null>(null)
  const requestKey = useRef(crypto.randomUUID()) // the same click sent twice makes one file

  const load = useCallback(
    () =>
      api.exports().then(setData, (problem: Problem) => (problem.status === 401 ? onSignedOut() : setError(problem.message))),
    [onSignedOut],
  )
  useEffect(() => {
    load()
  }, [load])

  const send = async () => {
    setBusy(true)
    setError('')
    try {
      const batch = await api.createExport(requestKey.current, data!.ready.map(({ id, version }) => ({ id, version })))
      requestKey.current = crypto.randomUUID()
      setMade(batch.number)
    } catch (problem) {
      setError((problem as Problem).message)
    }
    await load()
    setBusy(false)
  }

  const count = data?.ready.length ?? 0
  return (
    <main className="queue">
      <Mast>
        {!data ? 'Export' : count > 0 ? `${plural(count, 'invoice')} ready to export.` : 'Nothing to export.'}{' '}
        {data && <em>{data.exports.length > 0 ? `${plural(data.exports.length, 'file')} made so far.` : count > 0 ? 'No file made so far.' : 'Approved invoices appear here.'}</em>}
      </Mast>
      <div className="queue-tools">
        <p className="quiet">Each invoice can be exported once. PRISM makes a file and never pays anything.</p>
        {me.can_export && count > 0 && (
          <button className="primary" disabled={busy} onClick={send}>
            {busy ? 'Exporting' : `Export ${plural(count, 'invoice')}`}
          </button>
        )}
      </div>
      {error && (
        <p className="error-text note" role="alert">
          {error}
        </p>
      )}
      {made !== null && (
        <section className="uploads" aria-live="polite">
          <p>
            <b>File {made} is ready.</b> Download it below.
          </p>
        </section>
      )}
      {count > 0 && (
        <table className="documents exports">
          <thead>
            <tr>
              <th scope="col">Invoice</th>
              <th scope="col" className="number">
                Total
              </th>
              <th scope="col">Approved</th>
            </tr>
          </thead>
          <tbody>
            {data!.ready.map((d) => (
              <tr key={d.id}>
                <td>
                  <Link to={`/documents/${d.id}`}>{d.vendor}</Link>
                  <small>{d.number}</small>
                </td>
                <td className="number">
                  <span className="currency">{d.currency}</span> {amount(d.total, d.currency)}
                </td>
                <td>
                  {moment(d.approved_at)}
                  <small>{d.approved_by}</small>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {data && data.exports.length > 0 && (
        <table className="documents exports files">
          <thead>
            <tr>
              <th scope="col">File</th>
              <th scope="col">Download</th>
              <th scope="col">Made</th>
            </tr>
          </thead>
          <tbody>
            {data.exports.map((e) => (
              <tr key={e.id}>
                <td>
                  <b>File {e.number}</b>
                  <small>{plural(e.invoices, 'invoice')}</small>
                </td>
                <td>
                  {me.can_download ? (
                    <>
                      <a href={api.exportFile(e.id, 'csv')} download aria-label={`File ${e.number} as CSV`}>
                        CSV
                      </a>
                      <a href={api.exportFile(e.id, 'json')} download aria-label={`File ${e.number} as JSON`}>
                        JSON
                      </a>
                    </>
                  ) : (
                    <span className="blank">Approvers and auditors only</span>
                  )}
                </td>
                <td>
                  {moment(e.created_at)}
                  <small>{e.created_by}</small>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </main>
  )
}
