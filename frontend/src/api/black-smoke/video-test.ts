const API_BASE = '/api'

async function parseApiResponse(response: Response): Promise<any> {
  const data = await response.json().catch(() => ({}))
  if (!response.ok || data?.status === 'error') {
    // 修复：保留后端 error/detail，避免 HTTP 500 被误判为启动成功。
    throw new Error(
      data?.detail || data?.error || data?.message || `请求失败（HTTP ${response.status}）`
    )
  }
  return data
}

export type UploadVideoResult = {
  taskId: string
  videoName: string
  duration: number
  fps?: number
  videoFps?: number
  plate?: string
  plateColor?: string
}

export type UploadProgressInfo = {
  /** 0～100：字节已发完但未收到响应时为 99，成功后为 100 */
  percent: number
  /** sending=传字节中；processing=服务端落盘/读视频信息 */
  phase: 'sending' | 'processing' | 'done'
}

/** 可中止的上传 Promise（重置时 xhr.abort） */
export type AbortableUpload = Promise<UploadVideoResult> & { abort: () => void }

/** 上传视频（XHR，可回报进度；大文件默认 30 分钟超时；支持 abort） */
export function uploadVideo(
  file: File,
  onProgress?: (info: UploadProgressInfo) => void
): AbortableUpload {
  let xhrRef: XMLHttpRequest | null = null
  const promise = new Promise<UploadVideoResult>((resolve, reject) => {
    const formData = new FormData()
    formData.append('file', file)
    const xhr = new XMLHttpRequest()
    xhrRef = xhr
    xhr.open('POST', `${API_BASE}/video/upload`)
    xhr.timeout = 30 * 60 * 1000

    xhr.upload.onprogress = (e) => {
      if (!e.lengthComputable || e.total <= 0) return
      const pct = Math.min(99, Math.round((e.loaded / e.total) * 100))
      onProgress?.({ percent: pct, phase: pct >= 99 ? 'processing' : 'sending' })
    }
    xhr.upload.onload = () => {
      // 字节已全部发出，等待服务端写盘 + OpenCV 读元数据
      onProgress?.({ percent: 99, phase: 'processing' })
    }

    xhr.onload = () => {
      const text = xhr.responseText || ''
      let data: any
      try {
        data = JSON.parse(text)
      } catch {
        const hint = text.trim().startsWith('<')
          ? `上传接口返回了网页而不是 JSON（HTTP ${xhr.status}）。请确认后端已重启。`
          : (text.slice(0, 180) || `上传失败（HTTP ${xhr.status}）`)
        reject(new Error(hint))
        return
      }
      if (xhr.status < 200 || xhr.status >= 300 || !data || data.status === 'error' || !data.task_id) {
        reject(new Error(data?.message || data?.error || `视频上传失败（HTTP ${xhr.status}）`))
        return
      }
      onProgress?.({ percent: 100, phase: 'done' })
      const fps = data.fps != null ? Number(data.fps) : undefined
      resolve({
        taskId: data.task_id,
        videoName: data.video_name,
        duration: data.duration || 0,
        fps,
        videoFps: data.video_fps != null ? Number(data.video_fps) : fps,
        plate: data.plate || '',
        plateColor: data.plate_color || ''
      })
    }
    xhr.onerror = () => {
      reject(new Error('网络中断，上传失败（请检查本机到服务器的局域网连接）'))
    }
    xhr.ontimeout = () => {
      reject(new Error('上传超时（视频过大或链路过慢，请压缩后重试或改用有线网）'))
    }
    xhr.onabort = () => {
      reject(new Error('上传已取消'))
    }
    xhr.send(formData)
  }) as AbortableUpload
  promise.abort = () => {
    try {
      xhrRef?.abort()
    } catch {
      /* ignore */
    }
  }
  return promise
}

/** 服务器选片：可浏览的根目录（含 U 盘诊断） */
export function listServerVideoRoots(): Promise<{
  roots: { id: string; label: string }[]
  usbHint?: string
}> {
  return fetch(`${API_BASE}/video/server-roots`)
    .then(res => res.json())
    .then(data => {
      if (data?.status !== 'ok') throw new Error(data?.message || '获取服务器目录失败')
      return {
        roots: Array.isArray(data.data) ? data.data : [],
        usbHint: data?.usb?.hint || ''
      }
    })
}

export type ServerMediaEntry = {
  kind: 'dir' | 'file'
  name: string
  path: string
  root: string
  sizeMb: number | string
  mtime: string
}

/** 与页面 ServerPick 命名一致 */
export type ServerPickEntry = ServerMediaEntry

/** 服务器选片：列出某目录（可含子路径）下的文件夹 + 视频 */
export function listServerVideos(
  root: string,
  path = ''
): Promise<{
  root: string
  label: string
  path: string
  entries: ServerMediaEntry[]
  folders: ServerMediaEntry[]
  files: ServerMediaEntry[]
  charsetHint?: string
}> {
  const q = new URLSearchParams({ root })
  if (path) q.set('path', path)
  return fetch(`${API_BASE}/video/server-list?${q.toString()}`)
    .then(res => res.json())
    .then(data => {
      if (data?.status !== 'ok') throw new Error(data?.message || '列出服务器视频失败')
      return data.data
    })
}

