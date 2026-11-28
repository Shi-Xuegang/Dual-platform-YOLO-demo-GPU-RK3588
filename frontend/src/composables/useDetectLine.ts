import { computed, ref, watch } from 'vue'

/** 检测线编号；最多 01～06，与系统配置「同时推理路数」同步 */
export type DetectLine = '01' | '02' | '03' | '04' | '05' | '06'

const STORAGE_KEY = 'smoke_detect_line'
export const ALL_DETECT_LINES: DetectLine[] = ['01', '02', '03', '04', '05', '06']

function clampCount(n: unknown): number {
  const v = Number(n)
  if (!Number.isFinite(v)) return 3
  return Math.max(1, Math.min(ALL_DETECT_LINES.length, Math.round(v)))
}

function linesForCount(n: unknown): DetectLine[] {
  return ALL_DETECT_LINES.slice(0, clampCount(n))
}

function readStored(): DetectLine {
  const raw = String(localStorage.getItem(STORAGE_KEY) || '').trim()
  if (/^\d+$/.test(raw)) {
    const n = Number(raw)
    if (n >= 1 && n <= ALL_DETECT_LINES.length) {
      return String(n).padStart(2, '0') as DetectLine
    }
  }
  if (ALL_DETECT_LINES.includes(raw as DetectLine)) return raw as DetectLine
  return '01'
}

/** 当前启用条数（默认 3；由系统配置 maxInferConcurrent 刷新） */
const lineCount = ref(3)
/** 界面展示的检测线列表（与 lineCount 同步，供模板/脚本直接遍历） */
const detectLines = ref<DetectLine[]>(linesForCount(3))
const currentLine = ref<DetectLine>(readStored())

watch(currentLine, (value) => {
  localStorage.setItem(STORAGE_KEY, value)
})

export function useDetectLine() {
  const lineLabel = computed(() => `检测线 ${currentLine.value}`)

  function setDetectLine(line: string) {
    const key = String(line || '').trim()
    let next: DetectLine | '' = ''
    if (/^\d+$/.test(key)) {
      const n = Number(key)
      if (n >= 1 && n <= ALL_DETECT_LINES.length) {
        next = String(n).padStart(2, '0') as DetectLine
      }
    } else if (ALL_DETECT_LINES.includes(key as DetectLine)) {
      next = key as DetectLine
    }
    if (!next) return
    if (!detectLines.value.includes(next)) {
      currentLine.value = '01'
      return
    }
    currentLine.value = next
  }

  /** 与系统配置「同时推理路数」同步：决定界面显示几条检测线 */
  function setDetectLineCount(n: unknown) {
    lineCount.value = clampCount(n)
    detectLines.value = linesForCount(lineCount.value)
    if (!detectLines.value.includes(currentLine.value)) {
      currentLine.value = '01'
    }
  }

  return {
    currentLine,
    lineLabel,
    detectLines,
    lineCount,
    setDetectLine,
    setDetectLineCount,
  }
}
