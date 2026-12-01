import { useCallback, useMemo, useState, type ReactNode } from 'react'
import { api } from './api/client'
import type { TransactionFilters, ValidationIssue } from './api/types'
import { ExposurePanel } from './components/ExposurePanel'
import { HoldingsTable } from './components/HoldingsTable'
import { IssuesPanel } from './components/IssuesPanel'
import { LatestValues } from './components/LatestValues'
import { DerivedBadge, LlmBadge, SeverityIcon } from './components/Markers'
import { SourcePanel } from './components/SourcePanel'
import { TransactionsTable } from './components/TransactionsTable'
import { ValueChart } from './components/ValueChart'
import { useAsync } from './hooks/useAsync'
import { SourceContext, type SourceTarget } from './source'

function Panel({ id, title, lede, children }: { id: string; title: string; lede?: string; children: ReactNode }) {
  return (
    <section className="panel" data-testid={`panel-${id}`} aria-labelledby={`h-${id}`} id={id}>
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
  /** null = latest (each account on its own latest date); otherwise a strict as-of date. */
  const [asOf, setAsOf] = useState<string | null>(null)
  const [draftDate, setDraftDate] = useState('')

  const accounts = useAsync('accounts', api.accounts)
  const holdings = useAsync(`holdings|${asOf ?? 'latest'}`, () => api.holdings(asOf ?? undefined))
  const series = useAsync('series', api.valueOverTime)
  const issues = useAsync('issues', api.issues)

  const [source, setSource] = useState<SourceTarget | null>(null)
  const [focus, setFocus] = useState<string | null>(null)
  const [txFilters, setTxFilters] = useState<TransactionFilters>({})

  const open = useCallback((t: SourceTarget) => setSource(t), [])
  const close = useCallback(() => setSource(null), [])
  const ctx = useMemo(() => ({ open, focus }), [open, focus])

  const jump = (issue: ValidationIssue) => {
    if (!issue.ref) {
      // File-level issue (e.g. llm_unavailable, D-30): show the section text it is about.
      const d = issue.details
      if (typeof d.raw_text !== 'string' || !issue.source_file) return
      setSource({
        refs: [],
        inline: [
          {
            ref: `issue:${issue.id}`,
            source_file: issue.source_file,
            page: issue.page ?? (typeof d.page === 'number' ? d.page : null),
            line_or_row: issue.line_or_row ?? (typeof d.line_or_row === 'number' ? d.line_or_row : null),
            raw_text: d.raw_text,
            method: issue.check === 'llm_unavailable' ? 'not_extracted' : 'rule',
          },
        ],
        fieldLabel: null,
        subject: `section flagged by issue #${issue.id}`,
        value: null,
        format: 'text',
      })
      return
    }
    if (issue.ref.startsWith('transaction:')) setTxFilters({})
    setFocus(issue.ref)
    setSource({ refs: [issue.ref], fieldLabel: null, subject: `${issue.ref.replace(':', ' #')}`, value: null, format: 'text' })
  }

  const issueList = issues.data ?? []
  const accountList = accounts.data ?? []
  const h = holdings.loading ? undefined : holdings.data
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
          <section className="summary" data-testid="portfolio-summary" aria-label="Account values">
            <form className="view-switch" aria-label="Which date to show" onSubmit={(e) => e.preventDefault()}>
              <label className="radio">
                <input type="radio" name="view" data-testid="view-latest" checked={asOf === null} onChange={() => setAsOf(null)} />
                <span>Latest per account</span>
              </label>
              <label className="radio">
                <input
                  type="radio"
                  name="view"
                  data-testid="view-asof"
                  checked={asOf !== null}
                  disabled={!draftDate}
                  onChange={() => draftDate && setAsOf(draftDate)}
                />
                <span>As of</span>
              </label>
              <input
                type="date"
                data-testid="view-date"
                aria-label="As-of date"
                value={asOf ?? draftDate}
                onChange={(e) => {
                  setDraftDate(e.target.value)
                  setAsOf(e.target.value || null)
                }}
              />
            </form>

            {holdings.error && <Failed testId="portfolio-error" what="account values" error={holdings.error} />}
            {!h && !holdings.error && <Loading testId="portfolio-loading" what="account values" />}
            {h && <LatestValues data={h} accounts={accountList} />}

            <div className="summary-foot">
              {issueList.length > 0 && (
                <p className="issue-callout">
                  <a href="#issues" data-testid="portfolio-issue-count">
                    <SeverityIcon severity={errorCount > 0 ? 'error' : 'warning'} />
                    {issueList.length} validation issue{issueList.length === 1 ? '' : 's'} to review
                  </a>
                </p>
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
                    <DerivedBadge />
                  </dt>
                  <dd>Computed from transactions, not stated in the file</dd>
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
                  <dd>Not in the source or unpriced. Never treated as zero</dd>
                </div>
              </dl>
            </div>
          </section>

          <div className="split">
            <Panel
              id="value-chart"
              title="Value over time"
              lede="One line per account, at each statement date (or month-end for exchange exports). Hollow points and dashed lines are incomplete."
            >
              {series.error && <Failed testId="chart-error" what="the value history" error={series.error} />}
              {!series.data && !series.error && <Loading testId="chart-loading" what="the value history" />}
              {series.data && <ValueChart series={series.data.series} accountIds={accountList.map((a) => a.id)} />}
            </Panel>
            <Panel id="exposure" title="Exposure" lede="Where the known value sits, per currency.">
              <ExposurePanel date={asOf} />
            </Panel>
          </div>

          <Panel
            id="holdings"
            title="Holdings"
            lede={asOf ? 'Positions and cash for each account on the chosen date.' : 'Positions and cash for each account on its own latest date.'}
          >
            {holdings.error && <Failed testId="holdings-error" what="holdings" error={holdings.error} />}
            {!h && !holdings.error && <Loading testId="holdings-loading" what="holdings" />}
            {h && <HoldingsTable data={h} issues={issueList} />}
          </Panel>

          <Panel id="issues" title="Validation issues" lede="Checks that failed on the parsed data. Open one to see its source line.">
            {issues.error && <Failed testId="issues-error" what="validation issues" error={issues.error} />}
            {!issues.data && !issues.error && <Loading testId="issues-loading" what="validation issues" />}
            {issues.data && <IssuesPanel issues={issueList} onJump={jump} />}
          </Panel>

          <Panel id="transactions" title="Transactions" lede="Every parsed row, oldest first. Rows without a valid date are listed last.">
            <TransactionsTable accounts={accountList} issues={issueList} filters={txFilters} setFilters={setTxFilters} />
          </Panel>
        </main>

        {source && <SourcePanel target={source} issues={issueList} onClose={close} />}
      </div>
    </SourceContext.Provider>
  )
}
