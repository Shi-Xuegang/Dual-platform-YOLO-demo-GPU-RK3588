export interface DetectionProgress {
  type: 'progress' | 'frame_detected' | 'completed' | 'error'
  data: any
}

export class DetectionWebSocket {
  private ws: WebSocket | null = null
  private reconnectTimer: number | null = null
  private listeners: Map<string, ((data: any) => void)[]> = new Map()
  private taskId: string = ''
  private shouldReconnect = false

  connect(taskId: string): void {
    this.taskId = taskId
    this.shouldReconnect = true
    this.closeSocket()
    
    // 与页面同源（经 Nginx :80 时不要写死 :5000，否则会绕过反向代理）
    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
    const host = window.location.hostname || 'localhost'
    const port = window.location.port
    const origin = port ? `${host}:${port}` : host
    const socket = new WebSocket(`${protocol}//${origin}/ws/detection/${taskId}`)
    this.ws = socket
    
    socket.onmessage = (event) => {
      try {
        const msg: DetectionProgress = JSON.parse(event.data)
        const handlers = this.listeners.get(msg.type) || []
        handlers.forEach(h => h(msg.data))
      } catch {}
    }
    
    socket.onclose = () => {
      if (this.ws === socket) {
        this.ws = null
      }
      if (this.shouldReconnect) {
        this.scheduleReconnect()
      }
    }
    
    socket.onerror = () => {
      socket.close()
    }
  }

  disconnect(): void {
    this.shouldReconnect = false
    this.taskId = ''
    if (this.reconnectTimer) {
      clearTimeout(this.reconnectTimer)
      this.reconnectTimer = null
    }
    this.closeSocket()
    this.listeners.clear()
  }

  on(type: string, handler: (data: any) => void): void {
    if (!this.listeners.has(type)) {
      this.listeners.set(type, [])
    }
    this.listeners.get(type)!.push(handler)
  }

  off(type: string, handler?: (data: any) => void): void {
    if (!handler) {
      this.listeners.delete(type)
    } else {
      const handlers = this.listeners.get(type)
      if (handlers) {
        const idx = handlers.indexOf(handler)
        if (idx >= 0) handlers.splice(idx, 1)
      }
    }
  }

  private scheduleReconnect(): void {
    if (this.reconnectTimer || !this.shouldReconnect || !this.taskId) return
    this.reconnectTimer = window.setTimeout(() => {
      this.reconnectTimer = null
      if (this.shouldReconnect && this.taskId) {
        // 修复：重连保留证据帧等既有监听器。
        this.connect(this.taskId)
      }
    }, 2000)
  }

  private closeSocket(): void {
    const socket = this.ws
    this.ws = null
    if (!socket) return
    socket.onclose = null
    socket.onerror = null
    socket.onmessage = null
    socket.close()
  }
}

export const detectionWebSocket = new DetectionWebSocket()
