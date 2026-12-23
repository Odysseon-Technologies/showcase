import { useCallback, useEffect, useState } from 'react'
import { api, Problem, type Me } from './api'
import { ROLE_LABEL } from './format'
import { Exports } from './Exports'
import { Insights } from './Insights'
import { Order, Orders } from './Orders'
import { Queue } from './Queue'
import { Review } from './Review'
import { SignIn } from './SignIn'
import { go, Link } from './ui'

export function App() {
  const [me, setMe] = useState<Me | null | undefined>(undefined)
  const [path, setPath] = useState(location.pathname)
  const [error, setError] = useState('')

  useEffect(() => {
    const update = () => setPath(location.pathname)
    addEventListener('popstate', update)
    return () => removeEventListener('popstate', update)
  }, [])

  const load = useCallback(() => {
    setError('')
    api.me().then(setMe, (problem: Problem) => (problem.status === 401 ? setMe(null) : setError(problem.message)))
  }, [])
  useEffect(load, [load])

  if (error) {
    return (
      <main className="message">
        <h1>PRISM is not responding</h1>
        <p>{error}</p>
        <button className="primary" onClick={load}>
          Try again
        </button>
      </main>
    )
  }
  if (me === undefined) return <main className="message" aria-busy="true" />
  if (me === null) return <SignIn onSignIn={setMe} />

  const signedOut = () => setMe(null)
  const [, section, id] = path.match(/^\/(documents|orders)\/([0-9a-f-]{36})$/) ?? []
  const documentId = section === 'documents' ? id : undefined
  const inOrders = path.startsWith('/orders')
  const inExports = path === '/export'
  const inInsights = path === '/insights'
  return (
    <div className={documentId ? 'app split' : 'app'}>
      <header className="bar">
        <div>
          <Link to="/" className="wordmark">
            PRISM
          </Link>
          {documentId ? (
            <Link to="/" className="back">
              <svg viewBox="0 0 16 16" aria-hidden="true">
                <path d="M14 8H2.5M7 3.5 2.5 8 7 12.5" />
              </svg>
              Work queue
            </Link>
          ) : (
            <>
              <p className="maker">by Odysseon Technologies</p>
              <nav aria-label="Main">
                <Link to="/" current={!inOrders && !inExports && !inInsights}>
                  Work queue
                </Link>
                {me.uses_orders && (
                  <Link to="/orders" current={inOrders}>
                    Orders
                  </Link>
                )}
                <Link to="/export" current={inExports}>
                  Export
                </Link>
                <Link to="/insights" current={inInsights}>
                  Insights
                </Link>
              </nav>
            </>
          )}
        </div>
        <div>
          <p className="person">
            <b>{me.name}</b>
            <span>
              {ROLE_LABEL[me.role] ?? me.role}, {me.workspace}
            </span>
          </p>
          <button className="quiet" onClick={() => api.signOut().finally(() => (go('/'), signedOut()))}>
            Sign out
          </button>
        </div>
      </header>
      {documentId ? (
        <Review key={documentId} id={documentId} onSignedOut={signedOut} />
      ) : section === 'orders' ? (
        <Order key={id} id={id!} onSignedOut={signedOut} />
      ) : inInsights ? (
        <Insights onSignedOut={signedOut} />
      ) : inExports ? (
        <Exports me={me} onSignedOut={signedOut} />
      ) : inOrders ? (
        <Orders me={me} onSignedOut={signedOut} />
      ) : (
        <Queue me={me} onSignedOut={signedOut} />
      )}
    </div>
  )
}
