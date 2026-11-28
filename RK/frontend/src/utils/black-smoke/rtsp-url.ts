import type { NvrConfig } from '@/types/black-smoke/common'

/** 根据 NVR 配置拼接 RTSP URL */
export function buildRtspUrl(config: NvrConfig): string {
  const streamPath = config.streamType === 'main' ? 'main' : 'sub'
  return `rtsp://${config.account}:${config.password}@${config.ip}:${config.port}/stream${config.channel}/${streamPath}`
}

/** 验证 IP 地址格式 */
export function isValidIp(ip: string): boolean {
  const pattern = /^(\d{1,3}\.){3}\d{1,3}$/
  if (!pattern.test(ip)) return false
  return ip.split('.').every(part => {
    const num = parseInt(part)
    return num >= 0 && num <= 255
  })
}
