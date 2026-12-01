import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { route as dashboardRoute } from './test/mockApi'
import Root from './Root'

type Handler = (init: RequestInit | undefined, url: URL) => Response | undefined

function json(body: unknown, status = 200): Response {
  return new Response(status === 204 ? null : JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

/** fetch mock: per-test handlers first, then the recorded dashboard API. */
function mockServer(handlers: Record<string, Handler>) {
  const spy = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const raw = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url
    const url = new URL(raw, 'http://test')
    const key = `${init?.method ?? 'GET'} ${url.pathname}`
    const h = handlers[key]
    const res = h?.(init, url)
    if (res) return res
    return dashboardRoute(raw)
  })
  vi.stubGlobal('fetch', spy)
  return spy
}

function calls(spy: ReturnType<typeof mockServer>, key: string) {
  return spy.mock.calls.filter(([input, init]) => {
    const raw = typeof input === 'string' ? input : String(input)
    return `${init?.method ?? 'GET'} ${new URL(raw, 'http://test').pathname}` === key
  })
}

function firstInit(spy: ReturnType<typeof mockServer>, key: string): RequestInit {
  const call = calls(spy, key)[0]
  expect(call, `no ${key} request`).toBeDefined()
  return call![1] ?? {}
}

const ME = { id: 7, email: 'me@example.com' }

beforeEach(() => {
  window.location.hash = ''
  document.cookie = 'ledger_csrf=csrf-token-1; path=/'
})
afterEach(() => {
  vi.unstubAllGlobals()
})

