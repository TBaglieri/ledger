import { useLayoutEffect, useRef, useState } from 'react'
import type { Account, ValuePoint } from '../api/types'
import { formatDate, formatMoney, formatMonth } from '../lib/format'

interface Props {
  points: ValuePoint[]
  accounts: Account[]
}

const HEIGHT = 260
const PAD = { top: 16, right: 20, bottom: 34, left: 64 }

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

/** Round tick step: 1, 2, 2.5 or 5 x 10^n. Geometry only; values are never displayed from floats. */
function niceStep(range: number, target: number): number {
  const raw = range / target
  const mag = 10 ** Math.floor(Math.log10(raw))
  const norm = raw / mag
  const nice = norm <= 1 ? 1 : norm <= 2 ? 2 : norm <= 2.5 ? 2.5 : norm <= 5 ? 5 : 10
  return nice * mag
}

function compactUsd(n: number): string {
  if (Math.abs(n) >= 1000) return `$${(n / 1000).toFixed(n % 1000 === 0 ? 0 : 1)}k`
  return `$${n.toFixed(0)}`
}

function gapNotes(p: ValuePoint, names: Map<number, string>): string[] {
  const notes = p.missing_account_ids.map(
    (id) => `${names.get(id) ?? `Account ${id}`} has no balance for this date, so it is not included`,
  )
  if (p.missing_value_count > 0) {
    notes.push(
      `${p.missing_value_count} holding${p.missing_value_count === 1 ? ' has' : 's have'} no market value and ${p.missing_value_count === 1 ? 'is' : 'are'} left out`,
    )
  }
  return notes
}

