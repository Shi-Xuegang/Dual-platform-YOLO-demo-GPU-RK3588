const API_BASE = '/api'

async function parseApiResponse(response: Response): Promise<any> {
  const data = await response.json().catch(() => ({}))
  if (!response.ok || data?.status === 'error') {
    throw new Error(data?.message || data?.error || `请求失败（HTTP ${response.status}）`)
  }
  return data
}

export type HttpWatchConfig = {
  baseUrl: string
  relPath: string
  sinceDatetime: string
  line: string
  pollIntervalSec: number
  stableWaitSec: number
  retainHours: number
  maxUploadsGb: number
  allowForegroundInterrupt: boolean
  /** 待处理预览条数；0=全部 */
  previewLimit: number
}

export type HttpWatchStatus = {
  state: string
  message: string
  listUrl: string
  lastPollAt: string
  downloaded: number
  enqueued: number
  detectDone: number
  detectFailed: number
  skipped: number
  currentDownload: string
  processedProgress: string
  startedAt: string
  finishedAt: string
  errors: Array<{ file: string; message: string }>
  allowForegroundInterrupt?: boolean
  active?: boolean
  line?: string
  queue?: any
  lines?: Record<string, HttpWatchStatus>
  anyRunning?: boolean
  activeCount?: number
  activeLines?: string[]
}

export function fetchHttpWatchDirs(baseUrl: string, path = '', line?: string): Promise<any> {
  const q = new URLSearchParams()
  q.set('baseUrl', baseUrl || '')
  if (path) q.set('path', path)
  if (line) q.set('line', line)
  return fetch(`${API_BASE}/http-watch/dirs?${q.toString()}`).then(parseApiResponse)
}

export function fetchHttpWatchConfig(line?: string): Promise<any> {
  const q = line ? `?line=${encodeURIComponent(line)}` : ''
  return fetch(`${API_BASE}/http-watch/config${q}`).then(parseApiResponse)
}

export function saveHttpWatchConfig(cfg: Partial<HttpWatchConfig>): Promise<any> {
  return fetch(`${API_BASE}/http-watch/config`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(cfg),
  }).then(parseApiResponse)
}

export function previewHttpWatch(cfg: Partial<HttpWatchConfig>): Promise<any> {
  return fetch(`${API_BASE}/http-watch/preview`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(cfg),
  }).then(parseApiResponse)
}

export function startHttpWatch(cfg: Partial<HttpWatchConfig>): Promise<any> {
  return fetch(`${API_BASE}/http-watch/start`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(cfg),
  }).then(parseApiResponse)
}

/** 停单线传 line；停全部传 { all: true } 或不传 line */
export function stopHttpWatch(opts?: { line?: string; all?: boolean }): Promise<any> {
  const body: Record<string, any> = {}
  if (opts?.all) body.all = true
  else if (opts?.line) body.line = opts.line
  else body.all = true
  return fetch(`${API_BASE}/http-watch/stop`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  }).then(parseApiResponse)
}

export function fetchHttpWatchStatus(line?: string): Promise<any> {
  const q = line ? `?line=${encodeURIComponent(line)}` : ''
  return fetch(`${API_BASE}/http-watch/status${q}`).then(parseApiResponse)
}

/** 已处理进度改回与起始时间一致，并清空已处理标记 */
export function resetHttpWatchProgress(
  sinceDatetime?: string,
  line?: string
): Promise<any> {
  const body: Record<string, any> = {}
  if (sinceDatetime != null && sinceDatetime !== '') body.sinceDatetime = sinceDatetime
  if (line) body.line = line
  return fetch(`${API_BASE}/http-watch/reset-progress`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  }).then(parseApiResponse)
}

export function fetchOfflineQueueStatus(): Promise<any> {
  return fetch(`${API_BASE}/offline-queue/status`).then(parseApiResponse)
}

/** 停止共用离线检测队列；source 可选 usb / http_watch / http_watch:01，空则全部 */
export function stopOfflineQueue(source?: string): Promise<any> {
  const body =
    source != null && String(source).trim() !== ''
      ? { source: String(source).trim() }
      : {}
  return fetch(`${API_BASE}/offline-queue/stop`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  }).then(parseApiResponse)
}
