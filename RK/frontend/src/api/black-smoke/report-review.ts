const API_BASE = '/api'

export interface ReportListParams {
  page?: number
  page_size?: number
  date_start?: string
  date_end?: string
  vlpn?: string
  detect_method?: string
  review_status?: string
  report_status?: string
  push_status?: string
  jcxbh?: string
}

export interface ReportListResult {
  total: number
  page: number
  page_size: number
  records: any[]
}

/** 分页查询上报记录 */
export function getReportList(params?: ReportListParams): Promise<any> {
  const query = new URLSearchParams()
  if (params) {
    for (const [key, value] of Object.entries(params)) {
      if (value !== undefined && value !== null && value !== '') {
        query.set(key, String(value))
      }
    }
  }
  const qs = query.toString()
  return fetch(`${API_BASE}/report/list${qs ? '?' + qs : ''}`).then(res => res.json())
}

/** 获取单条上报记录详情 */
export function getReportDetail(reportId: number): Promise<any> {
  return fetch(`${API_BASE}/report/detail/${reportId}`).then(res => res.json())
}

/** 人工复核 */
export function reviewReport(reportId: number, action: 'correct' | 'incorrect', reason?: string): Promise<any> {
  const controller = new AbortController()
  const timer = window.setTimeout(() => controller.abort(), 20000)
  return fetch(`${API_BASE}/report/review/${reportId}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ action, reason: reason || '' }),
    signal: controller.signal
  })
    .then(async (res) => {
      const data = await res.json().catch(() => ({} as Record<string, any>))
      if (!res.ok && !data?.status) {
        return { status: 'error', message: `复核失败（HTTP ${res.status}）` }
      }
      return data
    })
    .catch((err) => {
      if (err?.name === 'AbortError') {
        return { status: 'error', message: '复核超时（20s），请重试；若反复超时请重启后端服务' }
      }
      throw err
    })
    .finally(() => {
      window.clearTimeout(timer)
    })
}

/** 删除上报记录（仅去台账，不删磁盘） */
export function deleteReport(reportId: number): Promise<any> {
  return fetch(`${API_BASE}/report/delete/${reportId}`, {
    method: 'DELETE'
  }).then(res => res.json())
}

/** 批量删除上报记录（仅去台账，不删磁盘） */
export function deleteReportsBatch(ids: number[]): Promise<any> {
  return fetch(`${API_BASE}/report/delete-batch`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ids })
  }).then(res => res.json())
}

/** 导出一期试验包 ZIP */
export function exportTrialReport(reportId: number): Promise<Blob> {
  return fetch(`${API_BASE}/report/export/${reportId}?format=json`).then(res => {
    if (!res.ok) throw new Error('导出失败')
    return res.blob()
  })
}

/** 在浏览器中打开试验归档 HTML（无需解压） */
export function openTrialArchiveHtml(reportId: number) {
  window.open(`${API_BASE}/report/export/${reportId}?format=html`, '_blank')
}

/** 获取复核样本库（错误 / 正确） */
export function getErrorSamples(reviewStatus: 'incorrect' | 'correct' = 'incorrect'): Promise<any> {
  const qs = new URLSearchParams({ review_status: reviewStatus })
  return fetch(`${API_BASE}/report/error-samples?${qs.toString()}`).then(res => res.json())
}

/** 批量下载复核样本（ZIP） */
export function downloadErrorSamples(
  ids: number[],
  reviewStatus?: 'incorrect' | 'correct'
): Promise<Blob> {
  return fetch(`${API_BASE}/report/error-samples/download`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      ids,
      ...(reviewStatus ? { review_status: reviewStatus } : {})
    })
  }).then(res => {
    if (!res.ok) throw new Error('下载失败')
    return res.blob()
  })
}

/** 获取上报记录总数 */
export function getReportCount(): Promise<any> {
  return fetch(`${API_BASE}/report/count`).then(res => res.json())
}

/** 手动触发上报（模拟上报成功） */
export function submitReport(reportId: number): Promise<any> {
  return fetch(`${API_BASE}/report/submit`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ report_id: reportId })
  }).then(res => res.json())
}

/** 把后端 camelCase 记录规范成弹窗可用字段（兼容旧 snake_case） */
export function normalizeReportRecord(r: any) {
  if (!r || typeof r !== 'object') return r
  const reportData = r.reportData || r.report_data || {}
  const reportStatus = r.reportStatus || r.status || ''
  const statusText =
    reportStatus === 'success' || reportStatus === '成功'
      ? '成功'
      : reportStatus === 'failed' || reportStatus === '失败'
        ? '失败'
        : reportStatus || '-'
  const detectTime =
    r.detectTime ||
    r.report_time ||
    reportData.DetectStartTime ||
    reportData.CheckTime ||
    ''
  const startTime =
    r.startTime || r.start_time || reportData.SignalStartTime || ''
  const endTime =
    r.endTime || r.end_time || reportData.SignalEndTime || ''
  const level =
    r.ringelmannLevel ?? r.ringelmann_level ?? reportData.RingelmannLevel ?? 0
  const siblingEvents = Array.isArray(r.siblingEvents) ? r.siblingEvents : []
  const siblingIds = Array.isArray(r.siblingIds)
    ? r.siblingIds
    : siblingEvents.map((e: any) => e?.id).filter((id: any) => id != null)
  return {
    ...r,
    id: r.id,
    detectTime,
    startTime,
    report_time: detectTime,
    ringelmannLevel: level,
    ringelmann_level: level,
    reportStatus,
    status: statusText,
    reportData,
    report_data: reportData,
    vlpn: r.vlpn || reportData.VLPN || '',
    groupSize: Number(r.groupSize || siblingIds.length || 1),
    eventCount: Number(r.eventCount || siblingEvents.length || 0),
    eventIndex: Number(r.eventIndex || 0),
    eventStartSec: r.eventStartSec ?? r.event_start_sec,
    eventEndSec: r.eventEndSec ?? r.event_end_sec,
    eventPeakSec: r.eventPeakSec ?? r.event_peak_sec,
    siblingEvents,
    siblingIds,
    channels: Array.isArray(r.channels) ? r.channels : [],
    channelCount: Number(r.channelCount || (Array.isArray(r.channels) ? r.channels.length : 0) || 1),
    smokeChannel: r.smokeChannel != null ? Number(r.smokeChannel) : undefined,
    channelLabel: r.channelLabel || '',
    nvrId: r.nvrId,
    allChannelSiblingIds: Array.isArray(r.allChannelSiblingIds)
      ? r.allChannelSiblingIds.map((id: any) => Number(id)).filter((id: number) => Number.isFinite(id))
      : [],
    eventClips: Array.isArray(r.eventClips) ? r.eventClips : [],
    smokeClips: Array.isArray(r.smokeClips) ? r.smokeClips : [],
    evidenceClips: Array.isArray(r.evidenceClips) ? r.evidenceClips : [],
    clipUrl: r.clipUrl || r.clip_url || '',
    videoUrl: r.videoUrl || r.video_url || '',
    platformStatus: r.platformStatus || '',
    platformMessage: r.platformMessage || '',
    platformUploadedAt: r.platformUploadedAt || '',
    slbh: r.slbh || '',
    jcxbh: r.jcxbh || '',
    pushStatus: r.pushStatus || '',
    pushMessage: r.pushMessage || '',
    endTime,
    opsLocked: Boolean(r.opsLocked),
    sessionPending: Boolean(r.sessionPending),
    fxzt: r.fxzt != null ? String(r.fxzt) : '',
  }
}

/** 手动重推 A4/A5（需有受理号 slbh） */
export function repushExchange(slbh: string): Promise<any> {
  return fetch(`${API_BASE}/exchange/push/${encodeURIComponent(slbh)}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({}),
  }).then(res => res.json())
}

