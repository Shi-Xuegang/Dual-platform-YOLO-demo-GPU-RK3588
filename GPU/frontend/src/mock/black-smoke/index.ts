/**
 * Mock 数据 - 视频测试模块
 * 当前阶段全部 Mock，不对接真实后端
 */

// Mock: 上传视频
export const mockUploadVideo = (fileName: string) => {
  return new Promise<{ videoId: string; videoUrl: string; duration: number }>((resolve) => {
    setTimeout(() => {
      resolve({
        videoId: `video_${Date.now()}`,
        videoUrl: URL.createObjectURL(new Blob()),
        duration: Math.floor(Math.random() * 60) + 30
      })
    }, 600)
  })
}

// Mock: 启动检测
export const mockStartDetect = (videoId: string) => {
  return new Promise<{ taskId: string }>((resolve) => {
    setTimeout(() => {
      resolve({ taskId: `task_${Date.now()}` })
    }, 300)
  })
}

// Mock: 获取检测结果
export const mockGetDetectResult = (taskId: string, currentFrame: number) => {
  return new Promise<{
    totalFrames: number
    smokeFrames: number
    fps: number
    hasSmoke: boolean
    confidence: number
  }>((resolve) => {
    setTimeout(() => {
      const hasSmoke = Math.random() > 0.6
      resolve({
        totalFrames: currentFrame + Math.floor(Math.random() * 5) + 8,
        smokeFrames: hasSmoke ? Math.floor(Math.random() * 3) : 0,
        fps: Math.floor(Math.random() * 6) + 25,
        hasSmoke,
        confidence: hasSmoke ? Math.random() * 0.4 + 0.6 : 0
      })
    }, 100)
  })
}

// Mock: 停止检测
export const mockStopDetect = (taskId: string) => {
  return new Promise<{ ringelmannLevel: number; flowK: number }>((resolve) => {
    setTimeout(() => {
      resolve({
        ringelmannLevel: Math.floor(Math.random() * 5) + 1,
        flowK: Math.random() * 2.5 + 0.5
      })
    }, 300)
  })
}

// Mock: 上报
export const mockReport = (reportData: any) => {
  return new Promise<{ reportId: string; status: 'success' | 'failed' }>((resolve) => {
    setTimeout(() => {
      resolve({
        reportId: `report_${Date.now()}`,
        status: 'success'
      })
    }, 2000)
  })
}

// Mock: 获取设备状态
export const mockGetDeviceStatus = () => {
  return {
    npuUsage: Math.floor(Math.random() * 40) + 20,
    cpuUsage: Math.floor(Math.random() * 30) + 15,
    memoryUsage: Math.floor(Math.random() * 20) + 40,
    temperature: Math.floor(Math.random() * 15) + 45
  }
}

// Mock: 启动拉流（RTSP 连接）
export const mockStartStream = (nvrConfig: any) => {
  return new Promise<{
    status: 'success' | 'failed'
    message: string
    latency: number
  }>((resolve) => {
    setTimeout(() => {
      const latency = Math.floor(Math.random() * 40) + 10
      const isSuccess = Math.random() > 0.1
      resolve({
        status: isSuccess ? 'success' : 'failed',
        message: isSuccess ? 'RTSP 流连接成功' : '连接超时',
        latency
      })
    }, 800)
  })
}

// Mock: 停止拉流
export const mockStopStream = () => {
  return new Promise<{ success: boolean }>((resolve) => {
    setTimeout(() => {
      resolve({ success: true })
    }, 200)
  })
}
