import type { ExtractionMethod, Ref } from '../api/types'
import { display } from '../lib/format'
import { useSource, type ValueFormat } from '../source'

interface NumProps {
  testId: string
  refs: Ref[]
  fieldLabel: string
  subject: string
  value: string
  format: ValueFormat
  /** How the sources behind this value were read; any "llm" gets the violet mark. */
  methods: ExtractionMethod[]
  derived?: boolean
  currency?: string | undefined
  note?: string | undefined
  className?: string
}

/** A value that opens its source lines when clicked. */
export function Num({ testId, refs, fieldLabel, subject, value, format, methods, derived, currency, note, className }: NumProps) {
  const { open } = useSource()
  const shown = display(value, format, currency)
  const llm = methods.includes('llm')
  return (
    <button
      type="button"
      className={`num${derived ? ' derived' : ''}${className ? ` ${className}` : ''}`}
      data-testid={testId}
      data-method={llm ? 'llm' : 'rule'}
      data-derived={derived ? 'true' : undefined}
      data-value={value}
      data-refs={refs.join(' ')}
      aria-label={`${fieldLabel} ${shown}${derived ? ' (derived)' : ''}. Show source`}
      onClick={() =>
        open({
          refs,
          fieldLabel,
          subject,
          value,
          format,
          ...(currency ? { currency } : {}),
          ...(note ? { note } : {}),
        })
      }
    >
      {shown}
    </button>
  )
}
