import { useEffect, useRef } from 'react'
import { api } from '../api/client'
import type { Account, ExtractionMethod, Transaction, TransactionFilters, TransactionType, ValidationIssue } from '../api/types'
import { useAsync } from '../hooks/useAsync'
import { useSource } from '../source'
import { IssueBadges, LlmBadge, Missing, NotApplicable } from './Markers'
import { Num } from './Num'
import { TYPE_LABELS } from './labels'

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
  const focused = focus?.kind === 'transaction' && focus.id === t.id
  useEffect(() => {
    if (focused) ref.current?.scrollIntoView?.({ block: 'center', behavior: 'smooth' })
  }, [focused])

  const flagged = t.issue_ids.length > 0
  const common = { kind: 'transaction' as const, id: t.id, method: t.extraction_method }
  const typeLabel = TYPE_LABELS[t.type].toLowerCase()
  const usd = t.currency === 'USD' ? undefined : t.currency
  return (
    <tr
      ref={ref}
      data-testid={`tx-row-${t.id}`}
      data-method={t.extraction_method}
      data-flagged={String(flagged)}
      data-focused={String(focused)}
      className={`${flagged ? 'flagged' : ''}${focused ? ' focused' : ''}`}
    >
      <td className="date">
        {t.date === null ? (
          <Missing testId={`tx-${t.id}-date`} reason="The statement row has no readable date" />
        ) : (
          <Num {...common} testId={`tx-${t.id}-date`} field="date" fieldLabel="Date" value={t.date} format="date" className="plain" />
        )}
      </td>
      <td>{TYPE_LABELS[t.type]}</td>
      <th scope="row" className="sec">
        {t.symbol && <span className="sym">{t.symbol}</span>}
        <span className="sec-name">{t.description}</span>
        <span className="acct-cell">{t.account_name}</span>
      </th>
      <td className="n">
        {t.quantity === null ? (
          <NotApplicable testId={`tx-${t.id}-quantity`} reason={`No quantity for a ${typeLabel}`} />
        ) : (
          <Num {...common} testId={`tx-${t.id}-quantity`} field="quantity" fieldLabel="Quantity" value={t.quantity} format="quantity" />
        )}
      </td>
      <td className="n">
        {t.price === null ? (
          <NotApplicable testId={`tx-${t.id}-price`} reason={`No price for a ${typeLabel}`} />
        ) : (
          <Num {...common} testId={`tx-${t.id}-price`} field="price" fieldLabel="Price" value={t.price} format="money" currency={t.currency} />
        )}
      </td>
      <td className="n">
        {t.fee === null ? (
          <NotApplicable testId={`tx-${t.id}-fee`} reason={`No fee on a ${typeLabel}`} />
        ) : (
          <Num {...common} testId={`tx-${t.id}-fee`} field="fee" fieldLabel="Fee" value={t.fee} format="money" currency={t.currency} />
        )}
      </td>
      <td className="n amount">
        <Num
          {...common}
          testId={`tx-${t.id}-amount`}
          field="amount"
          fieldLabel="Amount"
          value={t.amount}
          format="money"
          {...(usd ? { currency: usd } : {})}
        />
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
  const rows = res.data ?? []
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
                {a.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          <span>Type</span>
          <select
            data-testid="tx-filter-type"
            value={filters.type ?? ''}
            onChange={(e) => set('type', (e.target.value || undefined) as TransactionType | undefined)}
          >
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
          <input
            type="date"
            data-testid="tx-filter-start"
            value={filters.start ?? ''}
            onChange={(e) => set('start', e.target.value || undefined)}
          />
        </label>
        <label>
          <span>To</span>
          <input
            type="date"
            data-testid="tx-filter-end"
            value={filters.end ?? ''}
            onChange={(e) => set('end', e.target.value || undefined)}
          />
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
        <span data-testid="tx-count" data-count={res.data?.length ?? ''}>
          {res.data ? `${rows.length} transaction${rows.length === 1 ? '' : 's'}` : 'Loading transactions…'}
        </span>
        {(filters.start || filters.end) && (
          <span className="hint"> Rows without a date are hidden while a date range is set.</span>
        )}
      </p>

      {res.error && (
        <p className="panel-error" role="alert" data-testid="tx-error">
          Couldn’t load transactions: {res.error.message}
        </p>
      )}

      {res.data && rows.length === 0 && (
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
