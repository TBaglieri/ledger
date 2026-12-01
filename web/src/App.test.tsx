import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it } from 'vitest'
import { calledUrls, data, mockFetch, route } from './test/mockApi'
import App from './App'

const txs = data.transactions.transactions
const prov = (ref: string) => data.provenance[ref]!.provenance

describe('App', () => {
  let spy: ReturnType<typeof mockFetch>
  beforeEach(() => {
    spy = mockFetch()
  })

  it('renders every panel with API data', async () => {
    render(<App />)
    for (const id of ['panel-value-chart', 'panel-holdings', 'panel-exposure', 'panel-issues', 'panel-transactions']) {
      expect(screen.getByTestId(id)).toBeInTheDocument()
    }
    expect(await screen.findByTestId(`tx-row-${txs[0]!.id}`)).toBeInTheDocument()
    expect(await screen.findByTestId('holdings-table')).toBeInTheDocument()
  })

  it('header lists each account at its own latest date, with no cross-date total', async () => {
    render(<App />)
    for (const a of data.holdings_latest.accounts) {
      for (const t of a.totals) {
        const row = await screen.findByTestId(`latest-row-${a.account_id}-${t.currency}`)
        expect(within(row).getByTestId(`account-date-${a.account_id}-${t.currency}`)).toHaveTextContent(String(Number(a.date!.slice(8))))
      }
    }
    expect(screen.queryByTestId(/^asof-total-/)).toBeNull()
    expect(screen.getByTestId('portfolio-mode')).toHaveTextContent(/no combined total/i)
  })

  it('shows each account’s coverage window', async () => {
    render(<App />)
    const strip = await screen.findByTestId('coverage-strip')
    for (const a of data.accounts) {
      const row = within(strip).getByTestId(`coverage-${a.id}`)
      expect(row).toHaveAttribute('data-start', a.coverage_start!)
      expect(row).toHaveAttribute('data-end', a.coverage_end!)
    }
  })

  it('as-of view: per-currency totals over the accounts with data, labelled N of M', async () => {
    render(<App />)
    await screen.findByTestId('coverage-strip')
    fireEvent.change(screen.getByTestId('view-date'), { target: { value: data.as_of } })
    const body = data.holdings_as_of
    expect(await screen.findByTestId('asof-coverage-note')).toHaveTextContent(
      `${body.accounts_with_data} of ${body.account_count} accounts have data`,
    )
    for (const t of body.totals) expect(screen.getByTestId(`asof-total-${t.currency}`)).toHaveAttribute('data-value', t.total)
    expect(calledUrls(spy).some((u) => u.includes(`/api/holdings?date=${data.as_of}`))).toBe(true)
    await userEvent.click(screen.getByTestId('view-latest'))
    await waitFor(() => expect(screen.queryByTestId('asof-coverage-note')).toBeNull())
  })

  it('shows an error message when the API is down', async () => {
    spy.mockImplementation(async () => new Response('', { status: 502, statusText: 'Bad Gateway' }))
    render(<App />)
    expect(await screen.findByTestId('portfolio-error')).toHaveTextContent(/502/)
  })
})

