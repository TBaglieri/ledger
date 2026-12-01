import { useState } from 'react'
import { api } from '../api/client'
import type { ExposureBy } from '../api/types'
import { useAsync } from '../hooks/useAsync'
import { formatDate, formatMoney, formatPct } from '../lib/format'
import { LlmBadge } from './Markers'
import { slug } from './labels'
import { Num } from './Num'

const GROUPINGS: { by: ExposureBy; label: string }[] = [
  { by: 'asset_class', label: 'Asset class' },
  { by: 'security', label: 'Security' },
  { by: 'account', label: 'Account' },
  { by: 'currency', label: 'Currency' },
]

/** `date` null = latest view (each account on its own latest date). */
export function ExposurePanel({ date }: { date: string | null }) {
  const [by, setBy] = useState<ExposureBy>('asset_class')
  const res = useAsync(`${by}|${date ?? 'latest'}`, () => api.exposure(by, date ?? undefined))
  const data = res.data

  return (
    <div className="exposure">
      <div className="segmented" role="group" aria-label="Group exposure by">
        {GROUPINGS.map((g) => (
          <button key={g.by} type="button" data-testid={`exposure-by-${g.by}`} aria-pressed={by === g.by} onClick={() => setBy(g.by)}>
            {g.label}
          </button>
        ))}
      </div>

      {res.error && (
        <p className="panel-error" role="alert" data-testid="exposure-error">
          Couldn’t load exposure: {res.error.message}
        </p>
      )}
      {!data && !res.error && (
        <p className="loading" data-testid="exposure-loading">
          Loading exposure…
        </p>
      )}

      {data && (
        <div className={res.loading ? 'stale' : undefined} aria-busy={res.loading}>
          <p className="exposure-when" data-testid="exposure-when">
            {data.date
              ? `On ${formatDate(data.date)}.`
              : new Set(data.dates_used).size === 1
                ? `Shares of each account’s latest value, all on ${formatDate(data.dates_used[0]!)}.`
                : data.dates_used.length > 0
                ? `Shares of each account’s latest value. The accounts are valued on different dates (${formatDate(data.dates_used[0]!)} to ${formatDate(data.dates_used.at(-1)!)}), so no total is shown.`
                : 'No account has data yet.'}
          </p>
          {data.by_currency.map((c) => {
            const maxAbs = Math.max(...c.groups.map((g) => Math.abs(Number(g.value))), 1)
            return (
              <section key={c.currency} className="expo-currency" data-testid={`exposure-${c.currency}`} aria-label={`Exposure in ${c.currency}`}>
                {data.by_currency.length > 1 && <h3>{c.currency}</h3>}
                <ul className="bars">
                  {c.groups.map((g) => {
                    const id = `exposure-row-${c.currency}-${slug(g.key)}`
                    const negative = g.value.startsWith('-')
                    const pct = (Math.abs(Number(g.value)) / maxAbs) * 100
                    return (
                      <li
                        key={g.key}
                        data-testid={id}
                        data-key={g.key}
                        data-negative={String(negative)}
                        data-flagged={String(g.meta.issue_ids.length > 0)}
                        className={negative ? 'negative' : undefined}
                      >
                        <span className="bar-label">
                          {g.label}
                          {g.meta.extraction_methods.includes('llm') && <LlmBadge />}
                          {negative && <span className="neg-note">negative</span>}
                          {g.meta.issue_ids.length > 0 && <span className="neg-note">has issues</span>}
                        </span>
                        <span className="bar-track" aria-hidden="true">
                          <span className="bar-fill" style={{ width: `${Math.max(pct, 0.75)}%` }} />
                        </span>
                        <span className="bar-value">
                          <Num
                            testId={`${id}-value`}
                            refs={g.refs}
                            fieldLabel="Exposure"
                            subject={`${g.label} (${c.currency})`}
                            value={g.value}
                            format="money"
                            currency={c.currency}
                            methods={g.meta.extraction_methods}
                          />
                        </span>
                        <span className="bar-weight" data-testid={`${id}-percent`} data-value={g.percent ?? ''}>
                          {g.percent === null ? '–' : formatPct(g.percent)}
                        </span>
                      </li>
                    )
                  })}
                </ul>
                {data.date && (
                  <p className="exposure-total">
                    <span>Total in {c.currency}</span>
                    <span data-testid={`exposure-total-${c.currency}`} data-value={c.total}>
                      {formatMoney(c.total, c.currency)}
                    </span>
                  </p>
                )}
              </section>
            )
          })}
          {(data.unpriced.length > 0 || data.excluded_accounts.length > 0) && (
            <div className="excluded" data-testid="exposure-excluded">
              {data.unpriced.length > 0 && (
                <>
                  <p>Not included because there’s no price:</p>
                  <ul>
                    {data.unpriced.map((u) => (
                      <li key={`${u.account}-${u.symbol}`} data-testid={`exposure-unpriced-${slug(u.symbol)}`}>
                        <strong>{u.symbol}</strong> in {u.account}
                      </li>
                    ))}
                  </ul>
                </>
              )}
              {data.excluded_accounts.length > 0 && (
                <>
                  <p>Accounts without data on this date:</p>
                  <ul>
                    {data.excluded_accounts.map((e) => (
                      <li key={e}>{e.replace('(out_of_coverage)', '(outside its coverage)')}</li>
                    ))}
                  </ul>
                </>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  )
}
