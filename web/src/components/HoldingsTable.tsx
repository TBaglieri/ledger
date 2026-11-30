import { useEffect, useRef } from 'react'
import type { Holding, HoldingsResponse, ValidationIssue } from '../api/types'
import { formatDate, formatMoney } from '../lib/format'
import { useSource } from '../source'
import { IssueBadges, LlmBadge, Missing } from './Markers'
import { Num } from './Num'
import { ASSET_CLASS_LABELS } from './labels'

interface Props {
  data: HoldingsResponse
  issues: ValidationIssue[]
}

function sortKey(h: Holding): [number, number] {
  // Cash last; otherwise largest market value first; unknown values after known ones.
  const cash = h.asset_class === 'cash' ? 1 : 0
  const mv = h.market_value === null ? Number.NEGATIVE_INFINITY : Number(h.market_value)
  return [cash, -mv]
}

function HoldingRow({ h, issues }: { h: Holding; issues: Map<number, ValidationIssue> }) {
  const { focus } = useSource()
  const ref = useRef<HTMLTableRowElement>(null)
  const focused = focus?.kind === 'holding' && focus.id === h.id
  useEffect(() => {
    if (focused) ref.current?.scrollIntoView?.({ block: 'center', behavior: 'smooth' })
  }, [focused])
  const flagged = h.issue_ids.length > 0
  const common = { kind: 'holding' as const, id: h.id, method: h.extraction_method }
  return (
    <tr
      ref={ref}
      data-testid={`holding-row-${h.id}`}
      data-method={h.extraction_method}
      data-flagged={String(flagged)}
      data-focused={String(focused)}
      className={`${flagged ? 'flagged' : ''}${focused ? ' focused' : ''}`}
    >
      <th scope="row" className="sec">
        <span className="sym">{h.symbol}</span>
        <span className="sec-name">{h.security_name}</span>
      </th>
      <td className="cls">{ASSET_CLASS_LABELS[h.asset_class] ?? h.asset_class}</td>
      <td className="n">
        <Num {...common} testId={`holding-${h.id}-quantity`} field="quantity" fieldLabel="Quantity" value={h.quantity} format="quantity" />
      </td>
      <td className="n">
        {h.price === null ? (
          <Missing testId={`holding-${h.id}-price`} reason="The statement shows no price for this position" />
        ) : (
          <Num {...common} testId={`holding-${h.id}-price`} field="price" fieldLabel="Price" value={h.price} format="money" currency={h.currency} />
        )}
      </td>
      <td className="n">
        {h.market_value === null ? (
          <Missing testId={`holding-${h.id}-market_value`} reason="No market value: left out of totals, not counted as zero" />
        ) : (
          <Num {...common} testId={`holding-${h.id}-market_value`} field="market_value" fieldLabel="Market value" value={h.market_value} format="money" currency={h.currency} />
        )}
      </td>
      <td className="marks">
        {h.extraction_method === 'llm' && <LlmBadge />}
        <IssueBadges ids={h.issue_ids} issues={issues} />
      </td>
    </tr>
  )
}

export function HoldingsTable({ data, issues }: Props) {
  const issueMap = new Map(issues.map((i) => [i.id, i]))
  const byAccount = new Map<number, Holding[]>()
  for (const h of data.holdings) {
    const rows = byAccount.get(h.account_id) ?? []
    rows.push(h)
    byAccount.set(h.account_id, rows)
  }

  if (data.holdings.length === 0) {
    return (
      <p className="empty" data-testid="holdings-empty">
        No holdings on or before {formatDate(data.as_of)}.
      </p>
    )
  }

  return (
    <div className="table-wrap">
      <table className="ledger-table holdings" data-testid="holdings-table">
        <thead>
          <tr>
            <th scope="col">Holding</th>
            <th scope="col">Class</th>
            <th scope="col" className="n">Quantity</th>
            <th scope="col" className="n">Price</th>
            <th scope="col" className="n">Market value</th>
            <th scope="col">Notes</th>
          </tr>
        </thead>
        {[...byAccount.entries()].map(([accountId, rows]) => {
          const first = rows[0]!
          const sorted = [...rows].sort((a, b) => {
            const [ac, av] = sortKey(a)
            const [bc, bv] = sortKey(b)
            return ac - bc || av - bv
          })
          return (
            <tbody key={accountId} data-testid={`holdings-account-${accountId}`}>
              <tr className="group">
                <th scope="rowgroup" colSpan={6}>
                  <span className="acct">{first.account_name}</span>
                  <span className="asof">Statement of {formatDate(first.as_of)}</span>
                </th>
              </tr>
              {sorted.map((h) => (
                <HoldingRow key={h.id} h={h} issues={issueMap} />
              ))}
            </tbody>
          )
        })}
        <tfoot>
          <tr>
            <th scope="row" colSpan={4}>
              Total of known values
            </th>
            <td className="n sum" data-testid="holdings-total" data-value={data.total_value ?? ''}>
              {data.total_value === null ? '–' : formatMoney(data.total_value)}
            </td>
            <td />
          </tr>
        </tfoot>
      </table>
      <p className={`completeness${data.is_complete ? '' : ' incomplete'}`} data-testid="holdings-completeness">
        {data.is_complete
          ? 'Every holding has a market value.'
          : `${data.missing_value_count} holding${data.missing_value_count === 1 ? ' has' : 's have'} no market value, so the total leaves ${data.missing_value_count === 1 ? 'it' : 'them'} out.`}
      </p>
    </div>
  )
}
