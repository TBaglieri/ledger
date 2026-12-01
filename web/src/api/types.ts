// Mirrors api/models.py. Money and quantities are Decimal strings (D-06); null means missing or
// unknown, never zero. Totals are per currency (D-14). Enum-like fields are open strings.

export type Decimal = string
export type ISODate = string
export type ExtractionMethod = 'rule' | 'llm'
export type RefKind = 'transaction' | 'holding' | 'provenance'
/** "transaction:12" | "holding:7" | "provenance:40" */
export type Ref = string
export type ExposureBy = 'asset_class' | 'security' | 'account' | 'currency'
export type AccountKind = 'statement' | 'transaction_only'

export interface RefMeta {
  extraction_methods: ExtractionMethod[]
  issue_ids: number[]
}

export interface Account {
  id: number
  institution: string
  account_number: string
  name: string
  account_type: string | null
  kind: AccountKind
  base_currency: string
  coverage_start: ISODate | null
  coverage_end: ISODate | null
  transaction_count: number
}

export interface Provenance {
  id: number
  source_file: string
  page: number | null
  line_or_row: number
  extraction_method: ExtractionMethod
  llm_model: string | null
  raw_text: string
}

export interface ProvenanceResponse {
  ref: Ref
  kind: RefKind
  id: number
  provenance: Provenance
}

export interface Position {
  symbol: string
  asset_class: string | null
  quantity: Decimal
  price: Decimal | null
  value: Decimal | null
  currency: string | null
  cost_basis: Decimal | null
  valuation_method: string | null
  status: string
  derived: boolean
  price_ref: Ref | null
  price_date: ISODate | null
  refs: Ref[]
  meta: RefMeta
}

export interface CashBalance {
  currency: string
  amount: Decimal
  as_of: ISODate | null
  derived: boolean
  refs: Ref[]
  meta: RefMeta
}

export interface CurrencyTotal {
  currency: string
  securities_value: Decimal
  cash: Decimal | null
  total: Decimal | null
  refs: Ref[]
}

export interface AccountHoldings {
  account_id: number
  institution: string
  account_number: string
  name: string
  kind: AccountKind
  /** null when the account has no statement coverage at all (CR-15) */
  date: ISODate | null
  status: string
  coverage_start: ISODate | null
  coverage_end: ISODate | null
  snapshot_as_of: ISODate | null
  positions: Position[]
  cash: CashBalance[]
  totals: CurrencyTotal[]
  unpriced: string[]
  complete: boolean
  excluded_undated: Ref[]
}

export interface PortfolioTotal {
  currency: string
  total: Decimal
  complete: boolean
  account_ids: number[]
  incomplete_account_ids: number[]
  date: ISODate
}

export interface HoldingsResponse {
  mode: 'latest' | 'as_of'
  date: ISODate | null
  accounts: AccountHoldings[]
  totals: PortfolioTotal[]
  accounts_with_data: number
  account_count: number
}

export interface SeriesPoint {
  date: ISODate
  securities_value: Decimal
  cash: Decimal | null
  total: Decimal | null
  complete: boolean
  refs: Ref[]
}

export interface AccountSeries {
  account_id: number
  institution: string
  account_number: string
  name: string
  kind: AccountKind
  derived: boolean
  currency: string
  points: SeriesPoint[]
}

export interface ValueOverTime {
  series: AccountSeries[]
}

export interface ExposureGroup {
  key: string
  label: string
  account_id: number | null
  value: Decimal
  percent: Decimal | null
  refs: Ref[]
  meta: RefMeta
}

export interface ExposureResponse {
  by: ExposureBy
  /** null = latest mode: each account on its own latest date, listed in dates_used */
  date: ISODate | null
  dates_used: ISODate[]
  by_currency: { currency: string; total: Decimal; groups: ExposureGroup[] }[]
  unpriced: { account: string; symbol: string; refs: Ref[] }[]
  excluded_accounts: string[]
}

export interface Transaction {
  id: number
  ref: Ref
  account_id: number
  institution: string
  account_number: string
  date: ISODate | null
  date_raw: string | null
  timestamp_utc: string | null
  type: string
  symbol: string | null
  description: string | null
  quantity: Decimal | null
  price: Decimal | null
  amount: Decimal | null
  currency: string
  fee: Decimal | null
  fee_currency: string | null
  counterparty_account_id: string | null
  split_ratio: string | null
  source_file: string
  page: number | null
  line_or_row: number
  extraction_method: ExtractionMethod
  issue_ids: number[]
}

export interface TransactionsResponse {
  count: number
  returned: number
  undated_excluded: number
  totals_by_currency: { currency: string | null; n: number | null; amount_sum: Decimal | null }[] | null
  transactions: Transaction[]
}

export interface ValidationIssue {
  id: number
  check: string
  severity: string
  message: string
  details: Record<string, unknown>
  account_id: number | null
  institution: string | null
  account_number: string | null
  ref: Ref | null
  source_file: string | null
  page: number | null
  line_or_row: number | null
}

export interface TransactionFilters {
  account_id?: number
  type?: string
  start?: ISODate
  end?: ISODate
  flagged?: boolean
  method?: ExtractionMethod
}
