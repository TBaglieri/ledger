import { request } from '../lib/http'

export interface Me {
  id: number
  email: string
}

export interface McpToken {
  id: number
  label: string
  created_at: string
  last_used_at: string | null
}

export interface LinkedSource {
  id: number
  kind: 'solana' | 'snaptrade'
  label: string
  address: string | null
  status: string
  created_at: string
  last_synced_at: string | null
  last_error: string | null
  portal_url?: string | null
}

export interface SyncResult {
  status: 'ok' | 'error'
  source_file: string | null
  transactions: number
  holdings: number
  error: string | null
}

export interface UploadResult {
  name: string
  status: 'loaded' | 'duplicate' | 'rejected'
  reason: string | null
  source_file: string | null
  transactions: number
  holdings: number
  issues: number
}

export const account = {
  me: () => request<Me>('GET', '/api/auth/me'),
  login: (email: string, password: string) => request<Me>('POST', '/api/auth/login', { email, password }),
  register: (email: string, password: string) => request<Me>('POST', '/api/auth/register', { email, password }),
  logout: () => request<void>('POST', '/api/auth/logout'),
  changePassword: (old: string, next: string) => request<void>('POST', '/api/auth/change-password', { old, new: next }),
  deleteAccount: (password: string) => request<void>('DELETE', '/api/auth/account', { password }),
  tokens: () => request<McpToken[]>('GET', '/api/mcp-tokens'),
  createToken: (label: string) => request<{ id: number; label: string; token: string }>('POST', '/api/mcp-tokens', { label }),
  deleteToken: (id: number) => request<void>('DELETE', `/api/mcp-tokens/${id}`),
  linked: () => request<LinkedSource[]>('GET', '/api/linked'),
  addSolana: (address: string, label: string) =>
    request<LinkedSource>('POST', '/api/linked', { kind: 'solana', address, label: label || undefined }),
  addSnapTrade: (label: string) => request<LinkedSource>('POST', '/api/linked', { kind: 'snaptrade', label: label || undefined }),
  sync: (id: number) => request<SyncResult>('POST', `/api/linked/${id}/sync`),
  unlink: (id: number) => request<void>('DELETE', `/api/linked/${id}`),
  upload: (files: File[]) => {
    const form = new FormData()
    files.forEach((f) => form.append('files', f))
    return request<UploadResult[]>('POST', '/api/uploads', form)
  },
}
