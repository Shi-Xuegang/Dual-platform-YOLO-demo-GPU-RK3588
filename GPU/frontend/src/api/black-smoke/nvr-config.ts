const API_BASE = '/api'

function withLine(url: string, line?: string): string {
  if (!line) return url
  const join = url.includes('?') ? '&' : '?'
  return `${url}${join}line=${encodeURIComponent(line)}`
}

export function getNvrConfigList(line?: string): Promise<{ list: any[] }> {
  return fetch(withLine(`${API_BASE}/nvr/configs`, line))
    .then(res => res.json())
    .then(data => {
      if (data && data.data) {
        return { list: data.data }
      }
      return { list: [] }
    })
    .catch(() => ({ list: [] }))
}

export function testNvrConnection(nvrConfig: any): Promise<any> {
  return fetch(`${API_BASE}/nvr/test-connection`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(nvrConfig)
  }).then(res => res.json())
}

export function saveNvrConfig(nvrConfig: any, line?: string): Promise<any> {
  const body = line ? { ...nvrConfig, line } : nvrConfig
  return fetch(withLine(`${API_BASE}/nvr/config`, line), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body)
  }).then(res => res.json())
}

export function deleteNvrConfig(id: number, line?: string): Promise<any> {
  return fetch(withLine(`${API_BASE}/nvr/config/${id}`, line), {
    method: 'DELETE',
    headers: { 'Content-Type': 'application/json' }
  }).then(res => res.json())
}
