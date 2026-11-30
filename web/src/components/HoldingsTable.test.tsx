import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { data } from '../test/mockApi'
import { SourceContext } from '../source'
import { HoldingsTable } from './HoldingsTable'

function renderTable(open = vi.fn()) {
  render(
    <SourceContext.Provider value={{ open, focus: null }}>
      <HoldingsTable data={data.holdings} issues={data.issues} />
    </SourceContext.Provider>,
  )
  return open
}

describe('HoldingsTable', () => {
  const holdings = data.holdings.holdings

  it('renders a row and numbers for every holding', () => {
    renderTable()
    for (const h of holdings) {
      expect(screen.getByTestId(`holding-row-${h.id}`)).toBeInTheDocument()
      expect(screen.getByTestId(`holding-${h.id}-quantity`)).toBeInTheDocument()
    }
  })

  it('shows a missing market value as missing, never as zero', () => {
    renderTable()
    const unpriced = holdings.find((h) => h.market_value === null)!
    const cell = screen.getByTestId(`holding-${unpriced.id}-market_value`)
    expect(cell).toHaveAttribute('data-missing', 'true')
    expect(cell).toHaveTextContent(/missing/i)
    expect(cell).not.toHaveTextContent('$0.00')
  })

  it('marks LLM-extracted rows and flagged rows', () => {
    renderTable()
    const llm = holdings.find((h) => h.extraction_method === 'llm')!
    const llmRow = screen.getByTestId(`holding-row-${llm.id}`)
    expect(llmRow).toHaveAttribute('data-method', 'llm')
    expect(within(llmRow).getByTestId('llm-badge')).toBeInTheDocument()

    const flagged = holdings.find((h) => h.issue_ids.length > 0)!
    const flaggedRow = screen.getByTestId(`holding-row-${flagged.id}`)
    expect(flaggedRow).toHaveAttribute('data-flagged', 'true')
    for (const id of flagged.issue_ids) {
      expect(within(flaggedRow).getByTestId(`issue-badge-${id}`)).toBeInTheDocument()
    }
  })

  it('shows the total and says it is incomplete', () => {
    renderTable()
    expect(screen.getByTestId('holdings-total')).toHaveTextContent('$')
    expect(screen.getByTestId('holdings-completeness')).toHaveTextContent(/1 holding has no market value/)
  })

  it('opens the source of a clicked number', async () => {
    const open = renderTable()
    const h = holdings[0]!
    await userEvent.click(screen.getByTestId(`holding-${h.id}-quantity`))
    expect(open).toHaveBeenCalledWith(
      expect.objectContaining({ kind: 'holding', id: h.id, field: 'quantity', value: h.quantity }),
    )
  })
})
