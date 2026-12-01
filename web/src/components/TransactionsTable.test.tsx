import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { data } from '../test/mockApi'
import { TransactionsTable } from './TransactionsTable'

describe('TransactionsTable', () => {
  it('on a request error shows the error, not a loading text that never clears (CR-16, B8)', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ detail: 'boom' }), { status: 500 })))
    render(<TransactionsTable accounts={data.accounts} issues={data.issues} filters={{}} setFilters={vi.fn()} />)
    expect(await screen.findByTestId('tx-error')).toBeInTheDocument()
    expect(screen.queryByText(/Loading transactions/)).toBeNull()
  })
})
