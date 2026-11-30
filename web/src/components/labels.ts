import type { TransactionType } from '../api/types'

export const ASSET_CLASS_LABELS: Record<string, string> = {
  equity: 'US equity',
  international_equity: 'International equity',
  bond: 'Bonds',
  crypto: 'Crypto',
  cash: 'Cash',
  unknown: 'Unclassified',
}

export const TYPE_LABELS: Record<TransactionType, string> = {
  deposit: 'Deposit',
  withdrawal: 'Withdrawal',
  buy: 'Buy',
  sell: 'Sell',
  dividend: 'Dividend',
  interest: 'Interest',
  fee: 'Fee',
  transfer_in: 'Transfer in',
  transfer_out: 'Transfer out',
  split: 'Split',
}

export const CHECK_LABELS: Record<string, string> = {
  reconciliation: 'Does not reconcile',
  duplicate: 'Possible duplicate',
  missing_date: 'Missing date',
  invalid_date: 'Invalid date',
  unknown_security: 'Unknown security',
  negative_holding: 'Negative position',
  currency_mismatch: 'Currency mismatch',
  llm_unavailable: 'LLM unavailable',
}

export function checkLabel(check: string): string {
  return CHECK_LABELS[check] ?? check.replace(/_/g, ' ')
}
