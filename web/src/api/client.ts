import type {
  Account,
  ExposureBy,
  ExposureResponse,
  HoldingsResponse,
  ProvenanceResponse,
  RecordKind,
  Transaction,
  TransactionFilters,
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

async function get<T>(path: string, params: Record<string, string | number | boolean | undefined> = {}): Promise<T> {
  const qs = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== '') qs.set(k, String(v))
  }
  const url = qs.size ? `${path}?${qs.toString()}` : path
  const res = await fetch(url, { headers: { Accept: 'application/json' } })
  if (!res.ok) {
    let detail = res.statusText
    try {
      const body = (await res.json()) as { detail?: unknown }
      if (typeof body.detail === 'string') detail = body.detail
    } catch {
      /* body was not JSON */
    }
    throw new ApiError(res.status, `${res.status} ${detail}`)
  }
  return (await res.json()) as T
}

export const api = {
  accounts: () => get<Account[]>('/api/accounts'),
  holdings: (date?: string) => get<HoldingsResponse>('/api/holdings', { date }),
  valueOverTime: () => get<ValueOverTime>('/api/portfolio/value-over-time'),
  exposure: (by: ExposureBy) => get<ExposureResponse>('/api/exposure', { by }),
  transactions: (f: TransactionFilters = {}) =>
    get<Transaction[]>('/api/transactions', { ...f }),
  issues: () => get<ValidationIssue[]>('/api/validation-issues'),
  provenance: (kind: RecordKind, id: number) =>
    get<ProvenanceResponse>(`/api/provenance/${kind}/${id}`),
}
