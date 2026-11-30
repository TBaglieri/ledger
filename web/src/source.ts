import { createContext, useContext } from 'react'
import type { RecordKind } from './api/types'

export type ValueFormat = 'money' | 'quantity' | 'date' | 'text'

/** A clicked number (or a whole record, when `field` is null) whose source should be shown. */
export interface SourceTarget {
  kind: RecordKind
  id: number
  field: string | null
  fieldLabel: string | null
  value: string | null
  format: ValueFormat
  currency?: string
}

export interface RecordRef {
  kind: RecordKind
  id: number
}

export interface SourceContextValue {
  open: (target: SourceTarget) => void
  /** The record the user jumped to from the issues panel; tables highlight and scroll to it. */
  focus: RecordRef | null
}

export const SourceContext = createContext<SourceContextValue>({
  open: () => {},
  focus: null,
})

export function useSource(): SourceContextValue {
  return useContext(SourceContext)
}
