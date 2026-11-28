/** 可判读状态文案与样式（一期） */
export const UNREADABLE_NOTICE =
  '画面质量不足，不得将本次结果当作「未检出疑似黑烟」放过，须人工复核或重检。'

export function readabilityText(status?: string): string {
  const map: Record<string, string> = {
    readable: '可判读',
    limited: '受限',
    unreadable: '不可判读'
  }
  return map[status || ''] || (status ? String(status) : '未知')
}

export function getReadabilityTagType(
  status?: string
): 'success' | 'warning' | 'danger' | 'info' {
  if (status === 'readable') return 'success'
  if (status === 'limited') return 'warning'
  if (status === 'unreadable') return 'danger'
  return 'info'
}

export function applyReadabilityFromPayload(payload: any): {
  status: string
  label: string
} {
  const status =
    payload?.readability_status ||
    payload?.readabilityStatus ||
    payload?.readability?.readabilityStatus ||
    ''
  const label =
    payload?.readability_label ||
    payload?.readabilityLabel ||
    payload?.readability?.readabilityLabel ||
    readabilityText(status)
  return { status, label }
}
