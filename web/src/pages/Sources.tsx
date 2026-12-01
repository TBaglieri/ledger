import { useEffect, useState, type FormEvent } from 'react'
import { account, type LinkedSource, type SyncResult, type UploadResult } from '../api/account'
import { errorText } from '../lib/http'

function UploadSection() {
  const [files, setFiles] = useState<File[]>([])
  const [results, setResults] = useState<UploadResult[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      setResults(await account.upload(files))
    } catch (err) {
      setError(errorText(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="panel" aria-labelledby="h-upload">
      <header className="panel-head">
        <h2 id="h-upload">Upload statements</h2>
        <p className="lede">PDF or CSV, up to 10 MB each: Fidelity Accounts History and Positions exports, and the supported brokerages and exchanges.</p>
      </header>
      <form className="inline-form" onSubmit={submit}>
        <label className="field">
          <span>Statement files</span>
          <input type="file" multiple accept=".pdf,.csv" onChange={(e) => setFiles(Array.from(e.target.files ?? []))} />
        </label>
        <button type="submit" className="button" disabled={busy || files.length === 0}>
          Upload
        </button>
      </form>
      {error && (
        <p className="panel-error" role="alert">
          {error}
        </p>
      )}
      {results && (
        <ul className="rows" data-testid="upload-results">
          {results.map((r, i) => (
            <li key={`${r.name}-${i}`} className={r.status === 'rejected' ? 'is-error' : undefined}>
              <strong>{r.name}</strong>
              <span>
                {r.status === 'loaded'
                  ? `Loaded: ${r.transactions} transactions, ${r.holdings} holdings, ${r.issues} issues`
                  : r.status === 'duplicate'
                    ? 'Already uploaded'
                    : `Not loaded: ${r.reason ?? 'unknown reason'}`}
              </span>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

function describe(r: SyncResult): string {
  if (r.status === 'error') return `Sync failed: ${r.error ?? 'unknown error'}`
  const base = `Synced: ${r.transactions} transactions, ${r.holdings} holdings`
  return r.error ? `${base} (${r.error})` : base
}

function LinkedSection() {
  const [sources, setSources] = useState<LinkedSource[] | null>(null)
  const [address, setAddress] = useState('')
  const [label, setLabel] = useState('')
  const [message, setMessage] = useState<Record<number, string>>({})
  const [error, setError] = useState<string | null>(null)
  const [portal, setPortal] = useState<string | null>(null)

  const reload = () => account.linked().then(setSources, (e: unknown) => setError(errorText(e)))
  useEffect(() => {
    void reload()
  }, [])

  const addWallet = async (e: FormEvent) => {
    e.preventDefault()
    setError(null)
    try {
      await account.addSolana(address.trim(), label.trim())
      setAddress('')
      setLabel('')
      await reload()
    } catch (err) {
      setError(errorText(err))
    }
  }

  const linkBrokerage = async () => {
    setError(null)
    try {
      const s = await account.addSnapTrade('')
      if (s.portal_url) {
        setPortal(s.portal_url)
        window.open(s.portal_url, '_blank', 'noopener')
      }
      await reload()
    } catch (err) {
      setError(errorText(err))
    }
  }

  const sync = async (id: number) => {
    setMessage((m) => ({ ...m, [id]: 'Syncing…' }))
    try {
      const r = await account.sync(id)
      setMessage((m) => ({ ...m, [id]: describe(r) }))
    } catch (err) {
      setMessage((m) => ({ ...m, [id]: errorText(err) }))
    }
    await reload()
  }

  const unlink = async (id: number) => {
    await account.unlink(id)
    await reload()
  }

  return (
    <section className="panel" aria-labelledby="h-linked">
      <header className="panel-head">
        <h2 id="h-linked">Linked accounts</h2>
        <p className="lede">Read-only. Each sync saves the provider’s raw response, so every number still traces to its source.</p>
      </header>
      <ul className="rows">
        {(sources ?? []).map((s) => (
          <li key={s.id} data-testid={`linked-${s.id}`}>
            <strong>{s.label}</strong>
            <span className="muted">
              {s.kind === 'solana' ? `Solana ${s.address ?? ''}` : 'SnapTrade'} ·{' '}
              {s.last_synced_at ? `last synced ${s.last_synced_at.slice(0, 16).replace('T', ' ')}` : 'never synced'}
            </span>
            {s.last_error && <span className="is-error">Last error: {s.last_error}</span>}
            {message[s.id] && <span role="status">{message[s.id]}</span>}
            <span className="row-actions">
              <button type="button" className="button secondary" onClick={() => void sync(s.id)}>
                Sync now
              </button>
              <button type="button" className="link" onClick={() => void unlink(s.id)}>
                Remove
              </button>
            </span>
          </li>
        ))}
        {sources?.length === 0 && <li className="muted">No linked accounts yet.</li>}
      </ul>
      <form className="inline-form" onSubmit={addWallet}>
        <label className="field">
          <span>Wallet address</span>
          <input value={address} onChange={(e) => setAddress(e.target.value)} placeholder="Solana address (e.g. from Phantom)" required />
        </label>
        <label className="field">
          <span>Name</span>
          <input value={label} onChange={(e) => setLabel(e.target.value)} placeholder="Phantom" />
        </label>
        <button type="submit" className="button">
          Add wallet
        </button>
      </form>
      <div className="inline-form">
        <button type="button" className="button secondary" onClick={() => void linkBrokerage()}>
          Link a brokerage
        </button>
        <span className="muted">Fidelity and others through SnapTrade (opens their connection page).</span>
      </div>
      {portal && (
        <p className="notice" role="status">
          Finish connecting in the SnapTrade tab, then press Sync now. <a href={portal} target="_blank" rel="noopener noreferrer">Open it again</a>
        </p>
      )}
      {error && (
        <p className="panel-error" role="alert">
          {error}
        </p>
      )}
    </section>
  )
}

export function Sources() {
  return (
    <main className="sheet narrow">
      <h1 className="page-title">Sources</h1>
      <UploadSection />
      <LinkedSection />
    </main>
  )
}
