import { useLayoutEffect, useRef, useState } from 'react'
import type { AccountSeries, SeriesPoint } from '../api/types'
import { formatDate, formatMoney, formatMonth } from '../lib/format'
import { DerivedBadge } from './Markers'
import { seriesSlot } from './labels'

interface Props {
  series: AccountSeries[]
  /** Every account id, so swatch slots match the latest-values table (seriesSlot). */
  accountIds: number[]
}

const HEIGHT = 280
const PAD = { top: 16, right: 20, bottom: 34, left: 68 }

function useWidth<T extends HTMLElement>(fallback: number) {
  const ref = useRef<T>(null)
  const [width, setWidth] = useState(fallback)
  useLayoutEffect(() => {
    const el = ref.current
    if (!el || typeof ResizeObserver === 'undefined') return
    const ro = new ResizeObserver(([entry]) => {
      if (entry) setWidth(Math.max(280, Math.round(entry.contentRect.width)))
    })
    ro.observe(el)
    return () => ro.disconnect()
  }, [])
  return [ref, width] as const
}

/** Round tick step: 1, 2, 2.5 or 5 x 10^n. Geometry only; displayed values never come from floats. */
function niceStep(range: number, target: number): number {
  const raw = range / target
  const mag = 10 ** Math.floor(Math.log10(raw))
  const norm = raw / mag
  const nice = norm <= 1 ? 1 : norm <= 2 ? 2 : norm <= 2.5 ? 2.5 : norm <= 5 ? 5 : 10
  return nice * mag
}

function compact(n: number, currency: string): string {
  const sym = currency === 'USD' ? '$' : ''
  const sign = n < 0 ? '-' : ''
  const a = Math.abs(n)
  const body = a >= 1000 ? `${(a / 1000).toFixed(a % 1000 === 0 ? 0 : 1)}k` : a.toFixed(0)
  return `${sign}${sym}${body}${sym ? '' : ` ${currency}`}`
}

const toTime = (iso: string) => Date.UTC(Number(iso.slice(0, 4)), Number(iso.slice(5, 7)) - 1, Number(iso.slice(8, 10)))

interface Active {
  series: AccountSeries
  point: SeriesPoint
}

function pointNote(p: SeriesPoint): string | null {
  if (p.total === null) return 'No cash balance is stated on this date, so the account value is unknown (not plotted).'
  if (!p.complete) return 'Incomplete: a position has no price, so it is left out of this value.'
  return null
}

