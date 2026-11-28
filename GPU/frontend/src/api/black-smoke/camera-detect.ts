const API_BASE = '/api'

async function parseApiResponse(response: Response): Promise<any> {
  const data = await response.json().catch(() => ({}))
  if (!response.ok || data?.status === 'error') {
    // 修复：停止/重置超时或启动失败时向页面抛出后端明细。
    throw new Error(
      data?.detail || data?.error || data?.message || `请求失败（HTTP ${response.status}）`
    )
  }
  return data
}

export function startCameraStream(nvrConfig: any): Promise<any> {
  return fetch(`${API_BASE}/camera/stream/start`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(nvrConfig)
  }).then(res => res.json())
}

export function stopCameraStream(streamId: string): Promise<any> {
  return fetch(`${API_BASE}/camera/stream/stop`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ stream_id: streamId })
  }).then(res => res.json())
}

/** 开始检测；可选绑定车牌流 plate_stream_id 与检测线 line */
export function startCameraDetect(
  streamId: string,
  taskId: string,
  plateStreamId?: string,
  line?: string
): Promise<any> {
  const controller = new AbortController()
  const timer = window.setTimeout(() => controller.abort(), 45000)
  return fetch(`${API_BASE}/camera/detect/start`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      stream_id: streamId,
      task_id: taskId,
      plate_stream_id: plateStreamId || '',
      line: line || ''
    }),
    signal: controller.signal
  })
    .then(parseApiResponse)
    .catch((err) => {
      if (err?.name === 'AbortError') {
        throw new Error('启动检测超时（45s），请查看后端日志是否卡在磁盘清理或模型加载')
      }
      throw err
    })
    .finally(() => {
      window.clearTimeout(timer)
    })
}

export function stopCameraDetect(taskId: string, streamId: string, reset = false): Promise<any> {
  return fetch(`${API_BASE}/camera/detect/stop`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ task_id: taskId, stream_id: streamId, reset })
  }).then(async (response) => {
    const data = await response.json().catch(() => ({}))
    // 启动卡在登记任务前时，重置会 404；此时仍应允许前端本地清理并刷新
    if (response.status === 404 && (data?.message || '').includes('任务不存在')) {
      return { status: 'ok', message: '任务不存在，已按本地重置处理' }
    }
    if (!response.ok || data?.status === 'error') {
      throw new Error(
        data?.detail || data?.error || data?.message || `请求失败（HTTP ${response.status}）`
      )
    }
    return data
  })
}

export function getCameraSnapshotUrl(streamId: string): string {
  return `${API_BASE}/camera/snapshot/${streamId}`
}

export function getCameraStreamInfo(streamId: string): Promise<any> {
  return fetch(`${API_BASE}/camera/configs/${streamId}`).then(res => res.json())
}

export function getCameraDetectStatus(taskId: string): Promise<any> {
  return fetch(`${API_BASE}/camera/detect/status/${taskId}`).then(res => res.json())
}

export function getCameraDetectResult(taskId: string): Promise<any> {
  return fetch(`${API_BASE}/camera/detect/result/${taskId}`).then(res => res.json())
}

export function getPlateOcrStatus(taskId?: string, streamId?: string): Promise<any> {
  const params = new URLSearchParams()
  if (taskId) params.set('task_id', taskId)
  if (streamId) params.set('stream_id', streamId)
  const q = params.toString() ? `?${params.toString()}` : ''
  return fetch(`${API_BASE}/plate/ocr-status${q}`).then(res => res.json())
}

/** 设置车牌 OCR 检测框（归一化 x,y,w,h ∈ [0,1]） */
export function setPlateRoi(
  streamId: string,
  roi: { x: number; y: number; w: number; h: number }
): Promise<any> {
  return fetch(`${API_BASE}/plate/roi`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ stream_id: streamId, roi })
  }).then(res => res.json())
}

export function getPlateRoi(streamId: string): Promise<any> {
  return fetch(`${API_BASE}/plate/roi?stream_id=${encodeURIComponent(streamId)}`)
    .then(res => res.json())
}
