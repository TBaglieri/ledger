import { useEffect, useRef } from 'react'
import { api } from '../api/client'
import type { Account, ExtractionMethod, Transaction, TransactionFilters, ValidationIssue } from '../api/types'
import { useAsync } from '../hooks/useAsync'
import { formatMoney } from '../lib/format'
import { useSource } from '../source'
import { IssueBadges, LlmBadge, Missing, NotApplicable } from './Markers'
import { Num } from './Num'
import { TYPE_LABELS, accountLabel, typeLabel } from './labels'

interface Props {
  accounts: Account[]
  issues: ValidationIssue[]
  /** Owned by the parent so that jumping to a row from the issues panel can clear them. */
  filters: TransactionFilters
  setFilters: (update: (f: TransactionFilters) => TransactionFilters) => void
}

function TxRow({ t, issues }: { t: Transaction; issues: Map<number, ValidationIssue> }) {
  const { focus } = useSource()
  const ref = useRef<HTMLTableRowElement>(null)
  const focused = focus === t.ref
  useEffect(() => {
    if (focused) ref.current?.scrollIntoView?.({ block: 'center', behavior: 'smooth' })
  }, [focused])

  const flagged = t.issue_ids.length > 0
  const common = { refs: [t.ref], subject: `transaction #${t.id}`, methods: [t.extraction_method] }
  const kind = typeLabel(t.type).toLowerCase()
  const cur = t.currency === 'USD' ? undefined : t.currency
  return (
    <tr
      ref={ref}
      data-testid={`tx-row-${t.id}`}
      data-ref={t.ref}
      data-source-file={t.source_file}
      data-page={t.page ?? ''}
      data-line={t.line_or_row}
      data-method={t.extraction_method}
      data-flagged={String(flagged)}
      data-focused={String(focused)}
      className={`${flagged ? 'flagged' : ''}${focused ? ' focused' : ''}`}
    >
      <td className="date">
        {t.date === null ? (
          <>
            <Missing testId={`tx-${t.id}-date`} reason={t.date_raw ? `Printed as “${t.date_raw}”, which is not a valid date` : 'The date cell is empty in the source'} />
            {t.date_raw && (
              <span className="date-raw" data-testid={`tx-${t.id}-date-raw`}>
                printed “{t.date_raw}”
              </span>
            )}
          </>
        ) : (
          <Num {...common} testId={`tx-${t.id}-date`} fieldLabel="Date" value={t.date} format="date" className="plain" />
        )}
      </td>
      <td>{typeLabel(t.type)}</td>
      <th scope="row" className="sec">
        {t.symbol && <span className="sym">{t.symbol}</span>}
        <span className="sec-name">{t.description ?? ''}</span>
        <span className="acct-cell">{accountLabel(t)}</span>
      </th>
      <td className="n">
        {t.quantity === null ? (
          <NotApplicable testId={`tx-${t.id}-quantity`} reason={`No quantity on a ${kind}`} />
        ) : (
          <Num {...common} testId={`tx-${t.id}-quantity`} fieldLabel="Quantity" value={t.quantity} format="quantity" />
        )}
      </td>
      <td className="n">
        {t.price === null ? (
          <NotApplicable testId={`tx-${t.id}-price`} reason={`No price on a ${kind}`} />
        ) : (
          <Num {...common} testId={`tx-${t.id}-price`} fieldLabel="Price" value={t.price} format="money" currency={t.currency} />
        )}
      </td>
      <td className="n">
        {t.fee === null ? (
          <NotApplicable testId={`tx-${t.id}-fee`} reason={`No fee on this ${kind}`} />
        ) : (
          <Num {...common} testId={`tx-${t.id}-fee`} fieldLabel="Fee" value={t.fee} format="money" currency={t.fee_currency ?? t.currency} />
        )}
      </td>
      <td className="n amount">
        {t.amount === null ? (
          <Missing testId={`tx-${t.id}-amount`} reason="No amount in the source" />
        ) : (
          <Num {...common} testId={`tx-${t.id}-amount`} fieldLabel="Amount" value={t.amount} format="money" currency={cur} />
        )}
      </td>
      <td className="marks">
        {t.extraction_method === 'llm' && <LlmBadge />}
        <IssueBadges ids={t.issue_ids} issues={issues} />
      </td>
    </tr>
  )
}

