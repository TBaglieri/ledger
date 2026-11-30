import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it } from 'vitest'
import { calledUrls, data, mockFetch } from '../test/mockApi'
import { ExposurePanel } from './ExposurePanel'

describe('ExposurePanel', () => {
  let spy: ReturnType<typeof mockFetch>
  beforeEach(() => {
    spy = mockFetch()
  })

  it('shows exposure by asset class with values and weights', async () => {
    render(<ExposurePanel />)
    for (const item of data.exposure.asset_class!.items) {
      expect(await screen.findByTestId(`exposure-row-${item.key}`)).toBeInTheDocument()
      expect(screen.getByTestId(`exposure-${item.key}-value`)).toHaveTextContent('$')
      expect(screen.getByTestId(`exposure-${item.key}-weight`)).toHaveTextContent('%')
    }
    expect(screen.getByTestId('exposure-total')).toHaveTextContent('$')
  })

  it('lists holdings left out of the breakdown', async () => {
    render(<ExposurePanel />)
    const excluded = await screen.findByTestId('exposure-excluded')
    expect(excluded).toHaveTextContent('XQZT')
  })

  it('switches grouping', async () => {
    render(<ExposurePanel />)
    await screen.findByTestId('exposure-row-equity')
    await userEvent.click(screen.getByTestId('exposure-by-security'))
    expect(await screen.findByTestId('exposure-row-VTI')).toBeInTheDocument()
    expect(calledUrls(spy).some((u) => u.includes('by=security'))).toBe(true)
    expect(screen.getByTestId('exposure-by-security')).toHaveAttribute('aria-pressed', 'true')
  })

  it('marks a negative position', async () => {
    render(<ExposurePanel />)
    await userEvent.click(await screen.findByTestId('exposure-by-security'))
    const eth = await screen.findByTestId('exposure-row-ETH')
    expect(eth).toHaveAttribute('data-negative', 'true')
  })
})
