import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { calledUrls, data, mockFetch } from '../test/mockApi'
import { ExposurePanel } from './ExposurePanel'
import { slug } from './labels'

describe('ExposurePanel', () => {
  let spy: ReturnType<typeof mockFetch>
  beforeEach(() => {
    spy = mockFetch()
  })

  it('latest view: shares per currency, the dates used, and no total', async () => {
    render(<ExposurePanel date={null} />)
    const body = data.exposure_latest.asset_class!
    for (const c of body.by_currency) {
      for (const g of c.groups) {
        const id = `exposure-row-${c.currency}-${slug(g.key)}`
        expect(await screen.findByTestId(id)).toBeInTheDocument()
        expect(screen.getByTestId(`${id}-value`)).toHaveAttribute('data-value', g.value)
      }
      expect(screen.queryByTestId(`exposure-total-${c.currency}`)).toBeNull()
    }
    expect(screen.getByTestId('exposure-when')).toHaveTextContent(/different dates/)
  })

  it('as-of view shows a total per currency', async () => {
    render(<ExposurePanel date={data.as_of} />)
    const c = data.exposure_as_of.asset_class!.by_currency[0]!
    expect(await screen.findByTestId(`exposure-total-${c.currency}`)).toHaveAttribute('data-value', c.total)
    expect(calledUrls(spy).some((u) => u.includes(`date=${data.as_of}`))).toBe(true)
  })

  it('lists unpriced positions instead of counting them as zero', async () => {
    render(<ExposurePanel date={null} />)
    expect(await screen.findByTestId('exposure-excluded')).toHaveTextContent('FLRB')
  })

  it('switches grouping', async () => {
    render(<ExposurePanel date={null} />)
    await screen.findByTestId('exposure-when')
    await userEvent.click(screen.getByTestId('exposure-by-security'))
    const g = data.exposure_latest.security!.by_currency.find((c) => c.currency === 'USD')!.groups[0]!
    expect(await screen.findByTestId(`exposure-row-USD-${slug(g.key)}`)).toBeInTheDocument()
    expect(screen.getByTestId('exposure-by-security')).toHaveAttribute('aria-pressed', 'true')
  })

  it('marks a negative group', async () => {
    render(<ExposurePanel date={null} />)
    await userEvent.click(await screen.findByTestId('exposure-by-currency'))
    const eur = await screen.findByTestId('exposure-row-EUR-EUR')
    expect(eur).toHaveAttribute('data-negative', 'true')
  })
})

describe('ExposurePanel, one date (CR-16, B9)', () => {
  it('does not claim different dates when every account shares one', async () => {
    const body = data.exposure_latest.asset_class!
    const d = body.dates_used[0]!
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ ...body, dates_used: [d, d] }), { status: 200 })))
    render(<ExposurePanel date={null} />)
    expect(await screen.findByTestId('exposure-when')).not.toHaveTextContent(/different dates/)
  })
})
