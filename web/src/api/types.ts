// Mirrors api/models.py. Money and quantities are Decimal strings (D-06); null means missing.

export type Decimal = string
export type ISODate = string
export type ExtractionMethod = 'rule' | 'llm'
export type RecordKind = 'transaction' | 'holding'
export type Severity = 'error' | 'warning'
export type ExposureBy = 'asset_class' | 'security' | 'account'
export type TransactionType =
  | 'deposit'
  | 'withdrawal'
  | 'buy'
  | 'sell'
  | 'dividend'
  | 'interest'
  | 'fee'
  | 'transfer_in'
  | 'transfer_out'
  | 'split'

export interface Account {
  id: number
  name: string
  institution: string
  kind: 'brokerage' | 'retirement' | 'crypto'
  currency: string
  number_masked: string | null
}

export interface Provenance {
  id: number
  source_file: string
  page: number | null
  line_or_row: number
  extraction_method: ExtractionMethod
  raw_text: string
}

export interface ProvenanceResponse {
  kind: RecordKind
  id: number
  provenance: Provenance
}

export interface Transaction {
  id: number
  account_id: number
  account_name: string
  date: ISODate | null
  type: TransactionType
  security_id: number | null
  symbol: string | null
  description: string
  quantity: Decimal | null
  price: Decimal | null
  amount: Decimal
  fee: Decimal | null
  currency: string
  extraction_method: ExtractionMethod
  provenance_id: number
  issue_ids: number[]
}

export interface Holding {
  id: number
  account_id: number
  account_name: string
  as_of: ISODate
  security_id: number | null
  symbol: string
  security_name: string
  asset_class: string
  quantity: Decimal
  price: Decimal | null
  market_value: Decimal | null
  currency: string
  extraction_method: ExtractionMethod
  provenance_id: number
  issue_ids: number[]
}

export interface HoldingsResponse {
  as_of: ISODate
  holdings: Holding[]
  total_value: Decimal | null
  is_complete: boolean
  missing_value_count: number
  currency: string
}

export interface ValuePoint {
  date: ISODate
  value: Decimal
  accounts: { account_id: number; value: Decimal | null }[]
  is_complete: boolean
  missing_account_ids: number[]
  missing_value_count: number
  has_llm_values: boolean
  issue_ids: number[]
}

export interface ValueOverTime {
  currency: string
  points: ValuePoint[]
}

export interface ExposureItem {
  key: string
  label: string
  value: Decimal
  weight: Decimal
  holding_ids: number[]
  has_llm_values: boolean
  issue_ids: number[]
}

export interface ExposureResponse {
  as_of: ISODate
  by: ExposureBy
  currency: string
  total: Decimal
  items: ExposureItem[]
  excluded: { holding_id: number; symbol: string; reason: string }[]
}

export interface ValidationIssue {
  id: number
  check: string
  severity: Severity
  message: string
  record_kind: RecordKind
  record_id: number
  account_id: number | null
  details: Record<string, string>
}

export interface TransactionFilters {
  account_id?: number
  type?: TransactionType
  start?: ISODate
  end?: ISODate
  flagged?: boolean
  method?: ExtractionMethod
}
