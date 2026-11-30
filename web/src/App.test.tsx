import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it } from 'vitest'
import { calledUrls, data, mockFetch } from './test/mockApi'
import App from './App'

describe('App', () => {
  let spy: ReturnType<typeof mockFetch>
  beforeEach(() => {
    spy = mockFetch()
  })

  it('renders every panel with API data', async () => {
    render(<App />)
    expect(await screen.findByTestId('portfolio-total')).toHaveTextContent('$')
    expect(screen.getByTestId('portfolio-as-of')).toHaveTextContent('Jun 30, 2026')
    for (const id of ['panel-value-chart', 'panel-holdings', 'panel-exposure', 'panel-issues', 'panel-transactions']) {
      expect(screen.getByTestId(id)).toBeInTheDocument()
    }
    expect(await screen.findByTestId(`tx-row-${data.transactions[0]!.id}`)).toBeInTheDocument()
    expect(screen.getByTestId('portfolio-completeness')).toHaveTextContent(/incomplete/i)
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

  it('lists every transaction with markers', async () => {
    render(<App />)
    const table = await screen.findByTestId('panel-transactions')
    await within(table).findByTestId(`tx-row-${data.transactions[0]!.id}`)
    expect(screen.getByTestId('tx-count')).toHaveTextContent(`${data.transactions.length} transactions`)
    const llm = data.transactions.find((t) => t.extraction_method === 'llm')!
    expect(within(screen.getByTestId(`tx-row-${llm.id}`)).getByTestId('llm-badge')).toBeInTheDocument()
    const undated = data.transactions.find((t) => t.date === null)!
    expect(screen.getByTestId(`tx-${undated.id}-date`)).toHaveAttribute('data-missing', 'true')
    expect(screen.getByTestId(`tx-row-${undated.id}`)).toHaveAttribute('data-flagged', 'true')
  })

  it('opens the source of a clicked amount', async () => {
    render(<App />)
    const tx = data.transactions.find((t) => t.account_id === 1 && t.type === 'buy')!
    const prov = data.provenance[`transaction/${tx.id}`]!.provenance
    await userEvent.click(await screen.findByTestId(`tx-${tx.id}-amount`))
    const panel = await screen.findByTestId('source-panel')
    await waitFor(() => expect(within(panel).getByTestId('source-file')).toHaveTextContent(prov.source_file))
    expect(within(panel).getByTestId('source-page')).toHaveTextContent(String(prov.page))
    expect(within(panel).getByTestId('source-line')).toHaveTextContent(String(prov.line_or_row))
    expect(within(panel).getByTestId('source-method')).toHaveTextContent(/rule/i)
    expect(within(panel).getByTestId('source-raw-text').textContent).toBe(prov.raw_text)
    expect(within(panel).getByTestId('source-field')).toHaveTextContent(/amount/i)
    expect(within(panel).getByTestId('source-highlight')).toHaveTextContent('11,404.80')
  })

  it('shows CSV sources without a page and LLM sources with a warning', async () => {
    render(<App />)
    const csv = data.transactions.find((t) => t.account_id === 3 && t.quantity !== null)!
    await userEvent.click(await screen.findByTestId(`tx-${csv.id}-quantity`))
    const panel = await screen.findByTestId('source-panel')
    await waitFor(() => expect(within(panel).getByTestId('source-page')).toHaveTextContent(/no pages/i))

    const llm = data.transactions.find((t) => t.extraction_method === 'llm')!
    await userEvent.click(screen.getByTestId(`tx-${llm.id}-amount`))
    await waitFor(() => expect(within(panel).getByTestId('source-method')).toHaveTextContent(/llm/i))
    expect(within(panel).getByTestId('source-llm-warning')).toBeInTheDocument()
  })

  it('closes the source panel with the close button and Escape', async () => {
    render(<App />)
    const tx = data.transactions[0]!
    await userEvent.click(await screen.findByTestId(`tx-${tx.id}-amount`))
    await userEvent.click(await screen.findByTestId('source-close'))
    expect(screen.queryByTestId('source-panel')).not.toBeInTheDocument()
    await userEvent.click(screen.getByTestId(`tx-${tx.id}-amount`))
    await screen.findByTestId('source-panel')
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(screen.queryByTestId('source-panel')).not.toBeInTheDocument()
  })

  it('filters to flagged transactions through the API', async () => {
    render(<App />)
    await screen.findByTestId(`tx-row-${data.transactions[0]!.id}`)
    await userEvent.click(screen.getByTestId('tx-filter-flagged'))
    const flagged = data.transactions.filter((t) => t.issue_ids.length > 0)
    await waitFor(() =>
      expect(screen.getByTestId('tx-count')).toHaveTextContent(`${flagged.length} transactions`),
    )
    expect(calledUrls(spy).some((u) => u.includes('flagged=true'))).toBe(true)
  })

  it('filters by account and extraction method', async () => {
    render(<App />)
    await screen.findByTestId(`tx-row-${data.transactions[0]!.id}`)
    await userEvent.selectOptions(screen.getByTestId('tx-filter-method'), 'llm')
    const llm = data.transactions.filter((t) => t.extraction_method === 'llm')
    await waitFor(() => expect(screen.getByTestId('tx-count')).toHaveTextContent(`${llm.length} transactions`))
    await userEvent.selectOptions(screen.getByTestId('tx-filter-method'), '')
    await userEvent.selectOptions(screen.getByTestId('tx-filter-account'), '3')
    const acct3 = data.transactions.filter((t) => t.account_id === 3)
    await waitFor(() => expect(screen.getByTestId('tx-count')).toHaveTextContent(`${acct3.length} transactions`))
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
      expect(row).toHaveTextContent(issue.message)
    }
    const errors = data.issues.filter((i) => i.severity === 'error').length
    expect(screen.getByTestId('issues-summary')).toHaveTextContent(`${errors} errors`)
  })

  it('jumps from an issue to the affected row and its source', async () => {
    render(<App />)
    const issue = data.issues.find((i) => i.record_kind === 'transaction')!
    await userEvent.click(await screen.findByTestId(`issue-link-${issue.id}`))
    const panel = await screen.findByTestId('source-panel')
    const prov = data.provenance[`transaction/${issue.record_id}`]!.provenance
    await waitFor(() => expect(within(panel).getByTestId('source-file')).toHaveTextContent(prov.source_file))
    expect(screen.getByTestId(`tx-row-${issue.record_id}`)).toHaveAttribute('data-focused', 'true')
  })

  it('opens the source of an issue on an older holding snapshot', async () => {
    render(<App />)
    const issue = data.issues.find((i) => i.check === 'reconciliation')!
    await userEvent.click(await screen.findByTestId(`issue-link-${issue.id}`))
    const panel = await screen.findByTestId('source-panel')
    const prov = data.provenance[`holding/${issue.record_id}`]!.provenance
    await waitFor(() => expect(within(panel).getByTestId('source-file')).toHaveTextContent(prov.source_file))
    expect(within(panel).getByTestId(`issue-badge-${issue.id}`)).toBeInTheDocument()
  })
})
