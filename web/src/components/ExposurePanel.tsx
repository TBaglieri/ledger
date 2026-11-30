import { useState } from 'react'
import { api } from '../api/client'
import type { ExposureBy } from '../api/types'
import { useAsync } from '../hooks/useAsync'
import { formatDate, formatMoney, formatPercent } from '../lib/format'
import { LlmBadge } from './Markers'

const GROUPINGS: { by: ExposureBy; label: string }[] = [
  { by: 'asset_class', label: 'Asset class' },
  { by: 'security', label: 'Security' },
  { by: 'account', label: 'Account' },
]

export function ExposurePanel() {
  const [by, setBy] = useState<ExposureBy>('asset_class')
  const res = useAsync(by, () => api.exposure(by))
  const data = res.data

  const maxAbs = data ? Math.max(...data.items.map((i) => Math.abs(Number(i.value))), 1) : 1

  return (
    <div className="exposure">
      <div className="segmented" role="group" aria-label="Group exposure by">
        {GROUPINGS.map((g) => (
          <button
            key={g.by}
            type="button"
            data-testid={`exposure-by-${g.by}`}
            aria-pressed={by === g.by}
            onClick={() => setBy(g.by)}
          >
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
        <>
          <ul className={`bars${res.loading ? ' stale' : ''}`} aria-busy={res.loading}>
            {data.items.map((item) => {
              const negative = item.value.startsWith('-')
              const pct = (Math.abs(Number(item.value)) / maxAbs) * 100
              return (
                <li
                  key={item.key}
                  data-testid={`exposure-row-${item.key}`}
                  data-negative={String(negative)}
                  data-flagged={String(item.issue_ids.length > 0)}
                  className={negative ? 'negative' : undefined}
                >
                  <span className="bar-label">
                    {item.label}
                    {item.has_llm_values && <LlmBadge />}
                    {negative && <span className="neg-note">negative position</span>}
                  </span>
                  <span className="bar-track" aria-hidden="true">
                    <span className="bar-fill" style={{ width: `${Math.max(pct, 0.75)}%` }} />
                  </span>
                  <span className="bar-value" data-testid={`exposure-${item.key}-value`} data-value={item.value}>
                    {formatMoney(item.value)}
                  </span>
                  <span className="bar-weight" data-testid={`exposure-${item.key}-weight`} data-value={item.weight}>
                    {formatPercent(item.weight)}
                  </span>
                </li>
              )
            })}
          </ul>
          <p className="exposure-total">
            <span>Total as of {formatDate(data.as_of)}</span>
            <span data-testid="exposure-total" data-value={data.total}>
              {formatMoney(data.total)}
            </span>
          </p>
          {data.excluded.length > 0 && (
            <div className="excluded" data-testid="exposure-excluded">
              <p>Not included because there’s no market value:</p>
              <ul>
                {data.excluded.map((e) => (
                  <li key={e.holding_id} data-testid={`exposure-excluded-${e.holding_id}`}>
                    <strong>{e.symbol}</strong>: {e.reason}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </>
      )}
    </div>
  )
}