/** U 盘按 UTF-8 重新挂载（修复中文名 ??；服务器需免密 sudo） */
export function remountUsbUtf8(path = ''): Promise<{ ok: boolean; message: string }> {
  return fetch(`${API_BASE}/video/usb-remount-utf8`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(path ? { path } : {})
  })
    .then(res => res.json())
    .then(data => ({
      ok: data?.status === 'ok' || data?.ok === true,
      message: data?.message || (data?.status === 'ok' ? '已重新挂载' : '重挂失败')
    }))
}

/** 服务器选片：选定文件创建检测任务（path 可为子目录/文件.mp4） */
export function selectServerVideo(
  root: string,
  pathOrName: string
): Promise<UploadVideoResult & { previewUrl?: string }> {
  return fetch(`${API_BASE}/video/server-select`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ root, path: pathOrName, name: pathOrName })
  })
    .then(res => res.json())
    .then(data => {
      if (!data || data.status === 'error' || !data.task_id) {
        throw new Error(data?.message || data?.error || '服务器选片失败')
      }
      const fps = data.fps != null ? Number(data.fps) : undefined
      return {
        taskId: data.task_id,
        videoName: data.video_name,
        duration: data.duration || 0,
        fps,
        videoFps: data.video_fps != null ? Number(data.video_fps) : fps,
        previewUrl: data.preview_url || `/api/video/source/${data.task_id}`,
        plate: '',
        plateColor: ''
      }
    })
}

/** 从已上传视频抽帧识别车牌（同一结果需达确认次数才返回 plate；可 signal 中止） */
export function extractPlateFromVideo(
  taskId: string,
  signal?: AbortSignal
): Promise<{
  plate: string
  plateColor: string
  source: string
  samples: number
  hits: number
  reason: string
}> {
  return fetch(`${API_BASE}/video/extract-plate`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ task_id: taskId }),
    signal
  })
    .then(async (res) => {
      const data = await res.json().catch(() => ({} as Record<string, any>))
      if (!res.ok || data?.status === 'error') {
        const msg = data?.message || data?.detail || `车牌识别失败（HTTP ${res.status}）`
        throw new Error(msg)
      }
      const d = data?.data || {}
      return {
        plate: d.plate || '',
        plateColor: d.plateColor || d.plate_color || '',
        source: d.source || '',
        samples: d.samples || 0,
        hits: d.hits || 0,
        reason: d.reason || ''
      }
    })
}

// 开始检测
export function startDetect(
  taskId: string,
  startTime: number = 0,
  line?: string
): Promise<{ taskId: string }> {
  return fetch(`${API_BASE}/detection/start`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      task_id: taskId,
      start_time: startTime,
      line: line || ''
    })
  }).then(parseApiResponse)
    .then(data => ({ taskId: data.task_id || taskId }))
}

// 停止检测
export function stopDetect(taskId: string, reset = false): Promise<any> {
  return fetch(`${API_BASE}/detection/stop`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ task_id: taskId, reset })
  }).then(parseApiResponse)
}

// 暂停检测（线程挂起，不结束任务）
export function pauseDetect(taskId: string): Promise<any> {
  return fetch(`${API_BASE}/detection/pause`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ task_id: taskId })
  }).then(parseApiResponse)
}

// 继续检测
export function resumeDetect(taskId: string): Promise<any> {
  return fetch(`${API_BASE}/detection/resume`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ task_id: taskId })
  }).then(parseApiResponse)
}

// 查询检测状态
export function getDetectStatus(taskId: string): Promise<any> {
  return fetch(`${API_BASE}/detection/status/${taskId}`)
    .then(res => res.json())
    .then(data => {
      // 后端返回: { status: "ok", data: { status: "running", progress: 50, ... } }
      if (data && data.data) {
        return data.data
      }
      return { status: data?.status || 'unknown', progress: 0 }
    })
}

// 获取检测结果
export function getDetectResult(taskId: string): Promise<any> {
  return fetch(`${API_BASE}/detection/result/${taskId}`)
    .then(res => res.json())
    .then(data => {
      // 后端返回: { status: "ok", data: { ringelmann_level, evidence_frames, clip_video_url, result_video_url, ... } }
      if (data && data.data) {
        const d = data.data
        return {
          status: 'ok',
          ringelmannLevel: d.ringelmann_level,
          smokeFrames: d.smoke_frames,
          evidenceFrames: d.evidence_frames || [],
          clipVideoUrl: d.clip_video_url || '',
          resultVideoUrl: d.result_video_url || '',
          detectionStats: d.detection_stats || {},
          evidenceClipUrl: d.evidence_clip_url || '',
          evidenceBestLevel: d.evidence_best_level || 0,
          clipStartSec: d.clip_start_sec,
          clipEndSec: d.clip_end_sec,
          clipDurationSec: d.clip_duration_sec,
          videoName: d.video_name,
          fps: d.fps,
          videoFps: d.video_fps ?? d.fps,
          detectFps: d.detect_fps,
          inferFps: d.infer_fps ?? d.detect_fps,
          readabilityStatus: d.readability_status || d.readability?.readabilityStatus || '',
          readabilityLabel: d.readability_label || d.readability?.readabilityLabel || '',
          readability: d.readability || {},
          reportId: d.report_id,
          plate: d.plate || '',
          plateColor: d.plate_color || '',
          taskId
        }
      }
      return { status: data?.status || 'error', message: data?.message || '未知错误' }
    })
}

