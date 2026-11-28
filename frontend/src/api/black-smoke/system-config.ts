import { getAuthToken } from '@/utils/black-smoke/auth-session'

const API_BASE = '/api/system/config'

export class AuthExpiredError extends Error {
  constructor(message = '未登录或登录已失效') {
    super(message)
    this.name = 'AuthExpiredError'
  }
}

export function isAuthExpiredMessage(msg: unknown): boolean {
  const s = String(msg || '')
  return s.includes('未登录') || s.includes('登录已失效')
}

function authHeaders(): Record<string, string> {
  // 内存会话；刷新后为空，需重新登录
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
    return { status: 'error', message: `HTTP ${res.status}` }
  }
  return data
}

export function getSystemConfig(): Promise<any> {
  return fetch(API_BASE, { headers: authHeaders() }).then(parseJson)
}

export type RuntimeFeatures = {
  plateRecognitionEnabled?: boolean
  maxInferConcurrent?: number
  /** 启用检测线数量（= maxInferConcurrent，1～6） */
  detectLineCount?: number
  detectLines?: string[]
  rknnLoadMode?: string
  detectEnabled?: boolean
  detectMode?: string
  defaultFxfs?: string
  videoJc020Async?: boolean
  videoJobWaitSec?: number
  videoDetectTimeoutSec?: number
  nvrPlayback?: {
    maxDurationSec?: number
    downloadTimeoutSec?: number
  }
}

/** 运行时功能/并发（无需管理员）；供摄像头检测 / HTTP 监视 / 视频测试页读取 */
export function getRuntimeFeatures(): Promise<{
  status: string
  data?: RuntimeFeatures
  message?: string
}> {
  return fetch('/api/config/features', { headers: authHeaders() }).then(parseJson)
}

export function saveRuntimeFeatures(body: Partial<RuntimeFeatures>): Promise<{
  status: string
  data?: RuntimeFeatures
  message?: string
}> {
  return fetch('/api/config/features', {
    method: 'POST',
    headers: authHeaders(),
    body: JSON.stringify(body || {}),
  }).then(parseJson)
}

export function saveSystemConfig(body: Record<string, any>): Promise<any> {
  return fetch(API_BASE, {
    method: 'POST',
    headers: authHeaders(),
    body: JSON.stringify(body),
  }).then(parseJson)
}

export function testVehicleEndpoints(body: {
  target?: 'results' | 'upload' | 'both'
  resultsUrl?: string
  uploadUrl?: string
  timeoutSec?: number
}): Promise<any> {
  return fetch(`${API_BASE}/test-vehicle`, {
    method: 'POST',
    headers: authHeaders(),
    body: JSON.stringify(body || {}),
  }).then(parseJson)
}

export function testMysqlConnection(): Promise<any> {
  return fetch(`${API_BASE}/test-mysql`, {
    method: 'POST',
    headers: authHeaders(),
    body: '{}',
  }).then(parseJson)
}

export function getOutputsDisk(): Promise<any> {
  return fetch(`${API_BASE}/disk`, { headers: authHeaders() }).then(parseJson)
}

export function cleanupOutputs(retainDays?: number): Promise<any> {
  const body: Record<string, any> = {}
  if (retainDays != null) body.retainDays = retainDays
  return fetch(`${API_BASE}/cleanup-outputs`, {
    method: 'POST',
    headers: authHeaders(),
    body: JSON.stringify(body),
  }).then(parseJson)
}
