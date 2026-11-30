import { useCallback, useMemo, useState } from 'react'
import { api } from './api/client'
import type { TransactionFilters, ValidationIssue } from './api/types'
import { ExposurePanel } from './components/ExposurePanel'
import { HoldingsTable } from './components/HoldingsTable'
import { IssuesPanel } from './components/IssuesPanel'
import { LlmBadge, SeverityIcon } from './components/Markers'
import { SourcePanel } from './components/SourcePanel'
import { TransactionsTable } from './components/TransactionsTable'
import { ValueChart } from './components/ValueChart'
import { useAsync } from './hooks/useAsync'
import { formatDate, formatMoney } from './lib/format'
import { SourceContext, type RecordRef, type SourceTarget } from './source'

function Panel({
  id,
  title,
  lede,
  children,
  className,
}: {
  id: string
  title: string
  lede?: string
  children: React.ReactNode
  className?: string
}) {
  return (
    <section className={`panel${className ? ` ${className}` : ''}`} data-testid={`panel-${id}`} aria-labelledby={`h-${id}`} id={id}>
      <header className="panel-head">
        <h2 id={`h-${id}`}>{title}</h2>
        {lede && <p className="lede">{lede}</p>}
      </header>
      {children}
    </section>
  )
}

function Loading({ testId, what }: { testId: string; what: string }) {
  return (
    <p className="loading" data-testid={testId}>
      Loading {what}…
    </p>
  )
}

function Failed({ testId, what, error }: { testId: string; what: string; error: Error }) {
  return (
    <p className="panel-error" data-testid={testId} role="alert">
      Couldn’t load {what} ({error.message}). Check that the API is running on port 8000, then reload.
    </p>
  )
}

export default function App() {
  const accounts = useAsync('accounts', api.accounts)
  const holdings = useAsync('holdings', () => api.holdings())
  const series = useAsync('series', api.valueOverTime)
  const issues = useAsync('issues', api.issues)

  const [source, setSource] = useState<SourceTarget | null>(null)
  const [focus, setFocus] = useState<RecordRef | null>(null)
  const [txFilters, setTxFilters] = useState<TransactionFilters>({})

  const open = useCallback((t: SourceTarget) => setSource(t), [])
  const close = useCallback(() => setSource(null), [])
  const ctx = useMemo(() => ({ open, focus }), [open, focus])

  const jump = (issue: ValidationIssue) => {
    if (issue.record_kind === 'transaction') setTxFilters({})
    setFocus({ kind: issue.record_kind, id: issue.record_id })
    setSource({ kind: issue.record_kind, id: issue.record_id, field: null, fieldLabel: null, value: null, format: 'text' })
  }

  const issueList = issues.data ?? []
  const accountList = accounts.data ?? []
  const h = holdings.data
  const errorCount = issueList.filter((i) => i.severity === 'error').length

  return (
    <SourceContext.Provider value={ctx}>
      <div className={`app${source ? ' has-source' : ''}`}>
        <a className="skip" href="#transactions">
          Skip to transactions
        </a>
        <header className="masthead">
          <p className="wordmark">
            <svg viewBox="0 0 16 16" aria-hidden="true">
              <path d="M3.5 8.6 6.4 11.5 12.5 4.5" />
            </svg>
            Ledger
          </p>
          <p className="tagline">Every number links back to the statement line it came from.</p>
        </header>

        <main className="sheet">
          <section className="summary" data-testid="portfolio-summary" aria-label="Portfolio summary">
            {holdings.error && <Failed testId="portfolio-error" what="the portfolio" error={holdings.error} />}
            {!h && !holdings.error && <Loading testId="portfolio-loading" what="the portfolio" />}
            {h && (
              <>
                <p className="as-of">
                  Portfolio value on <span data-testid="portfolio-as-of">{formatDate(h.as_of)}</span>
                </p>
                <p className="total" data-testid="portfolio-total" data-value={h.total_value ?? ''}>
                  {h.total_value === null ? 'No holdings' : formatMoney(h.total_value)}
                </p>
                <p className={`completeness${h.is_complete ? '' : ' incomplete'}`} data-testid="portfolio-completeness">
                  {h.is_complete
                    ? `Complete: every holding across ${accountList.length} accounts has a market value.`
                    : `Incomplete: ${h.missing_value_count} holding${h.missing_value_count === 1 ? ' has' : 's have'} no market value and ${h.missing_value_count === 1 ? 'is' : 'are'} left out of this total.`}
                </p>
                {issueList.length > 0 && (
                  <p className="issue-callout">
                    <a href="#issues" data-testid="portfolio-issue-count">
                      <SeverityIcon severity={errorCount > 0 ? 'error' : 'warning'} />
                      {issueList.length} validation issue{issueList.length === 1 ? '' : 's'} need review
                    </a>
                  </p>
                )}
              </>
            )}
            <dl className="key" aria-label="How to read the marks">
              <div>
                <dt>
                  <span className="num-sample">1,234.56</span>
                </dt>
                <dd>Click any number to see its file, page, line and raw text</dd>
              </div>
              <div>
                <dt>
                  <LlmBadge />
                </dt>
                <dd>Read by the LLM fallback, so check it against the source</dd>
              </div>
              <div>
                <dt>
                  <span className="flag-sample" aria-hidden="true" />
                </dt>
                <dd>Row has a validation issue</dd>
              </div>
              <div>
                <dt>
                  <span className="missing">missing</span>
                </dt>
                <dd>Value not in the source. It is never treated as zero</dd>
              </div>
            </dl>
          </section>

          <div className="split">
            <Panel
              id="value-chart"
              title="Value over time"
              lede="Total market value at each statement date. Hollow points and dashed lines mark dates where something is missing."
            >
              {series.error && <Failed testId="chart-error" what="the value history" error={series.error} />}
              {!series.data && !series.error && <Loading testId="chart-loading" what="the value history" />}
              {series.data && <ValueChart points={series.data.points} accounts={accountList} />}
            </Panel>
            <Panel id="exposure" title="Exposure" lede="Where the known value sits.">
              <ExposurePanel />
            </Panel>
          </div>

          <Panel id="holdings" title="Holdings" lede="Positions from each account’s latest statement.">
            {holdings.error && <Failed testId="holdings-error" what="holdings" error={holdings.error} />}
            {!h && !holdings.error && <Loading testId="holdings-loading" what="holdings" />}
            {h && <HoldingsTable data={h} issues={issueList} />}
          </Panel>

          <Panel id="issues" title="Validation issues" lede="Checks that failed on the parsed data. Open one to see the row and its source.">
            {issues.error && <Failed testId="issues-error" what="validation issues" error={issues.error} />}
            {!issues.data && !issues.error && <Loading testId="issues-loading" what="validation issues" />}
            {issues.data && <IssuesPanel issues={issueList} accounts={accountList} onJump={jump} />}
          </Panel>

          <Panel id="transactions" title="Transactions" lede="Every parsed row, oldest first. Rows without a readable date are listed last.">
            <TransactionsTable accounts={accountList} issues={issueList} filters={txFilters} setFilters={setTxFilters} />
          </Panel>
        </main>

        {source && <SourcePanel target={source} issues={issueList} onClose={close} />}
      </div>
    </SourceContext.Provider>
  )
}
