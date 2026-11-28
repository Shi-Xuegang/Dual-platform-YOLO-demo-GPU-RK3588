const API_BASE = '/api'

function withLine(url: string, line?: string): string {
  if (!line) return url
  const join = url.includes('?') ? '&' : '?'
  return `${url}${join}line=${encodeURIComponent(line)}`
}

export function getYoloConfig(line?: string): Promise<any> {
  return fetch(withLine(`${API_BASE}/config/yolo`, line)).then(res => res.json())
}

export function saveYoloConfig(config: any, line?: string): Promise<any> {
  const body = line ? { ...config, line } : config
  return fetch(withLine(`${API_BASE}/config/yolo`, line), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body)
  }).then(res => res.json())
}

export function testLoadModel(modelPath: string): Promise<any> {
  return fetch(`${API_BASE}/config/yolo/test-load`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ model_file: modelPath })
  }).then(res => res.json())
}

/** 画质/可判读阈值（quality_config.json） */
export function getQualityConfig(): Promise<any> {
  return fetch(`${API_BASE}/config/quality`).then(res => res.json())
}

export function saveQualityConfig(config: any): Promise<any> {
  return fetch(`${API_BASE}/config/quality`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(config)
  }).then(res => res.json())
}

export function getStationConfig(): Promise<any> {
  return fetch(`${API_BASE}/config/station`).then(res => res.json())
}

export function saveStationConfig(config: any): Promise<any> {
  return fetch(`${API_BASE}/config/station`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(config)
  }).then(res => res.json())
}