describe('Transactions and source panel', () => {
  let spy: ReturnType<typeof mockFetch>
  beforeEach(() => {
    spy = mockFetch()
  })

  it('lists every transaction with its source location on the row', async () => {
    render(<App />)
    const t = txs[0]!
    const row = await screen.findByTestId(`tx-row-${t.id}`)
    expect(row).toHaveAttribute('data-source-file', t.source_file)
    expect(row).toHaveAttribute('data-line', String(t.line_or_row))
    expect(screen.getByTestId('tx-count')).toHaveTextContent(`${txs.length} transactions`)
  })

  it('shows missing and invalid dates as missing, with the printed text', async () => {
    render(<App />)
    for (const t of txs.filter((x) => x.date === null)) {
      expect(await screen.findByTestId(`tx-${t.id}-date`)).toHaveAttribute('data-missing', 'true')
      expect(screen.getByTestId(`tx-row-${t.id}`)).toHaveAttribute('data-flagged', 'true')
      if (t.date_raw) expect(screen.getByTestId(`tx-${t.id}-date-raw`)).toHaveTextContent(t.date_raw)
    }
  })

  it('opens the source of a clicked amount', async () => {
    render(<App />)
    const t = txs.find((x) => x.source_file.endsWith('.pdf') && x.type === 'buy')!
    const p = prov(t.ref)
    await userEvent.click(await screen.findByTestId(`tx-${t.id}-amount`))
    const panel = await screen.findByTestId('source-panel')
    await waitFor(() => expect(within(panel).getByTestId('source-file')).toHaveTextContent(p.source_file))
    expect(within(panel).getByTestId('source-page')).toHaveAttribute('data-page', String(p.page))
    expect(within(panel).getByTestId('source-line')).toHaveTextContent(String(p.line_or_row))
    expect(within(panel).getByTestId('source-method')).toHaveAttribute('data-method', 'rule')
    expect(within(panel).getByTestId('source-raw-text').textContent).toBe(p.raw_text)
    expect(within(panel).getByTestId('source-field')).toHaveTextContent(/amount/i)
  })

  it('shows CSV sources without a page', async () => {
    render(<App />)
    const t = txs.find((x) => x.source_file.endsWith('.csv') && x.quantity !== null)!
    await userEvent.click(await screen.findByTestId(`tx-${t.id}-quantity`))
    const panel = await screen.findByTestId('source-panel')
    await waitFor(() => expect(within(panel).getByTestId('source-page')).toHaveTextContent(/no pages/i))
  })

  it('a derived quantity shows every transaction it was summed from', async () => {
    render(<App />)
    const a = data.holdings_latest.accounts.find((x) => x.kind === 'transaction_only')!
    const p = a.positions.find((x) => x.refs.length > 1)!
    await userEvent.click(await screen.findByTestId(`pos-${a.account_id}-${p.symbol}-quantity`))
    const panel = await screen.findByTestId('source-panel')
    await waitFor(() => expect(within(panel).getAllByTestId('source-item')).toHaveLength(p.refs.length))
    expect(within(panel).getByTestId('source-note')).toHaveTextContent(/Sum of the signed quantities/)
  })

  it('marks LLM-extracted values and warns in the source panel', async () => {
    const t = txs[0]!
    const llmTx = { ...t, extraction_method: 'llm' as const }
    const llmProv = { ...data.provenance[t.ref]!, provenance: { ...prov(t.ref), extraction_method: 'llm' as const, llm_model: 'claude-sonnet-5-5' } }
    spy.mockImplementation(async (input: RequestInfo | URL) => {
      const url = String(input)
      if (url.startsWith('/api/transactions')) {
        return new Response(JSON.stringify({ ...data.transactions, transactions: [llmTx, ...txs.slice(1)] }))
      }
      if (url.startsWith('/api/provenance') && url.includes(encodeURIComponent(t.ref))) {
        return new Response(JSON.stringify([llmProv]))
      }
      return route(url)
    })
    render(<App />)
    const row = await screen.findByTestId(`tx-row-${t.id}`)
    expect(row).toHaveAttribute('data-method', 'llm')
    expect(within(row).getByTestId('llm-badge')).toBeInTheDocument()
    await userEvent.click(screen.getByTestId(`tx-${t.id}-amount`))
    const panel = await screen.findByTestId('source-panel')
    await waitFor(() => expect(within(panel).getByTestId('source-method')).toHaveAttribute('data-method', 'llm'))
    expect(within(panel).getByTestId('source-llm-warning')).toBeInTheDocument()
  })

  it('closes the source panel with the close button and Escape', async () => {
    render(<App />)
    const t = txs[0]!
    await userEvent.click(await screen.findByTestId(`tx-${t.id}-amount`))
    await userEvent.click(await screen.findByTestId('source-close'))
    expect(screen.queryByTestId('source-panel')).not.toBeInTheDocument()
    await userEvent.click(screen.getByTestId(`tx-${t.id}-amount`))
    await screen.findByTestId('source-panel')
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(screen.queryByTestId('source-panel')).not.toBeInTheDocument()
  })

  it('filters to flagged transactions through the API', async () => {
    render(<App />)
    await screen.findByTestId(`tx-row-${txs[0]!.id}`)
    await userEvent.click(screen.getByTestId('tx-filter-flagged'))
    const flagged = txs.filter((t) => t.issue_ids.length > 0)
    await waitFor(() => expect(screen.getByTestId('tx-count')).toHaveTextContent(`${flagged.length} transactions`))
    expect(calledUrls(spy).some((u) => u.includes('flagged=true'))).toBe(true)
  })

  it('filters by account', async () => {
    render(<App />)
    await screen.findByTestId(`tx-row-${txs[0]!.id}`)
    await userEvent.selectOptions(screen.getByTestId('tx-filter-account'), '4')
    const acct = txs.filter((t) => t.account_id === 4)
    await waitFor(() => expect(screen.getByTestId('tx-count')).toHaveTextContent(`${acct.length} transactions`))
  })
})