/** 批量扫描失败受理并后台重推 */
export function retryFailedPushes(limit = 20): Promise<any> {
  return fetch(`${API_BASE}/exchange/push-retry`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ limit }),
  }).then(res => res.json())
}

/** JSON / MySQL 对账 */
export function reconcileExchange(): Promise<any> {
  return fetch(`${API_BASE}/exchange/reconcile`).then(res => res.json())
}

/** 下载任务包 ZIP（同 task 全部事件） */
export function downloadReportPack(reportId: number): Promise<Blob> {
  return fetch(`${API_BASE}/report/download-pack/${reportId}`).then(res => {
    if (!res.ok) throw new Error('下载任务包失败')
    return res.blob()
  })
}

/** 获取单条上报记录详情（已规范化） */
export async function getReportDetailNormalized(reportId: number): Promise<any> {
  const res = await getReportDetail(reportId)
  if (res?.status === 'ok' && res.data) {
    return { ...res, data: normalizeReportRecord(res.data) }
  }
  return res
}

/** 兼容旧接口：获取上报历史（返回扁平数组） */
export function getReportHistory(): Promise<any> {
  return fetch(`${API_BASE}/report/list?page_size=100`).then(res => res.json()).then(res => {
    if (res.status === 'ok' && res.data) {
      const rows = (res.data.records || []).map(normalizeReportRecord)
      rows.sort((a: any, b: any) =>
        String(b.detectTime || '').localeCompare(String(a.detectTime || ''))
      )
      return { status: 'ok', data: rows }
    }
    return res
  })
}
