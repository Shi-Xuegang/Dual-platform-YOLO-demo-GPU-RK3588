import type { DetectLine } from '@/composables/useDetectLine'
import type { NvrConfig, SmokeClip } from '@/types/black-smoke/common'

/** 单条检测线工作台状态（切线时 snapshot / restore，后端流不中断） */
export type LineWorkbenchState = {
  streamConnected: boolean
  streamConnected2: boolean
  streamId: string
  streamId2: string
  taskId: string
  taskId2: string
  detecting: boolean
  detectCompleted: boolean
  detectionFinalized: boolean
  selectedSmokeNvrId: number | null
  selectedSmokeNvrId2: number | null
  nvrConfig: NvrConfig | null
  nvrConfig2: NvrConfig | null
  smokeClips: SmokeClip[]
  evidenceClipsData: SmokeClip[]
  detectionList: any[]
  totalFrames: number
  smokeFrames: number
  fps: number
  totalFrames2: number
  smokeFrames2: number
  fps2: number
  ringelmannLevel: number
  readabilityStatus: string
  readabilityLabel: string
  detectionDuration: number
  detectStartTime: Date | null
  detectEndTime: Date | null
  latestDetectedImage: { url: string; confidence: number; timestamp: string } | null
  latestImageSlots: string[]
  latestImageOpacity: number[]
  activeSlot: number
  frozenPreviewUrl: string
  videoFileName: string
  smokeVideoUrl: string
  smokeVideoError: boolean
  smokeVideoGenerating: boolean
  plateNumber: string
  plateColor: string
  reportStatus: 'pending' | 'uploading' | 'success' | 'failed'
  selectedIndex: number
  mergedTab: 'live' | 'clip'
}

export function emptyLineState(): LineWorkbenchState {
  return {
    streamConnected: false,
    streamConnected2: false,
    streamId: '',
    streamId2: '',
    taskId: '',
    taskId2: '',
    detecting: false,
    detectCompleted: false,
    detectionFinalized: false,
    selectedSmokeNvrId: null,
    selectedSmokeNvrId2: null,
    nvrConfig: null,
    nvrConfig2: null,
    smokeClips: [],
    evidenceClipsData: [],
    detectionList: [],
    totalFrames: 0,
    smokeFrames: 0,
    fps: 0,
    totalFrames2: 0,
    smokeFrames2: 0,
    fps2: 0,
    ringelmannLevel: 0,
    readabilityStatus: '',
    readabilityLabel: '',
    detectionDuration: 0,
    detectStartTime: null,
    detectEndTime: null,
    latestDetectedImage: null,
    latestImageSlots: ['', ''],
    latestImageOpacity: [0, 0],
    activeSlot: 0,
    frozenPreviewUrl: '',
    videoFileName: '',
    smokeVideoUrl: '',
    smokeVideoError: false,
    smokeVideoGenerating: false,
    plateNumber: '',
    plateColor: '',
    reportStatus: 'pending',
    selectedIndex: -1,
    mergedTab: 'live',
  }
}

export function createEmptyLineStates(): Record<DetectLine, LineWorkbenchState> {
  return {
    '01': emptyLineState(),
    '02': emptyLineState(),
    '03': emptyLineState(),
    '04': emptyLineState(),
    '05': emptyLineState(),
    '06': emptyLineState(),
  }
}

export function lineStatusLabel(s: LineWorkbenchState): string {
  if (s.detecting) return '检测中'
  if (s.streamConnected || s.streamConnected2) return '拉流中'
  if (s.detectCompleted) return '已完成'
  return '未开'
}

export function lineStatusTagType(s: LineWorkbenchState): 'success' | 'warning' | 'info' {
  if (s.detecting) return 'warning'
  if (s.streamConnected || s.streamConnected2) return 'success'
  return 'info'
}
