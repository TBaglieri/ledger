import { fireEvent, render, screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { data } from '../test/mockApi'
import { ValueChart } from './ValueChart'

describe('ValueChart', () => {
  const points = data.value_over_time.points

  it('draws one point per snapshot date', () => {
    render(<ValueChart points={points} accounts={data.accounts} />)
    for (const p of points) {
      const el = screen.getByTestId(`chart-point-${p.date}`)
      expect(el).toHaveAttribute('data-complete', String(p.is_complete))
    }
  })

  it('shows the total and per-account breakdown on focus', () => {
    render(<ValueChart points={points} accounts={data.accounts} />)
    fireEvent.focus(screen.getByTestId('chart-point-2026-01-31'))
    const tip = screen.getByTestId('chart-tooltip')
    expect(tip).toHaveTextContent('Jan 31, 2026')
    expect(tip).toHaveTextContent('$42,502.58')
    expect(tip).toHaveTextContent('Coinpeak Spot')
  })

  it('says which account is missing from an incomplete date', () => {
    render(<ValueChart points={points} accounts={data.accounts} />)
    fireEvent.focus(screen.getByTestId('chart-point-2026-02-28'))
    expect(screen.getByTestId('chart-tooltip')).toHaveTextContent(/Coinpeak Spot.*not included/)
    const gaps = screen.getByTestId('chart-gaps')
    expect(within(gaps).getByText(/Feb 28, 2026/)).toBeInTheDocument()
  })

  it('renders an empty state instead of a flat line when there is no data', () => {
    render(<ValueChart points={[]} accounts={data.accounts} />)
    expect(screen.getByTestId('chart-empty')).toBeInTheDocument()
  })
})
