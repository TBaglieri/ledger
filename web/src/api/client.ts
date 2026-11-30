import type {
  Account,
  ExposureBy,
  ExposureResponse,
  HoldingsResponse,
  ProvenanceResponse,
  Ref,
  TransactionFilters,
  TransactionsResponse,
  ValidationIssue,
  ValueOverTime,
} from './types'

export class ApiError extends Error {
  readonly status: number

  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

type Param = string | number | boolean | undefined | null | string[]

async function get<T>(path: string, params: Record<string, Param> = {}): Promise<T> {
  const qs = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) {
    if (v === undefined || v === null || v === '') continue
    if (Array.isArray(v)) v.forEach((x) => qs.append(k, x))
    else qs.set(k, String(v))
  }
  const q = qs.toString()
  const res = await fetch(q ? `${path}?${q}` : path, { headers: { Accept: 'application/json' } })
  if (!res.ok) {
    let detail = res.statusText
    try {
      const body = (await res.json()) as { detail?: unknown }
      if (typeof body.detail === 'string') detail = body.detail
    } catch {
      /* body was not JSON */
    }
    throw new ApiError(res.status, `${res.status} ${detail}`.trim())
  }
  return (await res.json()) as T
}

export const api = {
  accounts: () => get<Account[]>('/api/accounts'),
  /** No date: each account at its own latest date. With a date: strict as-of view. */
  holdings: (date?: string) => get<HoldingsResponse>('/api/holdings', { date }),
  valueOverTime: () => get<ValueOverTime>('/api/portfolio/value-over-time'),
  exposure: (by: ExposureBy, date?: string) => get<ExposureResponse>('/api/exposure', { by, date }),
  transactions: (f: TransactionFilters = {}) => get<TransactionsResponse>('/api/transactions', { ...f }),
  issues: () => get<ValidationIssue[]>('/api/validation-issues'),
  provenance: (refs: Ref[]) => get<ProvenanceResponse[]>('/api/provenance', { ref: refs }),
}

export function parseRef(ref: Ref): { kind: string; id: number } {
  const [kind = '', id = ''] = ref.split(':')
  return { kind, id: Number(id) }
}
