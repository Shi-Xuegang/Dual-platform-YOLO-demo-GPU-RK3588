const API_BASE = '/api'

async function parseApiResponse(response: Response): Promise<any> {
  const data = await response.json().catch(() => ({}))
  if (!response.ok || data?.status === 'error') {
    throw new Error(data?.message || data?.error || `请求失败（HTTP ${response.status}）`)
  }
  return data
}

export type BatchOfflineConfig = {
  rootId: string
  subPath: string
  /** direct=点选目录即目标；ipFileNo=兼容旧 IP_文件号 */
  folderMode: 'direct' | 'ipFileNo' | string
  ip: string
  fileNo: string
  sinceDatetime: string
  line: string
  /** 默认 false：批量运行中禁止前台视频/摄像头启动 */
  allowForegroundInterrupt: boolean
  /** 本次只测前 N 个（mtime 升序）；0 表示全部 */
  limitCount: number
}

export type BatchVideoItem = {
  name: string
  stem: string
  path: string
  mtime: string
  mtimeTs: number
  sizeMb: number
}

export type BatchDirFolder = {
  name: string
  path: string
  mtime: string
}

export type BatchDirsResult = {
  rootId: string
  path: string
  parentPath: string
  folders: BatchDirFolder[]
}

export type BatchOfflineStatus = {
  state: 'idle' | 'running' | 'stopping' | string
  message: string
  folder: string
  total: number
  done: number
  failed: number
  skipped: number
  currentFile: string
  currentTaskId: string
  startedAt: string
  finishedAt: string
  errors: Array<{ file: string; message: string }>
  queue: string[]
  allowForegroundInterrupt?: boolean
  active?: boolean
}

export function fetchBatchRoots(): Promise<any> {
  return fetch(`${API_BASE}/batch-offline/roots`).then(parseApiResponse)
}

export function fetchBatchDirs(rootId: string, path = ''): Promise<any> {
  const q = new URLSearchParams()
  q.set('root', rootId || '')
  if (path) q.set('path', path)
  return fetch(`${API_BASE}/batch-offline/dirs?${q.toString()}`).then(parseApiResponse)
}

export function fetchBatchConfig(): Promise<any> {
  return fetch(`${API_BASE}/batch-offline/config`).then(parseApiResponse)
}

export function saveBatchConfig(cfg: Partial<BatchOfflineConfig>): Promise<any> {
  return fetch(`${API_BASE}/batch-offline/config`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(cfg),
  }).then(parseApiResponse)
}

export function previewBatch(cfg: Partial<BatchOfflineConfig>): Promise<any> {
  return fetch(`${API_BASE}/batch-offline/preview`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(cfg),
  }).then(parseApiResponse)
}

export function startBatch(cfg: Partial<BatchOfflineConfig>): Promise<any> {
  return fetch(`${API_BASE}/batch-offline/start`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(cfg),
  }).then(parseApiResponse)
}

export function stopBatch(): Promise<any> {
  return fetch(`${API_BASE}/batch-offline/stop`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({}),
  }).then(parseApiResponse)
}

export function fetchBatchStatus(): Promise<any> {
  return fetch(`${API_BASE}/batch-offline/status`).then(parseApiResponse)
}
