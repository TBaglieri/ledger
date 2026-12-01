import { useEffect, useRef } from 'react'
import type { AccountHoldings, HoldingsResponse, Position, ValidationIssue } from '../api/types'
import { formatDate } from '../lib/format'
import { useSource } from '../source'
import { DerivedBadge, IssueBadges, LlmBadge, Missing } from './Markers'
import { Num } from './Num'
import { accountLabel, assetClassLabel } from './labels'

interface Props {
  data: HoldingsResponse
  issues: ValidationIssue[]
}

function PositionRow({ a, p, issues }: { a: AccountHoldings; p: Position; issues: Map<number, ValidationIssue> }) {
  const { focus } = useSource()
  const ref = useRef<HTMLTableRowElement>(null)
  const focused = focus !== null && p.refs.includes(focus)
  useEffect(() => {
    if (focused) ref.current?.scrollIntoView?.({ block: 'center', behavior: 'smooth' })
  }, [focused])

  const id = `pos-${a.account_id}-${p.symbol}`
  const subject = `${p.symbol} in ${accountLabel(a)} on ${formatDate(a.date)}`
  const methods = p.meta.extraction_methods
  const flagged = p.meta.issue_ids.length > 0
  const priceRefs = p.price_ref ? [p.price_ref] : p.refs
  const cur = p.currency ?? undefined
  return (
    <tr
      ref={ref}
      data-testid={id}
      data-refs={p.refs.join(' ')}
      data-derived={String(p.derived)}
      data-status={p.status}
      data-method={methods.includes('llm') ? 'llm' : 'rule'}
      data-flagged={String(flagged)}
      data-focused={String(focused)}
      className={`${flagged ? 'flagged' : ''}${focused ? ' focused' : ''}`}
    >
      <th scope="row" className="sec">
        <span className="sym">{p.symbol}</span>
      </th>
      <td className="cls">{assetClassLabel(p.asset_class)}</td>
      <td className="n">
        <Num
          testId={`${id}-quantity`}
          refs={p.refs}
          fieldLabel="Quantity"
          subject={subject}
          value={p.quantity}
          format="quantity"
          methods={methods}
          derived={p.derived}
          note={p.derived ? `Sum of the signed quantities of ${p.refs.length} transaction rows up to this date.` : undefined}
        />
      </td>
      <td className="n">
        {p.price === null ? (
          <Missing testId={`${id}-price`} reason="No trade price for this symbol on or before this date" />
        ) : (
          <Num
            testId={`${id}-price`}
            refs={priceRefs}
            fieldLabel="Price"
            subject={subject}
            value={p.price}
            format="money"
            currency={cur}
            methods={methods}
            derived={p.derived}
            note={p.derived && p.price_date ? `Last trade price, from the trade on ${formatDate(p.price_date)}.` : undefined}
          />
        )}
      </td>
      <td className="n">
        {p.value === null ? (
          <Missing testId={`${id}-value`} reason="Unpriced: left out of totals, never counted as zero" />
        ) : (
          <Num
            testId={`${id}-value`}
            refs={p.derived ? [...priceRefs, ...p.refs.filter((r) => !priceRefs.includes(r))] : p.refs}
            fieldLabel="Value"
            subject={subject}
            value={p.value}
            format="money"
            currency={cur}
            methods={methods}
            derived={p.derived}
            note={p.derived ? 'Derived quantity × last trade price, rounded to cents.' : undefined}
          />
        )}
      </td>
      <td className="marks">
        {p.derived && <DerivedBadge />}
        {methods.includes('llm') && <LlmBadge />}
        {p.status === 'unpriced' && <span className="unpriced-tag">unpriced</span>}
        <IssueBadges ids={p.meta.issue_ids} issues={issues} />
      </td>
    </tr>
  )
}

