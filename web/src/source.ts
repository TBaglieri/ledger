import { createContext, useContext } from 'react'
import type { Ref } from './api/types'

export type ValueFormat = 'money' | 'quantity' | 'date' | 'percent' | 'text'

/** A clicked value (or a whole record, when `fieldLabel` is null) whose sources should be shown. */
/** A source line that isn't a stored record (e.g. a section the LLM fallback couldn't extract). */
export interface InlineSource {
  ref: string
  source_file: string
  page: number | null
  line_or_row: number | null
  raw_text: string
  /** "not_extracted" when no parser produced records from this text. */
  method: 'rule' | 'llm' | 'not_extracted'
}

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
  /** Source lines given directly instead of fetched by ref. */
  inline?: InlineSource[]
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