// 获取黑烟帧列表
export function getSmokeFrames(taskId: string): Promise<any> {
  return fetch(`${API_BASE}/detection/frames/${taskId}`).then(res => res.json())
}

// 获取证据帧
export function getEvidenceFrames(taskId: string): Promise<any> {
  return fetch(`${API_BASE}/detection/evidence/${taskId}`).then(res => res.json())
}

// 获取视频片段
export function getClipVideoUrl(taskId: string): string {
  return `${API_BASE}/detection/clip/${taskId}`
}

// 提交上报（兼容 report_id / task_id；后端缺任一则失败）
export function submitReport(reportData: any): Promise<{ reportId: string; status: string; message?: string }> {
  const body = {
    report_id: reportData.reportId || reportData.report_id || undefined,
    task_id: reportData.taskId || reportData.task_id || '',
    report_data: reportData
  }
  return fetch(`${API_BASE}/report/submit`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body)
  }).then(res => res.json())
    .then(data => {
      if (data.status === 'ok') {
        return { reportId: data.report_id, status: 'success' }
      }
      return {
        reportId: '',
        status: 'failed',
        message: data.message || '上报失败'
      }
    })
}

// 模拟接口（Mock 降级）
export const mockApi = {
  async uploadVideo(file: File) {
    await new Promise(r => setTimeout(r, 800))
    return {
      taskId: `task_${Date.now()}`,
      videoName: file.name,
      duration: 6 + Math.random() * 10
    }
  },
  async startDetect(taskId: string, startTime: number = 0) {
    return { taskId }
  },
  async stopDetect(taskId: string) {
    await new Promise(r => setTimeout(r, 500))
    return { ringelmannLevel: Math.floor(Math.random() * 4) + 1 }
  },
  async getDetectStatus(taskId: string) {
    return { status: 'idle', progress: 0 }
  },
  async getDetectResult(taskId: string) {
    return { ringelmannLevel: 0, smokeFrames: [] }
  },
  async getSmokeFrames(taskId: string) {
    return []
  },
  async getEvidenceFrames(taskId: string) {
    return []
  },
  async submitReport(reportData: any) {
    await new Promise(r => setTimeout(r, 2000))
    return { reportId: `report_${Date.now()}` }
  }
}

// 自动检测后端是否可用
export async function isBackendAvailable(): Promise<boolean> {
  try {
    const res = await fetch(`${API_BASE}/config/yolo`, { method: 'GET' })
    return res.ok
  } catch {
    return false
  }
}

// 保存车牌信息（务必传 taskId，避免后端把车牌写到其它历史任务）
export async function savePlateInfo(
  mode: 'video' | 'camera',
  plate: string,
  plateColor: string,
  taskId?: string | string[],
): Promise<{ code: number; msg: string }> {
  const body: Record<string, unknown> = { mode, plate, plateColor }
  const ids = (Array.isArray(taskId) ? taskId : taskId ? [taskId] : [])
    .map((x) => String(x || '').trim())
    .filter(Boolean)
  if (ids.length === 1) {
    body.task_id = ids[0]
  } else if (ids.length > 1) {
    body.task_id = ids[0]
    body.task_ids = ids
  }
  try {
    const res = await fetch(`${API_BASE}/plate/save`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body)
    })
    const data = await res.json().catch(() => null)
    if (data && typeof data.code === 'number') return data
    if (!res.ok) return { code: -1, msg: `保存失败(HTTP ${res.status})` }
    return { code: -1, msg: '保存失败' }
  } catch {
    return { code: -1, msg: '保存失败' }
  }
}

// 加载车牌信息
export async function loadPlateInfo(mode: 'video' | 'camera'): Promise<{ plate: string; plateColor: string }> {
  try {
    const res = await fetch(`${API_BASE}/plate/load?mode=${mode}`)
    const data = await res.json()
    // 兼容 { plate, plateColor } 与 { code, data: { plate, plateColor } }
    if (data?.data && typeof data.data === 'object') {
      return {
        plate: data.data.plate || '',
        plateColor: data.data.plateColor || ''
      }
    }
    return {
      plate: data?.plate || '',
      plateColor: data?.plateColor || ''
    }
  } catch {
    return { plate: '', plateColor: '' }
  }
}
