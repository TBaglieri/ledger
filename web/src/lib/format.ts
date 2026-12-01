import type { ValueFormat } from '../source'

/**
 * Formatting for Decimal strings from the API (D-06). Money is never converted to a JS number:
 * rounding and grouping are done on the digit string with BigInt, so what is shown is exactly
 * what the backend computed, rounded half away from zero.
 */

interface Parsed {
  negative: boolean
  int: string
  frac: string
}

function parse(value: string): Parsed {
  const m = /^\s*([+-])?(\d*)(?:\.(\d*))?\s*$/.exec(value)
  if (!m || (m[2] === '' && (m[3] ?? '') === '')) {
    throw new Error(`Not a decimal string: ${JSON.stringify(value)}`)
  }
  return { negative: m[1] === '-', int: m[2] || '0', frac: m[3] ?? '' }
}

function group(int: string): string {
  return int.replace(/\B(?=(\d{3})+(?!\d))/g, ',')
}

/** Round to `places` decimals (half away from zero); returns sign and digit strings. */
function round(value: string, places: number): Parsed {
  const p = parse(value)
  const frac = p.frac.padEnd(places + 1, '0')
  const kept = BigInt(p.int + frac.slice(0, places))
  const roundUp = Number(frac[places]) >= 5
  const scaled = (kept + (roundUp ? 1n : 0n)).toString().padStart(places + 1, '0')
  const int = scaled.slice(0, scaled.length - places) || '0'
  const out = places > 0 ? scaled.slice(scaled.length - places) : ''
  const isZero = /^0*$/.test(int + out)
  return { negative: p.negative && !isZero, int: int.replace(/^0+(?=\d)/, ''), frac: out }
}

export function formatMoney(value: string, currency = 'USD'): string {
  const r = round(value, 2)
  const body = `${group(r.int)}.${r.frac}`
  if (currency === 'USD') return `${r.negative ? '-' : ''}$${body}`
  return `${r.negative ? '-' : ''}${body} ${currency}`
}

export function formatQuantity(value: string): string {
  const p = parse(value)
  const frac = p.frac.replace(/0+$/, '')
  const int = p.int.replace(/^0+(?=\d)/, '')
  const isZero = /^0*$/.test(int + frac)
  return `${p.negative && !isZero ? '-' : ''}${group(int)}${frac ? `.${frac}` : ''}`
}

/** "0.4123" (a fraction) -> "41.2%" */
export function formatPercent(fraction: string): string {
  const p = parse(fraction)
  const frac = p.frac.padEnd(2, '0')
  const shifted = `${p.negative ? '-' : ''}${p.int}${frac.slice(0, 2)}.${frac.slice(2) || '0'}`
  const r = round(shifted, 1)
  return `${r.negative ? '-' : ''}${r.int}.${r.frac}%`
}

/** "50.06" (already a percentage) -> "50.1%" */
export function formatPct(percent: string): string {
  const r = round(percent, 1)
  return `${r.negative ? '-' : ''}${r.int}.${r.frac}%`
}

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

export function formatDate(iso: string | null): string {
  if (iso === null) return 'no date'
  const [y, m, d] = iso.split('-')
  return `${MONTHS[Number(m) - 1] ?? m} ${Number(d)}, ${y}`
}

export function formatMonth(iso: string): string {
  const [y, m] = iso.split('-')
  return `${MONTHS[Number(m) - 1] ?? m} ${y}`
}

/** Digit-string variants of a value as it might appear in raw statement text. */
export function rawTextCandidates(value: string): string[] {
  const p = parse(value)
  const frac = p.frac.replace(/0+$/, '')
  const int = p.int.replace(/^0+(?=\d)/, '')
  const out = new Set<string>()
  for (const places of [frac.length, 2, 3, 4]) {
    if (places < frac.length) continue
    const f = frac.padEnd(places, '0')
    for (const i of [group(int), int]) out.add(f ? `${i}.${f}` : i)
  }
  return [...out].sort((a, b) => b.length - a.length)
}

export function display(value: string, format: ValueFormat, currency = 'USD'): string {
  switch (format) {
    case 'money':
      return formatMoney(value, currency)
    case 'quantity':
      return formatQuantity(value)
    case 'date':
      return formatDate(value)
    case 'percent':
      return formatPct(value)
    default:
      return value
  }
}