function CurrencyChart({ currency, series, allIds }: { currency: string; series: AccountSeries[]; allIds: number[] }) {
  const [wrapRef, width] = useWidth<HTMLDivElement>(760)
  const [active, setActive] = useState<Active | null>(null)
  const [asTable, setAsTable] = useState(false)

  const plotted = series.flatMap((s) => s.points.filter((p) => p.total !== null).map((p) => ({ s, p, v: Number(p.total) })))
  const dates = series.flatMap((s) => s.points.map((p) => p.date))
  if (dates.length === 0) return null

  const tMin = Math.min(...dates.map(toTime))
  const tMax = Math.max(...dates.map(toTime))
  const vals = plotted.map((x) => x.v)
  const lo = Math.min(0, ...vals)
  const hi = Math.max(0, ...vals)
  const step = niceStep(Math.max(hi - lo, 1), 4)
  const yMin = Math.floor(lo / step) * step
  const yMax = Math.ceil(hi / step) * step || step
  const ticks: number[] = []
  for (let t = yMin; t <= yMax + step / 2; t += step) ticks.push(t)

  const innerW = width - PAD.left - PAD.right
  const innerH = HEIGHT - PAD.top - PAD.bottom
  const x = (iso: string) => PAD.left + (tMax === tMin ? innerW / 2 : ((toTime(iso) - tMin) / (tMax - tMin)) * innerW)
  const y = (v: number) => PAD.top + innerH - ((v - yMin) / (yMax - yMin)) * innerH

  const months: string[] = []
  const d = new Date(tMin)
  d.setUTCDate(1)
  d.setUTCMonth(d.getUTCMonth() + 1)
  while (d.getTime() <= tMax) {
    months.push(d.toISOString().slice(0, 10))
    d.setUTCMonth(d.getUTCMonth() + 1)
  }
  const labelEvery = Math.max(1, Math.ceil((months.length * 64) / innerW))

  return (
    <div className="chart" ref={wrapRef} data-testid={`chart-${currency}`}>
      <div className="chart-head">
        <h3>{currency}</h3>
        <ul className="legend" aria-label="Accounts">
          {series.map((s) => (
            <li key={s.account_id} data-testid={`legend-${s.account_id}-${currency}`}>
              <span className={`swatch slot-${seriesSlot(s.account_id, allIds)}`} aria-hidden="true" />
              {s.institution}
              {s.derived && <DerivedBadge />}
            </li>
          ))}
        </ul>
        <button type="button" className="link small" data-testid={`chart-table-toggle-${currency}`} aria-pressed={asTable} onClick={() => setAsTable((v) => !v)}>
          {asTable ? 'Show chart' : 'Show as table'}
        </button>
      </div>

      {asTable ? (
        <div className="table-wrap">
          <table className="ledger-table" data-testid={`chart-table-${currency}`}>
            <thead>
              <tr>
                <th scope="col">Account</th>
                <th scope="col">Date</th>
                <th scope="col" className="n">Securities</th>
                <th scope="col" className="n">Cash</th>
                <th scope="col" className="n">Value</th>
              </tr>
            </thead>
            <tbody>
              {series.flatMap((s) =>
                s.points.map((p) => (
                  <tr key={`${s.account_id}-${p.date}`}>
                    <th scope="row">{s.institution}</th>
                    <td>{formatDate(p.date)}</td>
                    <td className="n">{formatMoney(p.securities_value, currency)}</td>
                    <td className="n">{p.cash === null ? <span className="missing">not stated</span> : formatMoney(p.cash, currency)}</td>
                    <td className="n">
                      {p.total === null ? <span className="missing">unknown</span> : formatMoney(p.total, currency)}
                      {!p.complete && p.total !== null ? ' (incomplete)' : ''}
                    </td>
                  </tr>
                )),
              )}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="plot">
          <svg
            className="chart-svg"
            viewBox={`0 0 ${width} ${HEIGHT}`}
            width="100%"
            height={HEIGHT}
            role="img"
            aria-label={`Account values in ${currency} over time, one line per account. Use Show as table for the numbers.`}
          >
            <g className="grid" aria-hidden="true">
              {ticks.map((t) => (
                <g key={t}>
                  <line x1={PAD.left} x2={width - PAD.right} y1={y(t)} y2={y(t)} className={t === 0 ? 'zero' : undefined} />
                  <text x={PAD.left - 10} y={y(t)} dy="0.32em" textAnchor="end">
                    {compact(t, currency)}
                  </text>
                </g>
              ))}
              {months.map((m, i) =>
                i % labelEvery === 0 ? (
                  <text key={m} x={x(m)} y={HEIGHT - 10} textAnchor="middle" className="x-label">
                    {formatMonth(m)}
                  </text>
                ) : null,
              )}
            </g>

            {series.map((s) => {
              const slot = seriesSlot(s.account_id, allIds)
              const pts = s.points
              return (
                <g key={s.account_id} className={`series slot-${slot}`}>
                  {pts.slice(1).map((p, i) => {
                    const prev = pts[i]!
                    if (p.total === null || prev.total === null) return null
                    const partial = !p.complete || !prev.complete
                    return (
                      <path
                        key={p.date}
                        className={partial ? 'line partial' : 'line'}
                        d={`M${x(prev.date)},${y(Number(prev.total))} L${x(p.date)},${y(Number(p.total))}`}
                      />
                    )
                  })}
                  {pts.map((p) => {
                    if (p.total === null) return null
                    const isActive = active?.series === s && active.point === p
                    return (
                      <g
                        key={p.date}
                        className={`pt${p.complete ? '' : ' incomplete'}${isActive ? ' active' : ''}`}
                        data-testid={`chart-point-${s.account_id}-${currency}-${p.date}`}
                        data-complete={String(p.complete)}
                        data-value={p.total}
                        tabIndex={0}
                        role="button"
                        aria-label={`${s.institution}, ${formatDate(p.date)}: ${formatMoney(p.total, currency)}${p.complete ? '' : ' (incomplete)'}`}
                        onMouseEnter={() => setActive({ series: s, point: p })}
                        onMouseLeave={() => setActive(null)}
                        onFocus={() => setActive({ series: s, point: p })}
                        onBlur={() => setActive(null)}
                      >
                        <circle className="hit" cx={x(p.date)} cy={y(Number(p.total))} r={12} />
                        <circle className="mark" cx={x(p.date)} cy={y(Number(p.total))} r={p.complete ? 3.5 : 4.5} />
                      </g>
                    )
                  })}
                </g>
              )
            })}
          </svg>

          {active && active.point.total !== null && (
            <div
              className={`tooltip${x(active.point.date) > width * 0.6 ? ' left' : ''}`}
              data-testid="chart-tooltip"
              role="status"
              style={{ left: `${(x(active.point.date) / width) * 100}%`, top: `${y(Number(active.point.total))}px` }}
            >
              <p className="tt-date">
                {active.series.institution} {active.series.account_number}
              </p>
              <p className="tt-date">{formatDate(active.point.date)}</p>
              <p className="tt-total">{formatMoney(active.point.total, currency)}</p>
              <table>
                <tbody>
                  <tr>
                    <th scope="row">Securities</th>
                    <td>{formatMoney(active.point.securities_value, currency)}</td>
                  </tr>
                  <tr>
                    <th scope="row">{active.series.derived ? 'Cash (derived)' : 'Cash (stated)'}</th>
                    <td>{active.point.cash === null ? 'not stated' : formatMoney(active.point.cash, currency)}</td>
                  </tr>
                </tbody>
              </table>
              {pointNote(active.point) && <p className="tt-note gap">{pointNote(active.point)}</p>}
              {active.series.derived && <p className="tt-note">Derived from trades, valued at last trade prices</p>}
            </div>
          )}
        </div>
      )}
    </div>
  )
}

