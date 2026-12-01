import { useCallback, useEffect, useState } from 'react'
import { account, type Me } from './api/account'
import { api } from './api/client'
import App from './App'
import { useAsync } from './hooks/useAsync'
import { UNAUTHORIZED_EVENT } from './lib/http'
import { AuthForm } from './pages/AuthForm'
import { Settings } from './pages/Settings'
import { Sources } from './pages/Sources'

function useHashRoute(): string {
  const read = () => window.location.hash.replace(/^#/, '') || '/'
  const [route, setRoute] = useState(read)
  useEffect(() => {
    const on = () => setRoute(read())
    window.addEventListener('hashchange', on)
    return () => window.removeEventListener('hashchange', on)
  }, [])
  return route
}

function EmptyState() {
  return (
    <section className="panel empty-state" data-testid="empty-state" aria-labelledby="h-empty">
      <header className="panel-head">
        <h2 id="h-empty">Nothing here yet</h2>
        <p className="lede">Add your first account. Every number you see will link back to the line it came from.</p>
      </header>
      <ul className="next-steps">
        <li>
          <a className="button" href="#/sources">
            Upload a statement
          </a>
          <span>PDF or CSV exports (Fidelity, brokerages, exchanges).</span>
        </li>
        <li>
          <a className="button secondary" href="#/sources">
            Link an account
          </a>
          <span>A Solana wallet address, or a brokerage through SnapTrade.</span>
        </li>
      </ul>
    </section>
  )
}

function Dashboard() {
  const accounts = useAsync('root-accounts', api.accounts)
  if (accounts.error) {
    return (
      <p className="panel-error" role="alert">
        Couldn’t load your accounts ({accounts.error.message}).
      </p>
    )
  }
  if (!accounts.data) return <p className="loading">Loading your accounts…</p>
  if (accounts.data.length === 0) {
    return (
      <main className="sheet">
        <EmptyState />
      </main>
    )
  }
  return <App />
}

function UserBar({ me, onLogout }: { me: Me; onLogout: () => void }) {
  return (
    <nav className="userbar" aria-label="Account">
      <a href="#/">Dashboard</a>
      <a href="#/sources">Sources</a>
      <a href="#/settings">Settings</a>
      <span className="userbar-email" data-testid="user-email">
        {me.email}
      </span>
      <button type="button" className="link" onClick={onLogout}>
        Log out
      </button>
    </nav>
  )
}

export default function Root() {
  /** undefined = still checking the session; null = logged out. */
  const [me, setMe] = useState<Me | null | undefined>(undefined)
  const route = useHashRoute()

  useEffect(() => {
    let cancelled = false
    account.me().then(
      (m) => !cancelled && setMe(m),
      () => !cancelled && setMe(null),
    )
    const lost = () => setMe(null)
    window.addEventListener(UNAUTHORIZED_EVENT, lost)
    return () => {
      cancelled = true
      window.removeEventListener(UNAUTHORIZED_EVENT, lost)
    }
  }, [])

  const loggedIn = useCallback((m: Me) => {
    setMe(m)
    window.location.hash = '#/'
  }, [])

  const logout = useCallback(async () => {
    try {
      await account.logout()
    } finally {
      setMe(null)
      window.location.hash = '#/login'
    }
  }, [])

  if (me === undefined) return <p className="loading">Loading…</p>
  if (me === null) {
    return <AuthForm mode={route === '/register' ? 'register' : 'login'} onDone={loggedIn} />
  }
  return (
    <>
      <UserBar me={me} onLogout={logout} />
      {route === '/settings' ? (
        <Settings onDeleted={() => setMe(null)} />
      ) : route === '/sources' ? (
        <Sources />
      ) : (
        <Dashboard />
      )}
    </>
  )
}
