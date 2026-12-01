import { useEffect, useState, type FormEvent } from 'react'
import { account, type McpToken } from '../api/account'
import { errorText } from '../lib/http'

function PasswordSection() {
  const [old, setOld] = useState('')
  const [next, setNext] = useState('')
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    try {
      await account.changePassword(old, next)
      setOld('')
      setNext('')
      setMsg({ ok: true, text: 'Password changed. Other sessions were logged out.' })
    } catch (err) {
      setMsg({ ok: false, text: errorText(err) })
    }
  }

  return (
    <section className="panel" aria-labelledby="h-password">
      <header className="panel-head">
        <h2 id="h-password">Password</h2>
      </header>
      <form className="stack" onSubmit={submit}>
        <label className="field">
          <span>Current password</span>
          <input type="password" autoComplete="current-password" required value={old} onChange={(e) => setOld(e.target.value)} />
        </label>
        <label className="field">
          <span>New password</span>
          <input
            type="password"
            autoComplete="new-password"
            minLength={10}
            required
            value={next}
            onChange={(e) => setNext(e.target.value)}
          />
        </label>
        <button type="submit" className="button">
          Change password
        </button>
        {msg && (
          <p className={msg.ok ? 'notice' : 'panel-error'} role={msg.ok ? 'status' : 'alert'}>
            {msg.text}
          </p>
        )}
      </form>
    </section>
  )
}

function TokensSection() {
  const [tokens, setTokens] = useState<McpToken[] | null>(null)
  const [label, setLabel] = useState('')
  const [fresh, setFresh] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  const reload = () => account.tokens().then(setTokens, (e: unknown) => setError(errorText(e)))
  useEffect(() => {
    void reload()
  }, [])

  const create = async (e: FormEvent) => {
    e.preventDefault()
    try {
      const t = await account.createToken(label || 'MCP token')
      setFresh(t.token)
      setLabel('')
      await reload()
    } catch (err) {
      setError(errorText(err))
    }
  }

  const revoke = async (id: number) => {
    await account.deleteToken(id)
    await reload()
  }

  return (
    <section className="panel" aria-labelledby="h-tokens">
      <header className="panel-head">
        <h2 id="h-tokens">MCP tokens</h2>
        <p className="lede">
          Lets Claude read your data through the MCP server: <code>LEDGER_MCP_TOKEN=… uv run python -m ledger.mcp</code>.
          It can only see your accounts, read-only.
        </p>
      </header>
      {fresh && (
        <div className="notice" data-testid="new-token" role="status">
          <p>Copy this token now. It won’t be shown again.</p>
          <code className="token">{fresh}</code>
          <button type="button" className="button secondary" onClick={() => setFresh(null)}>
            Done
          </button>
        </div>
      )}
      <form className="inline-form" onSubmit={create}>
        <label className="field">
          <span>Token name</span>
          <input value={label} onChange={(e) => setLabel(e.target.value)} placeholder="e.g. laptop" />
        </label>
        <button type="submit" className="button">
          Create token
        </button>
      </form>
      {error && (
        <p className="panel-error" role="alert">
          {error}
        </p>
      )}
      <ul className="rows">
        {(tokens ?? []).map((t) => (
          <li key={t.id} data-testid={`token-${t.id}`}>
            <strong>{t.label}</strong>
            <span className="muted">
              created {t.created_at.slice(0, 10)}
              {t.last_used_at ? `, last used ${t.last_used_at.slice(0, 10)}` : ', never used'}
            </span>
            <button type="button" className="link" onClick={() => void revoke(t.id)}>
              Revoke
            </button>
          </li>
        ))}
        {tokens?.length === 0 && <li className="muted">No tokens yet.</li>}
      </ul>
    </section>
  )
}

function DeleteSection({ onDeleted }: { onDeleted: () => void }) {
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string | null>(null)

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    try {
      await account.deleteAccount(password)
      window.location.hash = '#/login'
      onDeleted()
    } catch (err) {
      setError(errorText(err))
    }
  }

  return (
    <section className="panel danger" aria-labelledby="h-delete">
      <header className="panel-head">
        <h2 id="h-delete">Delete account</h2>
        <p className="lede">Removes your login, every account, transaction and uploaded file. This can’t be undone.</p>
      </header>
      <form className="stack" onSubmit={submit}>
        <label className="field">
          <span>Confirm with your password</span>
          <input type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} />
        </label>
        <button type="submit" className="button danger" disabled={!password}>
          Delete my account and data
        </button>
        {error && (
          <p className="panel-error" role="alert">
            {error}
          </p>
        )}
      </form>
    </section>
  )
}

export function Settings({ onDeleted }: { onDeleted: () => void }) {
  return (
    <main className="sheet narrow">
      <h1 className="page-title">Settings</h1>
      <PasswordSection />
      <TokensSection />
      <DeleteSection onDeleted={onDeleted} />
    </main>
  )
}
