export const ASSET_CLASS_LABELS: Record<string, string> = {
  equity: 'Equity',
  etf: 'ETF',
  bond: 'Bond',
  crypto: 'Crypto',
  cash: 'Cash',
}

/** Asset class as stated in the file; null means the file doesn't say (shown, not guessed). */
export function assetClassLabel(cls: string | null): string {
  if (cls === null) return 'Not stated'
  return ASSET_CLASS_LABELS[cls] ?? cls.replace(/_/g, ' ')
}

export const TYPE_LABELS: Record<string, string> = {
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
  reward: 'Reward',
}

export function typeLabel(type: string): string {
  return TYPE_LABELS[type] ?? type.replace(/_/g, ' ')
}

export const CHECK_LABELS: Record<string, string> = {
  reconciliation: 'Does not reconcile',
  duplicate: 'Possible duplicate',
  missing_date: 'Missing date',
  invalid_date: 'Invalid date',
  unknown_security: 'Unknown security',
  negative_holding: 'Negative position',
  currency_mismatch: 'Currency mismatch',
  llm_unavailable: 'Not extracted (LLM unavailable)',
  llm_invalid_output: 'LLM output rejected',
}

export function checkLabel(check: string): string {
  return CHECK_LABELS[check] ?? check.replace(/_/g, ' ')
}

export function accountLabel(a: { institution: string; account_number: string }): string {
  return `${a.institution} ${a.account_number}`
}

/** Fixed series slot per account (entity, not rank): ordered by account id. */
export function seriesSlot(accountId: number, allIds: number[]): number {
  const sorted = [...allIds].sort((x, y) => x - y)
  return (sorted.indexOf(accountId) % 6) + 1
}

/** Safe fragment for a data-testid built from a free-text key. */
export function slug(key: string): string {
  return key.replace(/[^A-Za-z0-9-]+/g, '_')
}