function AccountBlock({ a, issues }: { a: AccountHoldings; issues: Map<number, ValidationIssue> }) {
  const derived = a.kind === 'transaction_only'
  return (
    <tbody data-testid={`holdings-account-${a.account_id}`} data-status={a.status}>
      <tr className="group">
        <th scope="rowgroup" colSpan={6}>
          <span className="acct">{a.institution}</span> <span className="acct-no">{a.account_number}</span>
          {derived && <DerivedBadge title="No holdings or balances in this file: positions and cash are computed from its transactions" />}
          <span className="asof">
            {a.status === 'ok' ? `Valued on ${formatDate(a.date)}` : ''}
            {a.status === 'ok' && a.snapshot_as_of && a.snapshot_as_of !== a.date
              ? `, positions from the ${formatDate(a.snapshot_as_of)} snapshot`
              : ''}
          </span>
        </th>
      </tr>
      {a.status !== 'ok' ? (
        <tr className="status-row">
          <td colSpan={6} data-testid={`holdings-account-${a.account_id}-status`}>
            {a.date === null
              ? 'No statement coverage: this account has no statement period, so it has no values.'
              : a.status === 'out_of_coverage'
              ? `No data on ${formatDate(a.date)}. This account covers ${a.coverage_start ? formatDate(a.coverage_start) : '?'} to ${a.coverage_end ? formatDate(a.coverage_end) : '?'}.`
              : `No data yet on ${formatDate(a.date)}.`}
          </td>
        </tr>
      ) : (
        <>
          {a.positions.map((p) => (
            <PositionRow key={p.symbol} a={a} p={p} issues={issues} />
          ))}
          {a.cash.map((c) => {
            const id = `cash-${a.account_id}-${c.currency}`
            const flagged = c.meta.issue_ids.length > 0
            return (
              <tr key={id} data-testid={id} data-refs={c.refs.join(' ')} data-derived={String(c.derived)} data-flagged={String(flagged)} className={`cash-row${flagged ? ' flagged' : ''}`}>
                <th scope="row" className="sec">
                  <span className="sym">Cash</span>
                  <span className="sec-name">{c.derived ? 'running sum of transaction amounts' : `stated closing balance${c.as_of ? `, ${formatDate(c.as_of)}` : ''}`}</span>
                </th>
                <td className="cls">{c.currency}</td>
                <td className="n" />
                <td className="n" />
                <td className="n">
                  <Num
                    testId={`${id}-amount`}
                    refs={c.refs}
                    fieldLabel={`Cash (${c.currency})`}
                    subject={`${accountLabel(a)} on ${formatDate(a.date)}`}
                    value={c.amount}
                    format="money"
                    currency={c.currency}
                    methods={c.meta.extraction_methods}
                    derived={c.derived}
                    note={c.derived ? `Running sum of the amounts of ${c.refs.length} transaction rows in ${c.currency}.` : undefined}
                  />
                </td>
                <td className="marks">
                  {c.derived && <DerivedBadge />}
                  {c.meta.extraction_methods.includes('llm') && <LlmBadge />}
                  <IssueBadges ids={c.meta.issue_ids} issues={issues} />
                </td>
              </tr>
            )
          })}
          {a.totals.map((t) => (
            <tr key={`total-${t.currency}`} className="acct-total" data-testid={`acct-total-${a.account_id}-${t.currency}`}>
              <th scope="row" colSpan={4}>
                {t.total === null ? `Holdings value (excludes cash), ${t.currency}` : `Account value, ${t.currency}`}
                {!a.complete && t.total !== null ? ' (incomplete: unpriced positions left out)' : ''}
              </th>
              <td className="n sum">
                <Num
                  testId={`acct-total-${a.account_id}-${t.currency}-value`}
                  refs={t.refs}
                  fieldLabel={t.total === null ? 'Holdings value (excludes cash)' : 'Account value'}
                  subject={`${accountLabel(a)} on ${formatDate(a.date)}`}
                  value={t.total ?? t.securities_value}
                  format="money"
                  currency={t.currency}
                  methods={[]}
                  derived={derived}
                />
              </td>
              <td />
            </tr>
          ))}
          {a.excluded_undated.length > 0 && (
            <tr className="status-row">
              <td colSpan={6} data-testid={`holdings-account-${a.account_id}-undated`}>
                {a.excluded_undated.length} undated row{a.excluded_undated.length === 1 ? ' is' : 's are'} left out of these positions because {a.excluded_undated.length === 1 ? 'it' : 'they'} can’t be placed in time.
              </td>
            </tr>
          )}
        </>
      )}
    </tbody>
  )
}

export function HoldingsTable({ data, issues }: Props) {
  const issueMap = new Map(issues.map((i) => [i.id, i]))
  if (data.accounts.length === 0) {
    return (
      <p className="empty" data-testid="holdings-empty">
        No accounts loaded yet.
      </p>
    )
  }
  const unpriced = data.accounts.reduce((n, a) => n + a.unpriced.length, 0)
  return (
    <div className="table-wrap">
      <table className="ledger-table holdings" data-testid="holdings-table">
        <thead>
          <tr>
            <th scope="col">Holding</th>
            <th scope="col">Class</th>
            <th scope="col" className="n">Quantity</th>
            <th scope="col" className="n">Price</th>
            <th scope="col" className="n">Value</th>
            <th scope="col">Notes</th>
          </tr>
        </thead>
        {data.accounts.map((a) => (
          <AccountBlock key={a.account_id} a={a} issues={issueMap} />
        ))}
      </table>
      <p className={`completeness${unpriced ? ' incomplete' : ''}`} data-testid="holdings-completeness">
        {unpriced === 0
          ? 'Every position has a value.'
          : `${unpriced} position${unpriced === 1 ? ' has' : 's have'} no price and ${unpriced === 1 ? 'is' : 'are'} left out of the account values.`}
      </p>
    </div>
  )
}
