import { useEffect, useEffectEvent, useState } from 'react'

export interface AsyncState<T> {
  loading: boolean
  /** Latest successful data; kept while a new key loads so the UI doesn't flash empty. */
  data: T | undefined
  error: Error | undefined
}

interface Settled<T> {
  key: string
  data?: T
  error?: Error
}

/** Runs `load` whenever `key` changes. Results from stale keys are ignored. */
export function useAsync<T>(key: string, load: () => Promise<T>): AsyncState<T> {
  const [settled, setSettled] = useState<Settled<T> | null>(null)
  const run = useEffectEvent(load)

  useEffect(() => {
    let cancelled = false
    run().then(
      (data) => {
        if (!cancelled) setSettled({ key, data })
      },
      (err: unknown) => {
        if (!cancelled) setSettled({ key, error: err instanceof Error ? err : new Error(String(err)) })
      },
    )
    return () => {
      cancelled = true
    }
  }, [key])

  const current = settled?.key === key
  return {
    loading: !current,
    data: settled?.data,
    error: current ? settled.error : undefined,
  }
}
