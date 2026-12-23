import type { ReactNode } from 'react'
import type { Tally } from './api'
import { amount } from './format'

type Props = {
  tally: Tally
  currency: string
  /** What the invoice on screen bills, in the order's unit. `cell` is the control that shows it. */
  now?: { quantity: string; cell: ReactNode; tooMany?: string }
  price?: { cell: ReactNode; note: string; wrong: boolean; same: boolean }
}

/**
 * One order line as a table in which every number is also a length on one shared scale.
 * The upright rule marks the most that can be billed: the smaller of ordered and accepted.
 */
export function Balance({ tally, currency, now, price }: Props) {
  const [ordered, accepted, before, waiting] = [tally.ordered, tally.accepted, tally.billed_before, tally.waiting].map(Number) as [number, number, number, number]
  const billing = now ? Number(now.quantity) : 0
  const limit = Math.min(ordered, accepted)
  const scale = Math.max(ordered, accepted, before + billing + waiting) || 1
  const unit = tally.unit ? ` ${tally.unit}` : ''

  const track = (from: number, to: number, className: string) => {
    const at = (value: number) => `${(value / scale) * 100}%`
    const over = Math.max(to - Math.max(limit, from), 0)
    const split = className === 'ordered' || className === 'accepted' ? 0 : over
    return (
      <td aria-hidden="true">
        <div className="track">
          <i className="limit" style={{ left: at(limit) }} />
          {to - split > from && <i className={className} style={{ left: at(from), width: at(to - split - from) }} />}
          {split > 0 && <i className="excess" style={{ left: at(to - split), width: at(split) }} />}
        </div>
      </td>
    )
  }

  return (
    <table className="balance">
      <tbody>
        <tr>
          <th scope="row">Ordered</th>
          <td className="number">
            {tally.ordered}
            {unit}
          </td>
          {track(0, ordered, 'ordered')}
        </tr>
        <tr>
          <th scope="row">
            Accepted
            {tally.rejected !== '0' && <small>{tally.rejected} rejected</small>}
          </th>
          <td className="number">{tally.accepted}</td>
          {track(0, accepted, 'accepted')}
        </tr>
        {tally.billed_before !== '0' && (
          <tr>
            <th scope="row">Already billed</th>
            <td className="number">{tally.billed_before}</td>
            {track(0, before, 'billed')}
          </tr>
        )}
        {now && (
          <tr className="now">
            <th scope="row">
              This invoice
              {now.tooMany && <small className="error-text">{now.tooMany} too many</small>}
            </th>
            <td className="number">{now.cell}</td>
            {track(before, before + billing, 'this')}
          </tr>
        )}
        {waiting > 0 && (
          <tr>
            <th scope="row">{now ? 'Other invoices' : 'Invoices waiting'}</th>
            <td className="number">{tally.waiting}</td>
            {track(before + billing, before + billing + waiting, 'waiting')}
          </tr>
        )}
        <tr className="left">
          <th scope="row">{now ? 'Can be billed' : 'Left to bill'}</th>
          <td className="number">{tally.left}</td>
          {track(before, Math.max(before, limit), 'free')}
        </tr>
        {!price?.same && (
          <tr className="price">
            <th scope="row">{price ? 'Price on the order' : 'Price'}</th>
            <td className="number">{amount(tally.order_price, currency)}</td>
            <td>{tally.unit && <small>per {tally.unit}</small>}</td>
          </tr>
        )}
        {price && (
          <tr className="price">
            <th scope="row">{price.same ? 'Price' : 'Price on the invoice'}</th>
            <td className="number">{price.cell}</td>
            <td>
              <small className={price.wrong ? 'error-text' : undefined}>{price.note}</small>
            </td>
          </tr>
        )}
      </tbody>
    </table>
  )
}