export function TransactionsTable({ accounts, issues, filters, setFilters }: Props) {
  const key = JSON.stringify(filters)
  const res = useAsync(key, () => api.transactions(filters))
  const body = res.data
  const rows = body?.transactions ?? []
  const issueMap = new Map(issues.map((i) => [i.id, i]))

  const set = <K extends keyof TransactionFilters>(k: K, v: TransactionFilters[K] | undefined) =>
    setFilters((f) => {
      const next = { ...f }
      if (v === undefined) delete next[k]
      else next[k] = v
      return next
    })

  const active = Object.keys(filters).length > 0

  return (
    <div className="transactions">
      <form className="filters" onSubmit={(e) => e.preventDefault()} aria-label="Filter transactions">
        <label>
          <span>Account</span>
          <select
            data-testid="tx-filter-account"
            value={filters.account_id ?? ''}
            onChange={(e) => set('account_id', e.target.value ? Number(e.target.value) : undefined)}
          >
            <option value="">All accounts</option>
            {accounts.map((a) => (
              <option key={a.id} value={a.id}>
                {accountLabel(a)}
              </option>
            ))}
          </select>
        </label>
        <label>
          <span>Type</span>
          <select data-testid="tx-filter-type" value={filters.type ?? ''} onChange={(e) => set('type', e.target.value || undefined)}>
            <option value="">All types</option>
            {Object.entries(TYPE_LABELS).map(([v, l]) => (
              <option key={v} value={v}>
                {l}
              </option>
            ))}
          </select>
        </label>
        <label>
          <span>From</span>
          <input type="date" data-testid="tx-filter-start" value={filters.start ?? ''} onChange={(e) => set('start', e.target.value || undefined)} />
        </label>
        <label>
          <span>To</span>
          <input type="date" data-testid="tx-filter-end" value={filters.end ?? ''} onChange={(e) => set('end', e.target.value || undefined)} />
        </label>
        <label>
          <span>Read by</span>
          <select
            data-testid="tx-filter-method"
            value={filters.method ?? ''}
            onChange={(e) => set('method', (e.target.value || undefined) as ExtractionMethod | undefined)}
          >
            <option value="">Rule or LLM</option>
            <option value="rule">Rule-based parser</option>
            <option value="llm">LLM fallback</option>
          </select>
        </label>
        <label className="check">
          <input
            type="checkbox"
            data-testid="tx-filter-flagged"
            checked={filters.flagged === true}
            onChange={(e) => set('flagged', e.target.checked ? true : undefined)}
          />
          <span>Only rows with issues</span>
        </label>
        {active && (
          <button type="button" className="link" data-testid="tx-filter-clear" onClick={() => setFilters(() => ({}))}>
            Clear filters
          </button>
        )}
      </form>

      <p className="tx-meta" aria-live="polite">
        <span data-testid="tx-count" data-count={body?.count ?? ''}>
          {body ? `${body.count} transaction${body.count === 1 ? '' : 's'}.` : res.error ? '' : 'Loading transactions…'}
        </span>
        {body && body.returned < body.count && <span className="hint"> Showing the first {body.returned}.</span>}
        {body && body.undated_excluded > 0 && (
          <span className="hint" data-testid="tx-undated-excluded">
            {' '}
            {body.undated_excluded} row{body.undated_excluded === 1 ? ' has' : 's have'} no valid date and {body.undated_excluded === 1 ? 'is' : 'are'} hidden while a date range is set.
          </span>
        )}
        {body?.totals_by_currency && body.totals_by_currency.length > 0 && (
          <span className="tx-totals" data-testid="tx-totals">
            {' '}
            Net amount:{' '}
            {body.totals_by_currency
              .filter((x) => x.currency !== null && x.amount_sum !== null)
              .map((x) => (
                <span key={x.currency} data-testid={`tx-total-${x.currency}`} data-value={x.amount_sum ?? ''}>
                  {formatMoney(x.amount_sum!, x.currency!)}
                </span>
              ))}
          </span>
        )}
      </p>

      {res.error && (
        <p className="panel-error" role="alert" data-testid="tx-error">
          Couldn’t load transactions: {res.error.message}
        </p>
      )}

      {body && rows.length === 0 && (
        <p className="empty" data-testid="tx-empty">
          No transactions match these filters.
        </p>
      )}

      {rows.length > 0 && (
        <div className="table-wrap">
          <table className={`ledger-table tx${res.loading ? ' stale' : ''}`} data-testid="tx-table" aria-busy={res.loading}>
            <thead>
              <tr>
                <th scope="col">Date</th>
                <th scope="col">Type</th>
                <th scope="col">Description and account</th>
                <th scope="col" className="n">Quantity</th>
                <th scope="col" className="n">Price</th>
                <th scope="col" className="n">Fee</th>
                <th scope="col" className="n">Amount</th>
                <th scope="col">Notes</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((t) => (
                <TxRow key={t.id} t={t} issues={issueMap} />
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
