import { computed, ref, watch } from 'vue'

export type DetectLine = '01' | '02' | '03'

const STORAGE_KEY = 'smoke_detect_line'
const LINES: DetectLine[] = ['01', '02', '03']

function readStored(): DetectLine {
  const raw = String(localStorage.getItem(STORAGE_KEY) || '').trim()
  if (raw === '1' || raw === '2' || raw === '3') return raw.padStart(2, '0') as DetectLine
  if (LINES.includes(raw as DetectLine)) return raw as DetectLine
  return '01'
}

const currentLine = ref<DetectLine>(readStored())

watch(currentLine, (value) => {
  localStorage.setItem(STORAGE_KEY, value)
})

export function useDetectLine() {
  const lineLabel = computed(() => `检测线 ${currentLine.value}`)

  function setDetectLine(line: string) {
    const key = String(line || '').trim()
    if (key === '1' || key === '2' || key === '3') {
      currentLine.value = key.padStart(2, '0') as DetectLine
      return
    }
    if (LINES.includes(key as DetectLine)) {
      currentLine.value = key as DetectLine
    }
  }

  return {
    currentLine,
    lineLabel,
    detectLines: LINES,
    setDetectLine
  }
}
