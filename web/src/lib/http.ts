/** fetch wrapper: same-origin cookies, the CSRF header on writes (D-41), JSON in and out.
 * A 401 anywhere tells the app the session is gone (Root shows the login page). */

export class ApiError extends Error {
  readonly status: number
  /** The server's own message (e.g. "Invalid email or password."), without the status code. */
  readonly detail: string

  constructor(status: number, detail: string) {
    super(`${status} ${detail}`.trim())
    this.status = status
    this.detail = detail
  }
}

export function errorText(e: unknown): string {
  return e instanceof ApiError ? e.detail : e instanceof Error ? e.message : String(e)
}

export const UNAUTHORIZED_EVENT = 'ledger:unauthorized'

export function csrfToken(): string | null {
  const m = document.cookie.match(/(?:^|;\s*)ledger_csrf=([^;]+)/)
  return m ? decodeURIComponent(m[1]!) : null
}

export type Param = string | number | boolean | undefined | null | string[]

export function withQuery(path: string, params: Record<string, Param> = {}): string {
  const qs = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) {
    if (v === undefined || v === null || v === '') continue
    if (Array.isArray(v)) v.forEach((x) => qs.append(k, x))
    else qs.set(k, String(v))
  }
  const q = qs.toString()
  return q ? `${path}?${q}` : path
}

export async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const headers: Record<string, string> = { Accept: 'application/json' }
  const init: RequestInit = { method, headers, credentials: 'same-origin' }
  if (method !== 'GET') {
    const csrf = csrfToken()
    if (csrf) headers['X-Ledger-CSRF'] = csrf
  }
  if (body instanceof FormData) init.body = body
  else if (body !== undefined) {
    headers['Content-Type'] = 'application/json'
    init.body = JSON.stringify(body)
  }
  const res = await fetch(path, method === 'GET' ? { headers, credentials: 'same-origin' } : init)
  if (!res.ok) {
    let detail = res.statusText
    try {
      const b = (await res.json()) as { detail?: unknown }
      if (typeof b.detail === 'string') detail = b.detail
    } catch {
      /* body was not JSON */
    }
    if (res.status === 401 && !path.startsWith('/api/auth/')) window.dispatchEvent(new Event(UNAUTHORIZED_EVENT))
    throw new ApiError(res.status, detail)
  }
  if (res.status === 204) return undefined as T
  return (await res.json()) as T
}
