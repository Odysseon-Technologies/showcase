import { useEffect, useState, type FormEvent, type ReactNode } from 'react'
import { api, type Compared, type Detail, type Field, type Issue, type Order, type Problem, type Tally } from './api'
import { Balance } from './Balance'
import { amount, display } from './format'
import { Source } from './Orders'
import { Link } from './ui'

/** Problems that are explained by the comparison. The others are about values on the page itself. */
export const ABOUT_ORDER = new Set([
  'NOT_ON_ORDER', 'SEVERAL_ORDER_LINES', 'UNIT_NOT_STATED', 'UNIT_DIFFERS', 'PRICE_HIGHER', 'PRICE_LOWER', 'NOT_RECEIVED',
  'MORE_THAN_RECEIVED', 'MORE_THAN_ORDERED', 'OTHER_INVOICES_WAITING', 'RECEIPT_LINE_NOT_COUNTED', 'RECEIPT_NOT_READY', 'BILLED_ITEM_MISSING',
])

/** The values that this view shows: quantity and price of every line that is tied to the order. */
export const isCompared = (doc: Detail, id: string) => {
  const [row, key] = id.split('.')
  return (key === 'quantity' || key === 'unit_price') && doc.match?.lines.some((l) => String(l.row) === row && l.order_line !== null) === true
}

type Props = {
  doc: Detail
  cell: (field: Field, row: number) => ReactNode
  findings: (issues: Issue[]) => ReactNode
  onSaved: (doc: Detail) => void
  onReload: () => void
}

const isTied = (line: Compared): line is Compared & Tally => line.order_line !== null

