/** 检测状态 */
export type DetectStatus = 'idle' | 'running' | 'completed' | 'failed'

/** 上报状态 */
export type ReportStatus = 'pending' | 'uploading' | 'success' | 'failed'

/** 检测方式 */
export type DetectMethod = 'video' | 'camera'

/** 复核状态 */
export type ReviewStatus = 'pending' | 'correct' | 'incorrect'

/** 码流类型 */
export type StreamType = 'main' | 'sub'

/** 黑烟片段 */
export interface SmokeClip {
  id: string
  imageUrl: string
  timestamp: number
  confidence: number
  ringelmannLevel: number
}

/** YOLO 绘制配置 */
export interface DrawConfig {
  boxColor: string
  labelName: string
  labelTextColor: string
  labelBgColor: string
  boxLineWidth: number
}

/** YOLO / 拉流&推理配置 */
export interface YoloConfig {
  modelFile: string
  confidence: number
  fps: number
  streamFps?: number
  defaultNvrId?: number | null
  /** 车牌识别摄像头默认 NVR（不可与黑烟默认摄像头相同） */
  defaultPlateNvrId?: number | null
  drawConfig: DrawConfig
}

/** NVR 配置 */
export interface NvrConfig {
  id?: number
  ip: string
  port: number
  account: string
  password: string
  channel: number
  streamType: StreamType
  rtspUrl: string
  status: 'normal' | 'offline'
}

/** 上报数据（参考上海市规约） */
export interface ReportData {
  InspectionNum: string
  StationCode: string
  VLPN: string
  VLPNColor: string
  VIN: string
  CheckTime: string
  DetectStartTime: string
  DetectEndTime: string
  LPSItem: number
  ER1: number
  ER2: number
  ER3: number
  ERA: number
  EL: number
  ED: number
  RingelmannLevel: number
  Flow_K: number
}

/** 同任务事件段摘要（列表合并 / 详情切换） */
export interface SiblingEvent {
  id: number
  eventIndex?: number
  eventCount?: number
  ringelmannLevel?: number
  eventStartSec?: number
  eventEndSec?: number
  eventPeakSec?: number
  detectTime?: string
}

/** 同受理双路摄像头通道摘要（列表合并 / 详情切换） */
export interface ReportChannel {
  channelIndex: number
  channelLabel: string
  task_id?: string
  reportId?: number
  ringelmannLevel?: number
  eventCount?: number
  groupSize?: number
  siblingEvents?: SiblingEvent[]
  siblingIds?: number[]
  detectTime?: string
  nvrId?: number | string
  readabilityLabel?: string
  readabilityStatus?: string
  isPrimary?: boolean
}

/** 上报记录 */
export interface ReportRecord {
  id: number
  vlpn: string
  /** 真正开检时间（排队结束后）；未开检可为空 */
  detectTime: string
  detectMethod: DetectMethod
  ringelmannLevel: number
  reportStatus: ReportStatus
  reviewStatus: ReviewStatus
  reviewReason?: string
  /** 车检受理号；无则无法自动 A4/A5 */
  slbh?: string
  jcxbh?: string
  /** 开始信号时间（JC010 TIME） */
  startTime?: string
  /** 结束信号时间（JC020 TIME）；未收到前为空 */
  endTime?: string
  /** 未结束会话：操作仅展示不可点 */
  opsLocked?: boolean
  sessionPending?: boolean
  fxzt?: string
  /** A4/A5 推送：success / failed / 空 */
  pushStatus?: string
  pushMessage?: string
  reportData: ReportData
  /** 一期：可判读 / 受限 / 不可判读 */
  readabilityStatus?: 'readable' | 'limited' | 'unreadable' | string
  readabilityLabel?: string
  readability?: Record<string, any>
  algorithmSnapshot?: Record<string, any>
  evidenceHashes?: Array<{
    role?: string
    relPath?: string
    sha256?: string
    size?: number
  }>
  /** 多事件 */
  eventIndex?: number
  eventCount?: number
  eventStartSec?: number
  eventEndSec?: number
  eventPeakSec?: number
  groupSize?: number
  siblingIds?: number[]
  siblingEvents?: SiblingEvent[]
  /** 双路摄像头：同受理合并后的通道列表 */
  channelCount?: number
  smokeChannel?: number
  channelLabel?: string
  nvrId?: number | string
  channels?: ReportChannel[]
  allChannelSiblingIds?: number[]
  sessionOutputDir?: string
  clipUrl?: string
  videoUrl?: string
  eventClips?: Array<{ id?: string; url: string; name?: string }>
  smokeClips?: SmokeClip[]
  evidenceClips?: SmokeClip[]
  platformStatus?: string
  platformMessage?: string
  platformUploadedAt?: string
  platformMode?: string
  platformRequestId?: string
}

/** 错误样本 */
export interface ErrorSample {
  id: number
  imageUrl: string
  vlpn: string
  detectTime: string
  reason: string
}

/** 检测结果 */
export interface DetectResult {
  status: DetectStatus
  totalFrames: number
  smokeFrames: number
  fps: number
  currentFrame: number
  clips: SmokeClip[]
  ringelmannLevel: number
  flowK: number
}

/** 设备状态 */
export interface DeviceStatus {
  npuUsage: number
  cpuUsage: number
  memoryUsage: number
  temperature: number
}
