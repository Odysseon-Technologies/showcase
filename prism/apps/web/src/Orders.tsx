import { useCallback, useEffect, useRef, useState, type DragEvent, type ReactNode } from 'react'
import { api, type Imported, type Me, type Order as OrderData, type OrderRow, type Problem, type Receipt } from './api'
import { Balance } from './Balance'
import { display, moment } from './format'
import { Link, ribbon, Status, useSize, type Point } from './ui'

export const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`

/** Quiet lines behind the headline, in the shape used on the sign-in page. */
export function Mast({ children }: { children: ReactNode }) {
  const [ref, { width: w, height: h }] = useSize<SVGSVGElement>()
  const at = (points: Point[]): Point[] => points.map(([x, y]) => [x * w, y * h])
  const lines = ribbon(
    at([[1.02, 0.32], [0.9, 0.34], [0.84, 0.8], [0.72, 0.74], [0.6, 0.68], [0.56, 0.98], [0.44, 1.02]]),
    at([[1.02, 0.95], [0.92, 0.98], [0.82, 0.56], [0.72, 0.72], [0.64, 0.86], [0.62, 1], [0.6, 1.02]]),
    22,
  )
  return (
    <section className="mast short">
      <svg ref={ref} className="flow" aria-hidden="true">
        {w > 0 && lines.map((d, i) => <path key={i} d={d} pathLength={1} />)}
      </svg>
      <h1>{children}</h1>
    </section>
  )
}

type Sent = { name: string; reply?: Imported; error?: string }

export function Orders({ me, onSignedOut }: { me: Me; onSignedOut: () => void }) {
  const [data, setData] = useState<{ total: number; orders: OrderRow[] } | null>(null)
  const [search, setSearch] = useState('')
  const [error, setError] = useState('')
  const [sent, setSent] = useState<Sent[]>([])
  const [busy, setBusy] = useState(false)
  const picker = useRef<HTMLInputElement>(null)
  const latest = useRef(0)

  const load = useCallback(async () => {
    const ticket = ++latest.current
    try {
      const reply = await api.orders(search)
      if (ticket === latest.current) {
        setData(reply)
        setError('')
      }
    } catch (problem) {
      if ((problem as Problem).status === 401) onSignedOut()
      else if (ticket === latest.current) setError((problem as Problem).message)
    }
  }, [search, onSignedOut])
  useEffect(() => {
    load()
  }, [load])

  const send = async (files: File[]) => {
    setBusy(true)
    for (const file of files) {
      let result: Sent
      try {
        result = { name: file.name, reply: await api.importList(file) }
      } catch (problem) {
        result = { name: file.name, error: (problem as Problem).message }
      }
      setSent((all) => [result, ...all])
    }
    setBusy(false)
    load()
  }

  const drop = (event: DragEvent) => {
    event.preventDefault()
    if (me.can_import && !busy) send([...event.dataTransfer.files])
  }

  const open = data?.orders.filter((o) => o.complete_items < o.items).length ?? 0
  return (
    <main className="queue" onDragOver={(e) => e.preventDefault()} onDrop={drop}>
      <Mast>
        {!data ? (
          'Orders'
        ) : data.total === 0 && !search ? (
          <>
            No orders yet. {me.can_import && <em>Import a list to begin.</em>}
          </>
        ) : (
          <>
            {plural(data.total, 'order')}. {data.total <= data.orders.length && <em>{open === 0 ? 'Everything has arrived.' : `${open} still waiting for goods.`}</em>}
          </>
        )}
      </Mast>

      <div className="queue-tools">
        <label className="search">
          <span>Find an order</span>
          <input type="search" value={search} maxLength={100} placeholder="Order number or supplier" onChange={(e) => setSearch(e.target.value)} />
        </label>
        {me.can_import && (
          <>
            <button className="primary" disabled={busy} onClick={() => picker.current?.click()}>
              {busy ? 'Importing' : 'Import a list'}
            </button>
            <input
              ref={picker}
              type="file"
              multiple
              hidden
              accept=".csv,text/csv"
              onChange={(e) => {
                send([...(e.target.files ?? [])])
                e.target.value = ''
              }}
            />
          </>
        )}
      </div>

      {sent.length > 0 && (
        <section className="uploads" aria-label="Imported lists" aria-live="polite">
          <ul>
            {sent.map((s, i) => (
              <Result key={i} sent={s} />
            ))}
          </ul>
          <button className="quiet" onClick={() => setSent([])}>
            Clear
          </button>
        </section>
      )}

      {error && (
        <p className="error-text note" role="alert">
          {error} <button onClick={load}>Try again</button>
        </p>
      )}
      {data && data.orders.length === 0 && search && <p className="note">No order matches “{search}”.</p>}
      {data && data.orders.length > 0 && (
        <table className="documents orders">
          <thead>
            <tr>
              <th scope="col">Order</th>
              <th scope="col">Goods</th>
              <th scope="col">Invoices waiting</th>
              <th scope="col">Added from</th>
            </tr>
          </thead>
          <tbody>
            {data.orders.map((o) => (
              <tr key={o.id}>
                <td>
                  <Link to={`/orders/${o.id}`}>{o.reference}</Link>
                  <small>{o.vendor}</small>
                </td>
                <td>
                  <Arrived order={o} />
                </td>
                <td>{o.waiting_invoices || <span className="blank">None</span>}</td>
                <td>
                  {o.source}
                  <small>{moment(o.created_at)}</small>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {data && data.total > data.orders.length && <p className="hint">Showing the newest {data.orders.length}. Search to find the others.</p>}
      {me.can_import && (
        <details className="hint">
          <summary>What a list must contain</summary>
          <p>
            A CSV file, one row per item. PRISM tells orders and deliveries apart by the column names. Sending a list again updates what changed.
          </p>
          <dl>
            <dt>Orders</dt>
            <dd>supplier, order_number, currency, item_code, description, quantity, unit, unit_price, already_billed</dd>
            <dd>already_billed counts only what was billed outside PRISM. Invoices approved here are added by themselves.</dd>
            <dt>Deliveries</dt>
            <dd>supplier, order_number, receipt_number, received_date, item_code, description, accepted, rejected, unit</dd>
          </dl>
        </details>
      )}
    </main>
  )
}

function Result({ sent: { name, reply, error } }: { sent: Sent }) {
  if (!reply) {
    return (
      <li className="refused">
        <b>{name}</b> {error}
      </li>
    )
  }
  const thing = reply.kind === 'orders' ? 'order' : 'delivery'
  const things = reply.kind === 'orders' ? 'orders' : 'deliveries'
  const parts = [
    reply.added.length > 0 && `${plural(reply.added.length, thing, things)} added`,
    reply.updated.length > 0 && `${plural(reply.updated.length, thing, things)} updated`,
    reply.unchanged > 0 && `${plural(reply.unchanged, thing, things)} already up to date`,
    reply.refused.length > 0 && `${reply.refused.length} refused`,
  ].filter(Boolean)
  return (
    <>
      <li>
        <b>{name}</b> {parts.length > 0 ? `${parts.join(', ')}.` : 'The list is empty.'}
      </li>
      {reply.refused.map((r, i) => (
        <li key={i} className="refused">
          {!r.reason.includes(r.reference) && `${r.reference}: `}
          {r.reason}
        </li>
      ))}
    </>
  )
}

function Arrived({ order: { items, complete_items: complete, started_items: started } }: { order: OrderRow }) {
  const state = complete === items ? 'ready_for_review' : started > 0 ? 'partly' : 'queued'
  return (
    <>
      <span className={`status ${state}`}>
        <svg viewBox="0 0 14 14" aria-hidden="true">
          <circle className="ring" cx="7" cy="7" r="5.75" />
          {state === 'partly' && <path className="half" d="M7 3.5a3.5 3.5 0 0 0 0 7z" />}
          {state === 'ready_for_review' && <path d="M4.4 7.2 6.3 9 9.7 5.2" />}
        </svg>
        {complete === items ? 'All arrived' : started > 0 ? 'Partly arrived' : 'Nothing yet'}
      </span>
      <small>
        {complete} of {plural(items, 'item')} complete
      </small>
    </>
  )
}

export function Source({ receipt }: { receipt: Receipt }) {
  return receipt.document_id ? <Link to={`/documents/${receipt.document_id}`}>{receipt.reference}</Link> : <span>{receipt.reference}</span>
}

export function Order({ id, onSignedOut }: { id: string; onSignedOut: () => void }) {
  const [order, setOrder] = useState<OrderData | null>(null)
  const [problem, setProblem] = useState<Problem | null>(null)
  useEffect(() => {
    api.order(id).then(setOrder, (caught: Problem) => (caught.status === 401 ? onSignedOut() : setProblem(caught)))
  }, [id, onSignedOut])

  if (problem) {
    return (
      <main className="queue">
        <Mast>{problem.status === 404 ? 'Order not found.' : 'This order could not be loaded.'}</Mast>
        <p className="note">
          {problem.status === 404 ? 'It does not exist, it no longer counts, or it belongs to another workspace.' : problem.message}{' '}
          <Link to="/orders" className="text-link">
            Back to orders
          </Link>
        </p>
      </main>
    )
  }
  if (!order) return <main className="queue" aria-busy="true"><Mast>Order</Mast></main>

  return (
    <main className="queue">
      <Mast>
        {order.reference} <em>{order.vendor}</em>
      </Mast>
      <div className="order">
        <section aria-label="Items">
          {order.problems.map((text) => (
            <div key={text} className="finding">
              <p>{text}</p>
            </div>
          ))}
          {order.not_counted.map((text) => (
            <div key={text} className="finding warning">
              <p>{text} could not be tied to a line of this order, so it was not counted.</p>
            </div>
          ))}
          {order.lines.map((line) => (
            <article key={line.line} className="tally">
              <h2>
                {line.description} {line.sku && <span>{line.sku}</span>}
              </h2>
              <Balance tally={line} currency={order.currency} />
            </article>
          ))}
        </section>
        <aside>
          <h2>Deliveries</h2>
          {order.receipts.length === 0 && <p className="blank">None recorded yet.</p>}
          <ul>
            {order.receipts.map((r) => (
              <li key={`${r.reference}${r.source}`}>
                <Source receipt={r} />
                <small>
                  {display('date', r.received_on)}, {r.source}
                </small>
              </li>
            ))}
          </ul>
          <h2>Invoices on this order</h2>
          {order.invoices.length === 0 && <p className="blank">None.</p>}
          <ul>
            {order.invoices.map((i) => (
              <li key={i.document_id}>
                <Link to={`/documents/${i.document_id}`}>{i.number}</Link>
                <Status state={i.state} />
              </li>
            ))}
          </ul>
          <h2>Where this order came from</h2>
          <ul>
            <li>
              {order.document_id ? <Link to={`/documents/${order.document_id}`}>{order.source}</Link> : <span>{order.source}</span>}
              <small>{moment(order.created_at)}</small>
            </li>
          </ul>
        </aside>
      </div>
    </main>
  )
}