export function ValueChart({ points, accounts }: Props) {
  const [wrapRef, width] = useWidth<HTMLDivElement>(720)
  const [active, setActive] = useState<number | null>(null)
  const names = new Map(accounts.map((a) => [a.id, a.name]))

  if (points.length === 0) {
    return (
      <p className="empty" data-testid="chart-empty">
        No holdings snapshots yet. Load statements to see the portfolio value over time.
      </p>
    )
  }

  const values = points.map((p) => Number(p.value))
  const lo = Math.min(...values)
  const hi = Math.max(...values)
  const step = niceStep(Math.max(hi - lo, hi * 0.05, 1), 4)
  const yMin = Math.max(0, Math.floor((lo - step * 0.5) / step) * step)
  const yMax = Math.ceil((hi + step * 0.25) / step) * step
  const ticks: number[] = []
  for (let t = yMin; t <= yMax + step / 2; t += step) ticks.push(t)

  const innerW = width - PAD.left - PAD.right
  const innerH = HEIGHT - PAD.top - PAD.bottom
  const x = (i: number) => PAD.left + (points.length === 1 ? innerW / 2 : (i / (points.length - 1)) * innerW)
  const y = (v: number) => PAD.top + innerH - ((v - yMin) / (yMax - yMin)) * innerH

  // Thin x labels so each gets ~72px; the first and last are always shown.
  const labelEvery = Math.max(1, Math.ceil((points.length * 72) / innerW))
  const showLabel = (i: number) => i === 0 || i === points.length - 1 || (i % labelEvery === 0 && points.length - 1 - i >= labelEvery)

  const segments = points.slice(1).map((p, i) => {
    const prev = points[i]!
    return {
      key: p.date,
      d: `M${x(i)},${y(values[i]!)} L${x(i + 1)},${y(values[i + 1]!)}`,
      partial: !p.is_complete || !prev.is_complete,
    }
  })

  const nearest = (clientX: number, rect: DOMRect) => {
    const px = ((clientX - rect.left) / rect.width) * width
    let best = 0
    points.forEach((_, i) => {
      if (Math.abs(x(i) - px) < Math.abs(x(best) - px)) best = i
    })
    return best
  }

  const activePoint = active !== null ? points[active] : undefined
  const incomplete = points.filter((p) => !p.is_complete)

  return (
    <div className="chart" ref={wrapRef}>
      <svg
        className="chart-svg"
        viewBox={`0 0 ${width} ${HEIGHT}`}
        width="100%"
        height={HEIGHT}
        role="img"
        aria-label={`Portfolio value at ${points.length} statement dates, from ${formatMoney(points[0]!.value)} on ${formatDate(points[0]!.date)} to ${formatMoney(points.at(-1)!.value)} on ${formatDate(points.at(-1)!.date)}.`}
        onMouseMove={(e) => setActive(nearest(e.clientX, e.currentTarget.getBoundingClientRect()))}
        onMouseLeave={() => setActive(null)}
      >
        <g className="grid" aria-hidden="true">
          {ticks.map((t) => (
            <g key={t}>
              <line x1={PAD.left} x2={width - PAD.right} y1={y(t)} y2={y(t)} />
              <text x={PAD.left - 10} y={y(t)} dy="0.32em" textAnchor="end">
                {compactUsd(t)}
              </text>
            </g>
          ))}
          {points.map((p, i) =>
            showLabel(i) ? (
              <text
                key={p.date}
                x={x(i)}
                y={HEIGHT - 10}
                textAnchor={i === 0 ? 'start' : i === points.length - 1 ? 'end' : 'middle'}
                className="x-label"
              >
                {formatMonth(p.date)}
              </text>
            ) : null,
          )}
        </g>

        {activePoint && (
          <line
            className="crosshair"
            x1={x(active!)}
            x2={x(active!)}
            y1={PAD.top}
            y2={PAD.top + innerH}
            aria-hidden="true"
          />
        )}

        {segments.map((s) => (
          <path key={s.key} d={s.d} className={s.partial ? 'line partial' : 'line'} />
        ))}

        {points.map((p, i) => (
          <g
            key={p.date}
            className={`pt${p.is_complete ? '' : ' incomplete'}${active === i ? ' active' : ''}`}
            data-testid={`chart-point-${p.date}`}
            data-complete={String(p.is_complete)}
            data-value={p.value}
            tabIndex={0}
            role="button"
            aria-label={`${formatDate(p.date)}: ${formatMoney(p.value)}${p.is_complete ? '' : ' (incomplete)'}`}
            onFocus={() => setActive(i)}
            onBlur={() => setActive(null)}
          >
            <circle className="hit" cx={x(i)} cy={y(values[i]!)} r={16} />
            <circle className="mark" cx={x(i)} cy={y(values[i]!)} r={p.is_complete ? 4 : 5} />
          </g>
        ))}
      </svg>

      {activePoint && (
        <div
          className={`tooltip${x(active!) > width * 0.6 ? ' left' : ''}`}
          data-testid="chart-tooltip"
          role="status"
          style={{ left: `${(x(active!) / width) * 100}%`, top: `${y(values[active!]!) }px` }}
        >
          <p className="tt-date">{formatDate(activePoint.date)}</p>
          <p className="tt-total">{formatMoney(activePoint.value)}</p>
          <table>
            <tbody>
              {activePoint.accounts.map((a) => (
                <tr key={a.account_id}>
                  <th scope="row">{names.get(a.account_id) ?? `Account ${a.account_id}`}</th>
                  <td>{a.value === null ? 'missing' : formatMoney(a.value)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {gapNotes(activePoint, names).map((n) => (
            <p className="tt-note gap" key={n}>
              {n}
            </p>
          ))}
          {activePoint.has_llm_values && <p className="tt-note llm">Includes values read by the LLM fallback</p>}
          {activePoint.issue_ids.length > 0 && (
            <p className="tt-note flag">
              {activePoint.issue_ids.length} validation issue{activePoint.issue_ids.length === 1 ? '' : 's'} on this
              date’s holdings
            </p>
          )}
        </div>
      )}

      {incomplete.length > 0 && (
        <ul className="chart-gaps" data-testid="chart-gaps" aria-label="Dates with incomplete totals">
          {incomplete.map((p) => (
            <li key={p.date} data-testid={`chart-gap-${p.date}`}>
              <span className="gap-key" aria-hidden="true" />
              <span>
                <strong>{formatDate(p.date)}</strong> is incomplete. {gapNotes(p, names).join('. ')}.
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
