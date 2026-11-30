import type { ExtractionMethod, RecordKind } from '../api/types'
import { display } from '../lib/format'
import { useSource, type ValueFormat } from '../source'

interface NumProps {
  testId: string
  kind: RecordKind
  id: number
  field: string
  fieldLabel: string
  value: string
  format: ValueFormat
  method: ExtractionMethod
  currency?: string
  className?: string
}

/** A value that opens its source when clicked. */
export function Num({ testId, kind, id, field, fieldLabel, value, format, method, currency, className }: NumProps) {
  const { open } = useSource()
  const shown = display(value, format, currency)
  const negative = format !== 'date' && value.trim().startsWith('-')
  return (
    <button
      type="button"
      className={`num${negative ? ' neg' : ''}${className ? ` ${className}` : ''}`}
      data-testid={testId}
      data-method={method}
      data-value={value}
      aria-label={`${fieldLabel} ${shown}. Show source`}
      onClick={() =>
        open({ kind, id, field, fieldLabel, value, format, ...(currency ? { currency } : {}) })
      }
    >
      {shown}
    </button>
  )
}
