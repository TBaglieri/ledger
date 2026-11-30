import { createContext, useContext } from 'react'
import type { Ref } from './api/types'

export type ValueFormat = 'money' | 'quantity' | 'date' | 'percent' | 'text'

/** A clicked value (or a whole record, when `fieldLabel` is null) whose sources should be shown. */
export interface SourceTarget {
  /** Source lines behind the value; the first is the primary one. */
  refs: Ref[]
  /** What was clicked, e.g. "Amount". Null when opening a whole record. */
  fieldLabel: string | null
  /** What it belongs to, e.g. "transaction #12" or "BTC in Tidewater Coin TDW-6620". */
  subject: string
  value: string | null
  format: ValueFormat
  currency?: string
  /** How the value was obtained when it isn't read off one line (derived values). */
  note?: string
}

export interface SourceContextValue {
  open: (target: SourceTarget) => void
  /** The record the user jumped to from the issues panel; tables highlight and scroll to it. */
  focus: Ref | null
}

export const SourceContext = createContext<SourceContextValue>({ open: () => {}, focus: null })

export function useSource(): SourceContextValue {
  return useContext(SourceContext)
}
