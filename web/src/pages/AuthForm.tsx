import { useState, type FormEvent } from 'react'
import { account, type Me } from '../api/account'
import { errorText } from '../lib/http'

export function AuthForm({ mode, onDone }: { mode: 'login' | 'register'; onDone: (me: Me) => void }) {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const register = mode === 'register'

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      onDone(register ? await account.register(email, password) : await account.login(email, password))
    } catch (err) {
      setError(errorText(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <main className="auth">
      <p className="wordmark">
        <svg viewBox="0 0 16 16" aria-hidden="true">
          <path d="M3.5 8.6 6.4 11.5 12.5 4.5" />
        </svg>
        Ledger
      </p>
      <form className="panel auth-form" onSubmit={submit} aria-labelledby="h-auth">
        <h1 id="h-auth">{register ? 'Create your account' : 'Log in'}</h1>
        <label className="field">
          <span>Email</span>
          <input type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
        </label>
        <label className="field">
          <span>Password</span>
          <input
            type="password"
            autoComplete={register ? 'new-password' : 'current-password'}
            required
            minLength={register ? 10 : undefined}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </label>
        {register && <p className="hint">At least 10 characters.</p>}
        {error && (
          <p className="panel-error" role="alert">
            {error}
          </p>
        )}
        <button type="submit" className="button" disabled={busy}>
          {register ? 'Create account' : 'Log in'}
        </button>
        <p className="auth-switch">
          {register ? (
            <>
              Already have an account? <a href="#/login">Log in</a>
            </>
          ) : (
            <>
              New here? <a href="#/register">Create an account</a>
            </>
          )}
        </p>
      </form>
    </main>
  )
}
