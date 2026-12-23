import { useEffect, useRef, useState, type FormEvent } from 'react'
import { api, type Me, type Problem } from './api'
import { ROLE_LABEL } from './format'
import { ribbon, useSize, type Point } from './ui'

/** Loose lines gather, turn once and arrive at a single point on the edge of the form. */
function Route() {
  const [ref, { width: w, height: h }] = useSize<SVGSVGElement>()
  const at = (points: Point[]): Point[] => points.map(([x, y]) => [x * w, y * h])
  const end: Point = [1, 0.18]
  const blue = ribbon(
    at([[0.3, -0.03], [0.34, 0.2], [0.5, 0.36], [0.68, 0.45], [0.82, 0.52], [0.8, 0.2], end]),
    at([[0.86, -0.03], [0.8, 0.16], [0.56, 0.24], [0.74, 0.53], [0.92, 0.84], [0.93, 0.34], end]),
    36,
  )
  const grey = ribbon(
    at([[-0.03, 0.2], [0.2, 0.14], [0.42, 0.36], [0.68, 0.45], [0.86, 0.54], [0.9, 0.86], [1.03, 1.03]]),
    at([[-0.03, 0.5], [0.24, 0.44], [0.46, 0.28], [0.74, 0.53], [0.84, 0.62], [0.66, 0.9], [0.7, 1.03]]),
    26,
  )
  return (
    <svg ref={ref} className="route" aria-hidden="true">
      {w > 0 && (
        <>
          <g className="ghost">
            {grey.map((d, i) => (
              <path key={i} d={d} pathLength={1} />
            ))}
          </g>
          <g>
            {blue.map((d, i) => (
              <path key={i} d={d} pathLength={1} />
            ))}
          </g>
          <circle className="node" cx={w} cy={end[1] * h} r="7" />
          <circle className="node-dot" cx={w} cy={end[1] * h} r="2.5" />
        </>
      )}
    </svg>
  )
}

export function SignIn({ onSignIn }: { onSignIn: (me: Me) => void }) {
  const [accounts, setAccounts] = useState<Awaited<ReturnType<typeof api.demoAccounts>>['accounts']>([])
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const passwordInput = useRef<HTMLInputElement>(null)

  useEffect(() => {
    api.demoAccounts().then((reply) => setAccounts(reply.accounts), () => {})
  }, [])

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      onSignIn(await api.signIn(email, password))
    } catch (problem) {
      setError((problem as Problem).message)
      setBusy(false)
    }
  }

  const workspaces = [...new Set(accounts.map((a) => a.workspace))]
  return (
    <main className="sign-in">
      <section className="intro">
        <Route />
        <img src="/odysseon-logo.png" width="112" height="112" alt="Odysseon Technologies" />
        <div>
          <p className="product">PRISM</p>
          <h1>
            Every value,
            <br />
            back to its source.
          </h1>
          <p className="lead">
            PRISM reads invoices, orders and delivery notes, checks them against each other and shows a reviewer exactly where each number came from.
          </p>
        </div>
      </section>
      <section className="entry">
        <form onSubmit={submit}>
          <h2>Sign in</h2>
          <label>
            Email
            <input type="email" required autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} />
          </label>
          <label>
            Password
            <input
              ref={passwordInput}
              type="password"
              required
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </label>
          {error && (
            <p className="error-text" role="alert">
              {error}
            </p>
          )}
          <button className="primary" disabled={busy}>
            {busy ? 'Signing in' : 'Sign in'}
          </button>
        </form>
        {accounts.length > 0 && (
          <div className="demo">
            <p>Demo accounts. Choose one to fill in the email. Every company, person and document is fictional.</p>
            {workspaces.map((workspace) => (
              <section key={workspace}>
                <h3>{workspace.replace(' (fictional)', '')}</h3>
                <ul>
                  {accounts
                    .filter((a) => a.workspace === workspace)
                    .map((a) => (
                      <li key={a.email}>
                        <button
                          type="button"
                          aria-pressed={email === a.email}
                          onClick={() => {
                            setEmail(a.email)
                            passwordInput.current?.focus()
                          }}
                        >
                          <b>{a.name}</b>
                          <span>{ROLE_LABEL[a.role]}</span>
                        </button>
                      </li>
                    ))}
                </ul>
              </section>
            ))}
          </div>
        )}
      </section>
    </main>
  )
}