describe('Root', () => {
  it('shows the login form when not logged in, then the dashboard after login', async () => {
    let loggedIn = false
    const spy = mockServer({
      'GET /api/auth/me': () => (loggedIn ? json(ME) : json({ detail: 'Not logged in' }, 401)),
      'POST /api/auth/login': () => {
        loggedIn = true
        return json(ME)
      },
    })
    render(<Root />)
    const user = userEvent.setup()
    await user.type(await screen.findByLabelText('Email'), 'me@example.com')
    await user.type(screen.getByLabelText('Password'), 'correct horse battery')
    await user.click(screen.getByRole('button', { name: 'Log in' }))
    expect(await screen.findByTestId('panel-holdings')).toBeInTheDocument()
    expect(screen.getByTestId('user-email')).toHaveTextContent('me@example.com')
    const init = firstInit(spy, 'POST /api/auth/login')
    expect(JSON.parse(String(init!.body))).toEqual({ email: 'me@example.com', password: 'correct horse battery' })
  })

  it('shows the server message for a wrong password', async () => {
    mockServer({
      'GET /api/auth/me': () => json({ detail: 'Not logged in' }, 401),
      'POST /api/auth/login': () => json({ detail: 'Invalid email or password.' }, 401),
    })
    render(<Root />)
    const user = userEvent.setup()
    await user.type(await screen.findByLabelText('Email'), 'me@example.com')
    await user.type(screen.getByLabelText('Password'), 'nope nope nope')
    await user.click(screen.getByRole('button', { name: 'Log in' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Invalid email or password.')
  })

  it('registers a new account', async () => {
    const spy = mockServer({
      'GET /api/auth/me': () => json({ detail: 'Not logged in' }, 401),
      'POST /api/auth/register': () => json(ME, 201),
      'GET /api/accounts': () => json([]),
    })
    window.location.hash = '#/register'
    render(<Root />)
    const user = userEvent.setup()
    await user.type(await screen.findByLabelText('Email'), 'me@example.com')
    await user.type(screen.getByLabelText('Password'), 'correct horse battery')
    await user.click(screen.getByRole('button', { name: 'Create account' }))
    expect(await screen.findByTestId('empty-state')).toBeInTheDocument()
    expect(calls(spy, 'POST /api/auth/register')).toHaveLength(1)
  })

  it('shows an empty state with next steps for a new user', async () => {
    mockServer({ 'GET /api/auth/me': () => json(ME), 'GET /api/accounts': () => json([]) })
    render(<Root />)
    const empty = await screen.findByTestId('empty-state')
    expect(within(empty).getByRole('link', { name: 'Upload a statement' })).toHaveAttribute('href', '#/sources')
    expect(within(empty).getByRole('link', { name: 'Link an account' })).toHaveAttribute('href', '#/sources')
  })

  it('logs out', async () => {
    let loggedIn = true
    const spy = mockServer({
      'GET /api/auth/me': () => (loggedIn ? json(ME) : json({ detail: 'Not logged in' }, 401)),
      'POST /api/auth/logout': () => {
        loggedIn = false
        return json(null, 204)
      },
    })
    render(<Root />)
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Log out' }))
    expect(await screen.findByRole('button', { name: 'Log in' })).toBeInTheDocument()
    const init = firstInit(spy, 'POST /api/auth/logout')
    expect(new Headers(init!.headers).get('X-Ledger-CSRF')).toBe('csrf-token-1')
  })
})

describe('Sources page', () => {
  const linked = [
    {
      id: 1,
      kind: 'solana',
      label: 'Phantom',
      address: 'So1anaAddre55',
      status: 'active',
      created_at: '2026-12-01T00:00:00Z',
      last_synced_at: null,
      last_error: 'getBalance: HTTP 429 after 3 tries',
    },
  ]

  it('lists linked accounts with Sync now and the last error, and syncs', async () => {
    const spy = mockServer({
      'GET /api/auth/me': () => json(ME),
      'GET /api/linked': () => json(linked),
      'POST /api/linked/1/sync': () =>
        json({ status: 'ok', source_file: 'linked/solana/1-Phantom.jsonl', transactions: 4, holdings: 3, error: null }),
    })
    window.location.hash = '#/sources'
    render(<Root />)
    const row = await screen.findByTestId('linked-1')
    expect(row).toHaveTextContent('Phantom')
    expect(row).toHaveTextContent('HTTP 429')
    await userEvent.setup().click(within(row).getByRole('button', { name: 'Sync now' }))
    expect(await screen.findByText(/4 transactions, 3 holdings/)).toBeInTheDocument()
    const init = firstInit(spy, 'POST /api/linked/1/sync')
    expect(new Headers(init!.headers).get('X-Ledger-CSRF')).toBe('csrf-token-1')
  })

  it('uploads statements and shows a result per file', async () => {
    const spy = mockServer({
      'GET /api/auth/me': () => json(ME),
      'GET /api/linked': () => json([]),
      'POST /api/uploads': () =>
        json([
          { name: 'a.csv', status: 'loaded', reason: null, source_file: 'uploads/a.csv', transactions: 5, holdings: 0, issues: 0 },
          { name: 'b.csv', status: 'rejected', reason: 'No parser recognises this file.', source_file: null, transactions: 0, holdings: 0, issues: 0 },
        ]),
    })
    window.location.hash = '#/sources'
    render(<Root />)
    const user = userEvent.setup()
    const input = await screen.findByLabelText('Statement files')
    await user.upload(input, [new File(['x'], 'a.csv', { type: 'text/csv' }), new File(['y'], 'b.csv', { type: 'text/csv' })])
    await user.click(screen.getByRole('button', { name: 'Upload' }))
    const results = await screen.findByTestId('upload-results')
    expect(results).toHaveTextContent('a.csv')
    expect(results).toHaveTextContent('5 transactions')
    expect(results).toHaveTextContent('No parser recognises this file.')
    const init = firstInit(spy, 'POST /api/uploads')
    expect(init!.body).toBeInstanceOf(FormData)
    expect((init!.body as FormData).getAll('files')).toHaveLength(2)
  })

  it('adds a Solana wallet and explains SnapTrade when it is not configured', async () => {
    const spy = mockServer({
      'GET /api/auth/me': () => json(ME),
      'GET /api/linked': () => json([]),
      'POST /api/linked': (init) => {
        const body = JSON.parse(String(init!.body)) as { kind: string }
        if (body.kind === 'snaptrade') return json({ detail: 'SnapTrade is not configured' }, 503)
        return json({ ...linked[0], last_error: null }, 201)
      },
    })
    window.location.hash = '#/sources'
    render(<Root />)
    const user = userEvent.setup()
    await user.type(await screen.findByLabelText('Wallet address'), 'So1anaAddre55')
    await user.click(screen.getByRole('button', { name: 'Add wallet' }))
    await waitFor(() => expect(calls(spy, 'POST /api/linked')).toHaveLength(1))
    await user.click(screen.getByRole('button', { name: 'Link a brokerage' }))
    expect(await screen.findByText('SnapTrade is not configured')).toBeInTheDocument()
  })
})

describe('Settings page', () => {
  it('shows a new MCP token once', async () => {
    let tokens: { id: number; label: string; created_at: string; last_used_at: null }[] = []
    mockServer({
      'GET /api/auth/me': () => json(ME),
      'GET /api/mcp-tokens': () => json(tokens),
      'POST /api/mcp-tokens': () => {
        tokens = [{ id: 3, label: 'laptop', created_at: '2026-12-01T00:00:00Z', last_used_at: null }]
        return json({ id: 3, label: 'laptop', token: 'lmcp_secret_value' }, 201)
      },
    })
    window.location.hash = '#/settings'
    render(<Root />)
    const user = userEvent.setup()
    await user.type(await screen.findByLabelText('Token name'), 'laptop')
    await user.click(screen.getByRole('button', { name: 'Create token' }))
    const shown = await screen.findByTestId('new-token')
    expect(shown).toHaveTextContent('lmcp_secret_value')
    expect(shown).toHaveTextContent(/won.t be shown again/i)
    const list = await screen.findByTestId('token-3')
    expect(list).toHaveTextContent('laptop')
    expect(list).not.toHaveTextContent('lmcp_secret_value')
    await user.click(screen.getByRole('button', { name: 'Done' }))
    expect(screen.queryByText('lmcp_secret_value')).toBeNull()
  })

  it('needs the password to delete the account', async () => {
    let deleted = false
    const spy = mockServer({
      'GET /api/auth/me': () => (deleted ? json({ detail: 'Not logged in' }, 401) : json(ME)),
      'GET /api/mcp-tokens': () => json([]),
      'DELETE /api/auth/account': (init) => {
        deleted = true
        expect(JSON.parse(String(init!.body))).toEqual({ password: 'correct horse battery' })
        return json(null, 204)
      },
    })
    window.location.hash = '#/settings'
    render(<Root />)
    const user = userEvent.setup()
    const button = await screen.findByRole('button', { name: 'Delete my account and data' })
    expect(button).toBeDisabled()
    await user.type(screen.getByLabelText('Confirm with your password'), 'correct horse battery')
    expect(button).toBeEnabled()
    await user.click(button)
    expect(await screen.findByRole('button', { name: 'Log in' })).toBeInTheDocument()
    expect(calls(spy, 'DELETE /api/auth/account')).toHaveLength(1)
  })

  it('changes the password', async () => {
    const spy = mockServer({
      'GET /api/auth/me': () => json(ME),
      'GET /api/mcp-tokens': () => json([]),
      'POST /api/auth/change-password': () => json(null, 204),
    })
    window.location.hash = '#/settings'
    render(<Root />)
    const user = userEvent.setup()
    await user.type(await screen.findByLabelText('Current password'), 'correct horse battery')
    await user.type(screen.getByLabelText('New password'), 'a brand new password')
    await user.click(screen.getByRole('button', { name: 'Change password' }))
    expect(await screen.findByText('Password changed. Other sessions were logged out.')).toBeInTheDocument()
    expect(calls(spy, 'POST /api/auth/change-password')).toHaveLength(1)
  })
})
