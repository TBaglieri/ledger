import { fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { data } from '../test/mockApi'
import { ValueChart } from './ValueChart'

const series = data.value_over_time.series

describe('ValueChart', () => {
  it('draws one point per account, currency and valuation date', () => {
    render(<ValueChart series={series} />)
    for (const s of series) {
      for (const p of s.points) {
        if (p.total === null) continue
        const el = screen.getByTestId(`chart-point-${s.account_id}-${s.currency}-${p.date}`)
        expect(el).toHaveAttribute('data-value', p.total)
        expect(el).toHaveAttribute('data-complete', String(p.complete))
      }
    }
  })

  it('keeps currencies on separate charts (no FX, D-14)', () => {
    render(<ValueChart series={series} />)
    expect(screen.getByTestId('chart-USD')).toBeInTheDocument()
    const eur = screen.getByTestId('chart-EUR')
    expect(within(eur).queryByTestId(/chart-point-\d+-USD-/)).toBeNull()
  })

  it('labels derived accounts in the legend', () => {
    render(<ValueChart series={series} />)
    const derived = series.find((s) => s.derived)!
    const legend = screen.getByTestId(`legend-${derived.account_id}-${derived.currency}`)
    expect(within(legend).getByTestId('derived-badge')).toBeInTheDocument()
  })

  it('shows account, date and value on focus', () => {
    render(<ValueChart series={series} />)
    const s = series.find((x) => x.currency === 'USD' && x.points.length > 1)!
    const p = s.points.find((x) => x.total !== null)!
    fireEvent.focus(screen.getByTestId(`chart-point-${s.account_id}-USD-${p.date}`))
    const tip = screen.getByTestId('chart-tooltip')
    expect(tip).toHaveTextContent(s.institution)
    expect(tip).toHaveTextContent('$')
  })

  it('offers a table view with every point', async () => {
    render(<ValueChart series={series} />)
    await userEvent.click(screen.getByTestId('chart-table-toggle-USD'))
    const table = screen.getByTestId('chart-table-USD')
    const usdPoints = series.filter((s) => s.currency === 'USD').reduce((n, s) => n + s.points.length, 0)
    expect(within(table).getAllByRole('row')).toHaveLength(usdPoints + 1)
  })

  it('renders an empty state instead of a flat line', () => {
    render(<ValueChart series={[]} />)
    expect(screen.getByTestId('chart-empty')).toBeInTheDocument()
  })
})