describe('Validation issues panel', () => {
  beforeEach(() => {
    mockFetch()
  })

  it('lists every issue with severity and check', async () => {
    render(<App />)
    for (const issue of data.issues) {
      const row = await screen.findByTestId(`issue-row-${issue.id}`)
      expect(row).toHaveAttribute('data-severity', issue.severity)
      expect(row).toHaveAttribute('data-check', issue.check)
      expect(row).toHaveTextContent(issue.message)
    }
    const errors = data.issues.filter((i) => i.severity === 'error').length
    expect(screen.getByTestId('issues-summary')).toHaveTextContent(`${errors} errors`)
  })

  it('jumps from an issue to the affected transaction and its source', async () => {
    render(<App />)
    const issue = data.issues.find((i) => i.ref?.startsWith('transaction:'))!
    await userEvent.click(await screen.findByTestId(`issue-link-${issue.id}`))
    const panel = await screen.findByTestId('source-panel')
    await waitFor(() => expect(within(panel).getByTestId('source-file')).toHaveTextContent(prov(issue.ref!).source_file))
    const id = issue.ref!.split(':')[1]
    expect(screen.getByTestId(`tx-row-${id}`)).toHaveAttribute('data-focused', 'true')
  })

  it('a reconciliation issue opens the closing-balance line', async () => {
    render(<App />)
    const issue = data.issues.find((i) => i.check === 'reconciliation')!
    expect(issue.ref).toMatch(/^provenance:/)
    await userEvent.click(await screen.findByTestId(`issue-link-${issue.id}`))
    const panel = await screen.findByTestId('source-panel')
    await waitFor(() => expect(within(panel).getByTestId('source-raw-text').textContent).toBe(prov(issue.ref!).raw_text))
    expect(within(panel).getByTestId(`issue-badge-${issue.id}`)).toBeInTheDocument()
  })

  it('a file-level issue (llm_unavailable) opens the section text it is about (D-30)', async () => {
    render(<App />)
    const issue = data.issues.find((i) => i.ref === null)!
    expect(await screen.findByTestId(`issue-location-${issue.id}`)).toHaveTextContent(issue.source_file!.split('/').at(-1)!)
    await userEvent.click(screen.getByTestId(`issue-link-${issue.id}`))
    const panel = await screen.findByTestId('source-panel')
    const item = await within(panel).findByTestId('source-item')
    expect(item).toHaveAttribute('data-ref', `issue:${issue.id}`)
    expect(within(item).getByTestId('source-file')).toHaveTextContent(issue.source_file!)
    expect(within(item).getByTestId('source-page')).toHaveAttribute('data-page', String(issue.page))
    expect(within(item).getByTestId('source-method')).toHaveAttribute('data-method', 'not_extracted')
    expect(within(item).getByTestId('source-raw-text').textContent).toBe(issue.details.raw_text)
    expect(within(panel).getByTestId(`issue-badge-${issue.id}`)).toBeInTheDocument()
  })

  it('every source item carries its own method', async () => {
    render(<App />)
    const a = data.holdings_latest.accounts.find((x) => x.kind === 'transaction_only')!
    const p = a.positions.find((x) => x.refs.length > 1)!
    await userEvent.click(await screen.findByTestId(`pos-${a.account_id}-${p.symbol}-quantity`))
    const panel = await screen.findByTestId('source-panel')
    const items = await within(panel).findAllByTestId('source-item')
    await waitFor(() => expect(within(panel).getAllByTestId('source-item')).toHaveLength(p.refs.length))
    for (const it of within(panel).getAllByTestId('source-item')) {
      expect(within(it).getByTestId('source-method')).toHaveAttribute('data-method', 'rule')
    }
    expect(items.length).toBeGreaterThan(0)
  })
})
