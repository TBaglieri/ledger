import { describe, expect, it } from 'vitest'
import { formatDate, formatMoney, formatPct, formatPercent, formatQuantity } from './format'

describe('formatMoney', () => {
  it('adds grouping and two decimals', () => {
    expect(formatMoney('30000.00')).toBe('$30,000.00')
    expect(formatMoney('6.25')).toBe('$6.25')
    expect(formatMoney('0')).toBe('$0.00')
  })

  it('shows negatives with a leading minus', () => {
    expect(formatMoney('-11404.80')).toBe('-$11,404.80')
    expect(formatMoney('-0.03')).toBe('-$0.03')
  })

  it('rounds half away from zero without floating point', () => {
    expect(formatMoney('1.005')).toBe('$1.01')
    expect(formatMoney('-1.005')).toBe('-$1.01')
    expect(formatMoney('1.004999')).toBe('$1.00')
    expect(formatMoney('9999999999999999.995')).toBe('$10,000,000,000,000,000.00')
  })

  it('does not print -$0.00', () => {
    expect(formatMoney('-0.001')).toBe('$0.00')
  })

  it('omits the symbol for other currencies and appends the code', () => {
    expect(formatMoney('-1.50', 'EUR')).toBe('-1.50 EUR')
  })
})

describe('formatQuantity', () => {
  it('trims trailing zeros but keeps precision', () => {
    expect(formatQuantity('40')).toBe('40')
    expect(formatQuantity('0.0500')).toBe('0.05')
    expect(formatQuantity('-0.05')).toBe('-0.05')
    expect(formatQuantity('1234.5')).toBe('1,234.5')
    expect(formatQuantity('0.00000001')).toBe('0.00000001')
  })
})

describe('formatPercent', () => {
  it('turns a fraction string into a percentage', () => {
    expect(formatPercent('0.4123')).toBe('41.2%')
    expect(formatPercent('1')).toBe('100.0%')
    expect(formatPercent('-0.0026')).toBe('-0.3%')
  })
})

describe('formatDate', () => {
  it('formats ISO dates without timezone drift', () => {
    expect(formatDate('2026-01-31')).toBe('Jan 31, 2026')
    expect(formatDate('2026-06-01')).toBe('Jun 1, 2026')
  })
})

describe('formatPct', () => {
  it('rounds an already-percent string to one decimal', () => {
    expect(formatPct('50.06')).toBe('50.1%')
    expect(formatPct('100.00')).toBe('100.0%')
    expect(formatPct('-0.04')).toBe('0.0%')
  })
})