export function ValueChart({ series, accountIds }: Props) {
  if (series.length === 0) {
    return (
      <p className="empty" data-testid="chart-empty">
        No valuation points yet. Load statements to see account values over time.
      </p>
    )
  }
  // accounts still loading or failed: fall back to the ids the series have
  const allIds = accountIds.length ? accountIds : [...new Set(series.map((s) => s.account_id))]
  const currencies = [...new Set(series.map((s) => s.currency))].sort((a, b) => (a === 'USD' ? -1 : b === 'USD' ? 1 : a.localeCompare(b)))
  const unknown = series.flatMap((s) => s.points.filter((p) => p.total === null).map((p) => ({ s, p })))
  const incomplete = series.flatMap((s) => s.points.filter((p) => p.total !== null && !p.complete).map((p) => ({ s, p })))
  return (
    <div className="charts">
      {currencies.map((c) => (
        <CurrencyChart key={c} currency={c} series={series.filter((s) => s.currency === c)} allIds={allIds} />
      ))}
      {(unknown.length > 0 || incomplete.length > 0) && (
        <ul className="chart-gaps" data-testid="chart-gaps" aria-label="Points that are missing or incomplete">
          {unknown.map(({ s, p }) => (
            <li key={`u-${s.account_id}-${s.currency}-${p.date}`} data-testid={`chart-gap-${s.account_id}-${s.currency}-${p.date}`}>
              <span className="gap-key" aria-hidden="true" />
              <span>
                <strong>
                  {s.institution}, {formatDate(p.date)}
                </strong>{' '}
                ({s.currency}): no cash balance stated on this date, so the value is unknown and not plotted.
              </span>
            </li>
          ))}
          {incomplete.map(({ s, p }) => (
            <li key={`i-${s.account_id}-${s.currency}-${p.date}`} data-testid={`chart-gap-${s.account_id}-${s.currency}-${p.date}`}>
              <span className="gap-key" aria-hidden="true" />
              <span>
                <strong>
                  {s.institution}, {formatDate(p.date)}
                </strong>{' '}
                ({s.currency}) is incomplete: a position has no price and is left out.
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
