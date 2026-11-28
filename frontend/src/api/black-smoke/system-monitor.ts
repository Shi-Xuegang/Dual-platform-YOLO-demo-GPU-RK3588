const API_BASE = '/api'

export interface SystemMonitorData {
  platform?: 'gpu' | 'rk3588' | 'unknown' | string
  cpu: {
    percent: number
    cores: number[]
    freq_mhz: number
  }
  memory: {
    percent: number
    used_gb: number
    total_gb: number
  }
  npu: {
    percent: number | null
    freq_mhz: number | null
    cores?: number[]
    /** ok | idle | no_permission | unavailable | unknown | gpu */
    status?: string
  }
  gpu?: {
    percent: number | null
    name?: string | null
    mem_used_mb?: number | null
    mem_total_mb?: number | null
    temp_c?: number | null
  }
  temperature: {
    max_c: number | null
    zones: { label: string; temp_c: number }[]
  }
  disk: {
    percent: number
    used_gb: number
    total_gb: number
  }
  network: {
    rx_kb_s: number
    tx_kb_s: number
  }
  timestamp: number
}

export interface SystemMonitorResponse {
  status: string
  data?: SystemMonitorData
  message?: string
}

export async function getSystemMonitor(): Promise<SystemMonitorData | null> {
  try {
    const res = await fetch(`${API_BASE}/system/monitor`)
    const json: SystemMonitorResponse = await res.json()
    if (json.status === 'ok' && json.data) {
      return json.data
    }
  } catch (e) {
    console.error('获取系统监控失败:', e)
  }
  return null
}

export interface SystemClockData {
  serverTime: string
  serverEpochMs: number
  timezone: string
  skewSec: number | null
  warnSec: number
  skewed: boolean
  message: string
}

/** 只取服务器系统时间用于展示，不再比对浏览器偏差 */
export async function getSystemClock(): Promise<SystemClockData | null> {
  try {
    const res = await fetch(`${API_BASE}/system/clock`)
    const json = await res.json()
    if (json.status === 'ok' && json.data) {
      return json.data as SystemClockData
    }
  } catch (e) {
    console.error('获取系统时钟失败:', e)
  }
  return null
}
