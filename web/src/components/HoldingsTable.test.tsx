import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { HoldingsResponse } from '../api/types'
import { data } from '../test/mockApi'
import { SourceContext } from '../source'
import { HoldingsTable } from './HoldingsTable'

function renderTable(body: HoldingsResponse = data.holdings_latest, open = vi.fn()) {
  render(
    <SourceContext.Provider value={{ open, focus: null }}>
      <HoldingsTable data={body} issues={data.issues} />
    </SourceContext.Provider>,
  )
  return open
}

const latest = data.holdings_latest.accounts

describe('HoldingsTable', () => {
  it('renders every position, cash balance and account total', () => {
    renderTable()
    for (const a of latest) {
      for (const p of a.positions) expect(screen.getByTestId(`pos-${a.account_id}-${p.symbol}`)).toBeInTheDocument()
      for (const c of a.cash) {
        expect(screen.getByTestId(`cash-${a.account_id}-${c.currency}-amount`)).toHaveAttribute('data-value', c.amount)
      }
      for (const t of a.totals) expect(screen.getByTestId(`acct-total-${a.account_id}-${t.currency}`)).toBeInTheDocument()
    }
  })

  it('never shows cash as a holding row', () => {
    renderTable()
    for (const a of latest) expect(screen.queryByTestId(`pos-${a.account_id}-USD`)).toBeNull()
  })

  it('shows an unpriced position as missing, never as zero', () => {
    renderTable()
    const a = latest.find((x) => x.unpriced.length > 0)!
    const sym = a.unpriced[0]!
    const cell = screen.getByTestId(`pos-${a.account_id}-${sym}-value`)
    expect(cell).toHaveAttribute('data-missing', 'true')
    expect(cell).not.toHaveTextContent('$0.00')
    expect(screen.getByTestId('holdings-completeness')).toHaveTextContent(/1 position has no price/)
  })

  it('marks derived positions and cash', () => {
    renderTable()
    const a = latest.find((x) => x.kind === 'transaction_only')!
    const p = a.positions[0]!
    const row = screen.getByTestId(`pos-${a.account_id}-${p.symbol}`)
    expect(row).toHaveAttribute('data-derived', 'true')
    expect(within(row).getByTestId('derived-badge')).toBeInTheDocument()
    const stmt = latest.find((x) => x.kind === 'statement')!
    expect(screen.getByTestId(`pos-${stmt.account_id}-${stmt.positions[0]!.symbol}`)).toHaveAttribute('data-derived', 'false')
  })

  it('flags positions touched by a validation issue', () => {
    renderTable()
    const a = latest.find((x) => x.positions.some((p) => p.meta.issue_ids.length > 0))!
    const p = a.positions.find((x) => x.meta.issue_ids.length > 0)!
    const row = screen.getByTestId(`pos-${a.account_id}-${p.symbol}`)
    expect(row).toHaveAttribute('data-flagged', 'true')
    for (const id of p.meta.issue_ids) expect(within(row).getByTestId(`issue-badge-${id}`)).toBeInTheDocument()
  })

  it('opens the source lines of a clicked number', async () => {
    const open = renderTable()
    const a = latest.find((x) => x.kind === 'statement')!
    const p = a.positions[0]!
    await userEvent.click(screen.getByTestId(`pos-${a.account_id}-${p.symbol}-value`))
    expect(open).toHaveBeenCalledWith(expect.objectContaining({ refs: p.refs, value: p.value, fieldLabel: 'Value' }))
  })

  it('says when an account has no data on the chosen date', () => {
    renderTable(data.holdings_as_of)
    const out = data.holdings_as_of.accounts.find((a) => a.status === 'out_of_coverage')!
    expect(screen.getByTestId(`holdings-account-${out.account_id}-status`)).toHaveTextContent(/No data on/)
  })
})

describe('HoldingsTable, account with no coverage window (CR-15)', () => {
  it('renders date null as "no coverage" instead of throwing', () => {
    const base = data.holdings_latest.accounts[0]!
    const empty = {
      ...base,
      account_id: 999,
      date: null,
      status: 'out_of_coverage',
      coverage_start: null,
      coverage_end: null,
      positions: [],
      cash: [],
      totals: [],
    }
    renderTable({ ...data.holdings_latest, accounts: [...latest, empty] })
    expect(screen.getByTestId('holdings-account-999-status')).toHaveTextContent(/no statement coverage/i)
  })
})
