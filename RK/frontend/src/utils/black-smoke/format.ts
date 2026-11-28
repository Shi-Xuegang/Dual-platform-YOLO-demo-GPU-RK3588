/** 格式化时间为 HH:mm:ss */
export function formatDuration(seconds: number): string {
  const h = Math.floor(seconds / 3600)
  const m = Math.floor((seconds % 3600) / 60)
  const s = Math.floor(seconds % 60)
  return [h, m, s].map((v) => String(v).padStart(2, '0')).join(':')
}

/** 格式化时间戳为 yyyy-MM-dd HH:mm:ss */
export function formatDateTime(date: Date): string {
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`
}

/** 格式化时间戳为 HH:mm:ss */
export function formatTimeOnly(date: Date): string {
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`
}

/** 林格曼等级颜色映射（整数等级：1绿, 2黄, 3橙, 4+红） */
export function getRingelmannColor(level: number): string {
  const lv = Math.round(level)
  if (lv <= 1) return '#67C23A'
  if (lv === 2) return '#F7C948'
  if (lv === 3) return '#E6A23C'
  return '#F56C6C'
}

/** 林格曼等级展示文本：保留 1 位小数（整数不显示 .0） */
export function formatRingelmannLevel(level: number | string | null | undefined): string {
  const n = Number(level)
  if (!Number.isFinite(n)) return '0'
  const rounded = Math.round(n * 10) / 10
  return Number.isInteger(rounded) ? String(rounded) : rounded.toFixed(1)
}

/** 林格曼等级标签类型（用于 el-tag type 属性，保留兼容） */
export function getRingelmannTagType(level: number): 'success' | 'warning' | 'danger' | 'info' {
  const lv = Math.round(level)
  if (lv <= 1) return 'success'
  if (lv === 2) return 'warning'
  if (lv === 3) return 'warning'
  return 'danger'
}

/** 车牌颜色映射 */
export const VLPN_COLOR_MAP: Record<string, string> = {
  '01': '蓝色',
  '02': '黄色',
  '03': '黑色',
  '04': '白色',
  '05': '绿色'
}

/** 获取车牌颜色文本（同时支持代码如"01"和文本如"蓝色"/"视频检测"） */
export function getPlateColorText(code: string): string {
  if (!code) return '未知'
  if (code === '视频检测') return '视频检测'
  if (VLPN_COLOR_MAP[code]) return VLPN_COLOR_MAP[code]
  const textColors = ['蓝色', '黄色', '黑色', '白色', '绿色', '视频检测']
  if (textColors.includes(code)) return code
  return code
}

/**
 * 页面车牌颜色 → 上报表单值。
 * 蓝/黄等转为 01~05；「视频检测」保留原文，不再误映射成蓝色。
 */
export function toVlpnColorCode(color: string): string {
  const c = (color || '').trim()
  if (!c) return '01'
  if (c === '视频检测') return '视频检测'
  if (VLPN_COLOR_MAP[c]) return c
  const map: Record<string, string> = {
    蓝: '01',
    蓝色: '01',
    黄: '02',
    黄色: '02',
    黑: '03',
    黑色: '03',
    白: '04',
    白色: '04',
    绿: '05',
    绿色: '05',
  }
  return map[c] || '01'
}

/** 上报表单颜色码 → 页面下拉值（蓝/黄/…/视频检测） */
export function fromVlpnColorCode(code: string): string {
  const c = (code || '').trim()
  if (!c || c === '视频检测') return '视频检测'
  const reverse: Record<string, string> = {
    '01': '蓝',
    '02': '黄',
    '03': '黑',
    '04': '白',
    '05': '绿',
    蓝色: '蓝',
    黄色: '黄',
    黑色: '黑',
    白色: '白',
    绿色: '绿',
  }
  return reverse[c] || c
}
