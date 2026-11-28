/**
 * 林格曼黑烟等级计算工具
 * 根据光吸收系数 k 值判定林格曼等级 (1-5)
 */

/** 光吸收系数 k 值转林格曼等级 */
export function kToRingelmann(k: number): number {
  if (k < 0.25) return 1
  if (k < 0.50) return 2
  if (k < 1.00) return 3
  if (k < 1.50) return 4
  return 5
}

/** 林格曼等级描述 */
export function getRingelmannDesc(level: number): string {
  const descs: Record<number, string> = {
    1: '轻微',
    2: '轻度',
    3: '中度',
    4: '重度',
    5: '严重'
  }
  return descs[level] || '未知'
}

/** 不透光度转光吸收系数 k */
export function opacityToK(opacity: number, length: number = 430): number {
  // k = -1/L * ln(1 - opacity/100)
  if (opacity >= 100) return 99.99
  return -((1 / length) * Math.log(1 - opacity / 100))
}

/** 光吸收系数 k 转不透光度 */
export function kToOpacity(k: number, length: number = 430): number {
  return (1 - Math.exp(-k * length)) * 100
}
