import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { data } from '../test/mockApi'
import { LatestValues } from './LatestValues'

describe('LatestValues', () => {
  it('says the dates differ only when they do (CR-16, B9)', () => {
    const d = data.holdings_latest.accounts.find((a) => a.status === 'ok')!.date
    const same = { ...data.holdings_latest, accounts: data.holdings_latest.accounts.map((a) => ({ ...a, date: d })) }
    const { unmount } = render(<LatestValues data={same} accounts={data.accounts} />)
    expect(screen.getByTestId('portfolio-mode')).not.toHaveTextContent(/differ/)
    unmount()
    render(<LatestValues data={data.holdings_latest} accounts={data.accounts} />)
    expect(screen.getByTestId('portfolio-mode')).toHaveTextContent(/dates differ/)
  })
})
