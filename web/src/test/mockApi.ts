import { vi } from 'vitest'
import fixture from './api-fixture.json'
import type {
  Account,
  ExposureResponse,
  HoldingsResponse,
  ProvenanceResponse,
  Transaction,
  ValidationIssue,
  ValueOverTime,
} from '../api/types'

/** Responses captured from the mock FastAPI app (regenerate with scripts in tests/api). */
export const data = fixture as unknown as {
  accounts: Account[]
  holdings: HoldingsResponse
  value_over_time: ValueOverTime
  exposure: Record<string, ExposureResponse>
  transactions: Transaction[]
  issues: ValidationIssue[]
  provenance: Record<string, ProvenanceResponse>
}

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

function filterTransactions(q: URLSearchParams): Transaction[] {
  return data.transactions.filter((t) => {
    const acct = q.get('account_id')
    if (acct && t.account_id !== Number(acct)) return false
    const type = q.get('type')
    if (type && t.type !== type) return false
    const method = q.get('method')
    if (method && t.extraction_method !== method) return false
    const flagged = q.get('flagged')
    if (flagged && (t.issue_ids.length > 0) !== (flagged === 'true')) return false
    const start = q.get('start')
    const end = q.get('end')
    if ((start || end) && t.date === null) return false
    if (start && t.date !== null && t.date < start) return false
    if (end && t.date !== null && t.date > end) return false
    return true
  })
}

export function route(url: string): Response {
  const u = new URL(url, 'http://test')
  const p = u.pathname
  if (p === '/api/accounts') return json(data.accounts)
  if (p === '/api/holdings') return json(data.holdings)
  if (p === '/api/portfolio/value-over-time') return json(data.value_over_time)
  if (p === '/api/exposure') return json(data.exposure[u.searchParams.get('by') ?? 'asset_class'])
  if (p === '/api/transactions') return json(filterTransactions(u.searchParams))
  if (p === '/api/validation-issues') return json(data.issues)
  const m = /^\/api\/provenance\/(\w+)\/(\d+)$/.exec(p)
  if (m) {
    const hit = data.provenance[`${m[1]}/${m[2]}`]
    return hit ? json(hit) : json({ detail: 'not found' }, 404)
  }
  return json({ detail: `unrouted ${p}` }, 404)
}

/** Install a fetch mock that serves the fixture; returns the spy so tests can inspect calls. */
export function mockFetch() {
  const spy = vi.fn(async (input: RequestInfo | URL) => {
    const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url
    return route(url)
  })
  vi.stubGlobal('fetch', spy)
  return spy
}

export function calledUrls(spy: ReturnType<typeof mockFetch>): string[] {
  return spy.mock.calls.map(([input]) => String(input))
}
