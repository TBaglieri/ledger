import { vi } from 'vitest'
import fixture from './api-fixture.json'
import type {
  Account,
  ExposureResponse,
  HoldingsResponse,
  ProvenanceResponse,
  TransactionsResponse,
  ValidationIssue,
  ValueOverTime,
} from '../api/types'

/** Real API responses over the recorded backend (regenerate: tests/api/dump_web_fixture.py). */
export const data = fixture as unknown as {
  as_of: string
  accounts: Account[]
  holdings_latest: HoldingsResponse
  holdings_as_of: HoldingsResponse
  value_over_time: ValueOverTime
  exposure_latest: Record<string, ExposureResponse>
  exposure_as_of: Record<string, ExposureResponse>
  transactions: TransactionsResponse
  issues: ValidationIssue[]
  provenance: Record<string, ProvenanceResponse>
}

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

function transactions(q: URLSearchParams): TransactionsResponse {
  const all = data.transactions.transactions
  const rows = all.filter((t) => {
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
  const filtered = [...q.keys()].length > 0
  return {
    ...data.transactions,
    count: rows.length,
    returned: rows.length,
    totals_by_currency: filtered ? null : data.transactions.totals_by_currency,
    undated_excluded: q.get('start') || q.get('end') ? all.filter((t) => t.date === null).length : 0,
    transactions: rows,
  }
}

export function route(url: string): Response {
  const u = new URL(url, 'http://test')
  const p = u.pathname
  const q = u.searchParams
  const date = q.get('date')
  if (p === '/api/accounts') return json(data.accounts)
  if (p === '/api/holdings') {
    if (!date) return json(data.holdings_latest)
    if (date === data.as_of) return json(data.holdings_as_of)
    return json({ detail: `No recorded result for ${date}` }, 503)
  }
  if (p === '/api/portfolio/value-over-time') return json(data.value_over_time)
  if (p === '/api/exposure') {
    const by = q.get('by') ?? 'asset_class'
    const src = !date ? data.exposure_latest : date === data.as_of ? data.exposure_as_of : null
    return src ? json(src[by]) : json({ detail: `No recorded result for ${date}` }, 503)
  }
  if (p === '/api/transactions') return json(transactions(q))
  if (p === '/api/validation-issues') return json(data.issues)
  if (p === '/api/provenance') {
    const out = []
    for (const r of q.getAll('ref')) {
      const hit = data.provenance[r]
      if (!hit) return json({ detail: `No source for ${r}` }, 404)
      out.push(hit)
    }
    return json(out)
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
