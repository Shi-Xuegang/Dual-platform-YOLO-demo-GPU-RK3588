import { getAuthToken } from '@/utils/black-smoke/auth-session'
import { AuthExpiredError, isAuthExpiredMessage } from '@/api/black-smoke/system-config'

export type PlatformId = 'gpu' | 'rk3588'

export interface PlatformStatus {
  platform: PlatformId | null
  configured: boolean
  busy: boolean
  busyReason?: string
  canSwitch: boolean
  allowed: PlatformId[]
}

function authHeaders(): Record<string, string> {
  const token = getAuthToken() || ''
  const headers: Record<string, string> = { 'Content-Type': 'application/json' }
  if (token) {
    headers.Authorization = `Bearer ${token}`
  }
  return headers
}

async function parseJson(res: Response) {
  const data = await res.json().catch(() => ({} as Record<string, any>))
  const message = data?.message || (!res.ok ? `HTTP ${res.status}` : '')
  if (res.status === 401 || isAuthExpiredMessage(message)) {
    throw new AuthExpiredError(message || '未登录或登录已失效')
  }
  if (!res.ok && !data?.message && !data?.status) {
    return { status: 'error', message: `HTTP ${res.status}`, httpStatus: res.status }
  }
  return { ...data, httpStatus: res.status }
}

export function getPlatformStatus(): Promise<{
  status: string
  data?: PlatformStatus
  message?: string
}> {
  return fetch('/api/system/platform', { headers: authHeaders() }).then(parseJson)
}

export function setPlatform(platform: PlatformId): Promise<{
  status: string
  data?: PlatformStatus
  message?: string
  httpStatus?: number
}> {
  return fetch('/api/system/platform', {
    method: 'PUT',
    headers: authHeaders(),
    body: JSON.stringify({ platform }),
  }).then(parseJson)
}