export function Compare({ doc, cell, findings, onSaved, onReload }: Props) {
  const { match } = doc
  if (!match) {
    return (
      <>
        {findings(doc.issues)}
        <p className="note">
          This invoice has not been compared yet. PRISM needs its order number, and that order must be in PRISM. Upload the order, or{' '}
          <Link to="/orders" className="text-link">
            import it from a list
          </Link>
          . The comparison then runs by itself.
        </p>
      </>
    )
  }

  const own = (line: Compared) => doc.issues.filter((i) => i.row === line.row)
  const detailed = match.lines.filter((l) => match.lines.length <= 3 || own(l).length > 0 || l.order_line === null)
  const rest = match.lines.filter((l) => !detailed.includes(l)).filter(isTied)
  const agree = rest.every((l) => l.quantity !== null && Number(l.quantity) <= Number(l.left))
  const rows = new Set(detailed.map((l) => l.row))
  const general = doc.issues.filter((i) => i.row === null || !rows.has(i.row))
  const cells = (row: number) => doc.lines.find((l) => l.row === row)?.cells ?? {}

  return (
    <>
      {(general.length > 0 || doc.issues.length === 0) && findings(general)}
      <table className="fields">
        <tbody>
          <tr>
            <th scope="row">Order</th>
            <td>
              <Link to={`/orders/${match.order.id}`} className="text-link">
                {match.order.reference}
              </Link>
            </td>
          </tr>
          <tr>
            <th scope="row">Deliveries</th>
            <td className="receipts">
              {match.receipts.length === 0 && <span className="blank">None recorded</span>}
              {match.receipts.map((r) => (
                <span key={`${r.reference}${r.source}`}>
                  <Source receipt={r} /> <small>{display('date', r.received_on)}</small>
                </span>
              ))}
            </td>
          </tr>
        </tbody>
      </table>

      {detailed.map((line) => {
        const { description, sku, quantity, unit_price: price } = cells(line.row)
        const issues = own(line)
        return (
          <article key={line.row} className="tally">
            <h2>
              {description?.value ?? `Line ${line.row + 1}`}
              <span>
                Line {line.row + 1}
                {sku?.value && `, ${sku.value}`}
                {line.how && `, ${line.how === 'chosen by a person' ? line.how : `matched by ${line.how}`}`}
              </span>
            </h2>
            {issues.length > 0 && findings(issues)}
            {isTied(line) && (
              <Balance
                tally={line}
                currency={match.order.currency}
                now={
                  line.quantity !== null && quantity
                    ? { quantity: line.quantity, cell: cell(quantity, line.row), tooMany: issues.find((i) => i.details.too_many)?.details.too_many }
                    : undefined
                }
                price={price && line.price !== null ? { cell: cell(price, line.row), ...priceNote(line, issues, match.order.currency) } : undefined}
              />
            )}
            {doc.can_correct && (line.order_line === null || line.how === 'chosen by a person') && (
              <Choose key={doc.version} doc={doc} line={line} orderId={match.order.id} onSaved={onSaved} onReload={onReload} />
            )}
          </article>
        )
      })}

      {rest.length > 0 && (
        <div className="table-wrap">
          <table className="lines matching">
            <caption>
              {rest.length} {detailed.length > 0 ? 'other ' : ''}
              {rest.length === 1 ? 'line' : 'lines'}
              {agree && ` ${rest.length === 1 ? 'agrees' : 'agree'} with the order`}
            </caption>
            <thead>
              <tr>
                <th scope="col">Item</th>
                <th scope="col" className="number">Ordered</th>
                <th scope="col" className="number">Accepted</th>
                <th scope="col" className="number">Can be billed</th>
                <th scope="col" className="number">This invoice</th>
                <th scope="col" className="number">Price</th>
              </tr>
            </thead>
            <tbody>
              {rest.map((line) => {
                const { quantity, unit_price: price } = cells(line.row)
                return (
                  <tr key={line.row}>
                    <td>{line.description}</td>
                    <td className="number">{line.ordered}</td>
                    <td className="number">{line.accepted}</td>
                    <td className="number">{line.left}</td>
                    <td className="number">{quantity && cell(quantity, line.row)}</td>
                    <td className="number">{price && cell(price, line.row)}</td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}
    </>
  )
}

function priceNote(line: Compared & Tally, issues: Issue[], currency: string) {
  const issue = issues.find((i) => i.code === 'PRICE_HIGHER' || i.code === 'PRICE_LOWER')
  const same = Number(line.price) === Number(line.order_price)
  if (issue) {
    const difference = issue.details.difference!
    return {
      same,
      wrong: issue.severity === 'blocking',
      note: `${amount(difference.replace('-', ''), currency)} ${issue.code === 'PRICE_HIGHER' ? 'more' : 'less'} than the order`,
    }
  }
  return { same, wrong: false, note: same ? `${line.unit ? `per ${line.unit}, ` : ''}same as the order` : 'Within the agreed limit' }
}

/** A person says which order line this is. PRISM never picks one because it looks similar. */
function Choose(props: { doc: Detail; line: Compared; orderId: string; onSaved: (doc: Detail) => void; onReload: () => void }) {
  const { doc, line, orderId, onSaved, onReload } = props
  const chosen = line.order_line !== null
  const [open, setOpen] = useState(!chosen)
  const [order, setOrder] = useState<Order | null>(null)
  const [target, setTarget] = useState(chosen ? String(line.order_line) : '')
  const [reason, setReason] = useState('')
  const [problem, setProblem] = useState<Problem | null>(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    if (open) api.order(orderId).then(setOrder, setProblem)
  }, [open, orderId])

  const save = async (event: FormEvent) => {
    event.preventDefault()
    setBusy(true)
    setProblem(null)
    try {
      onSaved(await api.chooseLine(doc.id, line.row, Number(target), reason, doc.version))
    } catch (caught) {
      setProblem(caught as Problem)
      setBusy(false)
    }
  }

  if (!open) {
    return (
      <button className="text-link" onClick={() => setOpen(true)}>
        Choose a different order line
      </button>
    )
  }
  return (
    <form className="choose" onSubmit={save}>
      <label>
        Which item on the order is this?
        <select value={target} required onChange={(e) => setTarget(e.target.value)}>
          <option value="" disabled>
            {order ? 'Choose an item' : 'Loading the order'}
          </option>
          {order?.lines.map((l) => (
            <option key={l.line} value={l.line}>
              {[l.description, l.sku, `${l.ordered}${l.unit ? ` ${l.unit}` : ''} at ${amount(l.order_price, order.currency)}`].filter(Boolean).join(', ')}
            </option>
          ))}
        </select>
      </label>
      <label>
        Reason
        <input value={reason} required minLength={3} maxLength={500} placeholder="How you know" onChange={(e) => setReason(e.target.value)} />
      </label>
      <button className="secondary" disabled={busy || !order}>
        {busy ? 'Saving' : 'Use this item'}
      </button>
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
  )
}
