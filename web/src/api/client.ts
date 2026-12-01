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
import { request, withQuery, type Param } from '../lib/http'

export { ApiError } from '../lib/http'

function get<T>(path: string, params: Record<string, Param> = {}): Promise<T> {
  return request<T>('GET', withQuery(path, params))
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
