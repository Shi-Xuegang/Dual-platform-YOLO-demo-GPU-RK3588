<template>
  <canvas ref="canvasRef" class="detection-overlay-canvas" />
</template>

<script setup lang="ts">
import { ref, watch, onUnmounted } from 'vue'

const props = defineProps<{
  detecting: boolean
  videoWidth?: number
  videoHeight?: number
  boxColor?: string
  labelName?: string
  labelTextColor?: string
  labelBgColor?: string
  boxLineWidth?: number
}>()

const canvasRef = ref<HTMLCanvasElement>()
let animId: number | null = null

function draw() {
  if (!canvasRef.value || !props.detecting) return
  const canvas = canvasRef.value
  const ctx = canvas.getContext('2d')
  if (!ctx) return

  canvas.width = props.videoWidth || 640
  canvas.height = props.videoHeight || 480

  ctx.clearRect(0, 0, canvas.width, canvas.height)

  // 模拟检测框
  const boxW = canvas.width * 0.3
  const boxH = canvas.height * 0.25
  const boxX = canvas.width * 0.35 + Math.sin(Date.now() / 500) * 30
  const boxY = canvas.height * 0.4 + Math.cos(Date.now() / 700) * 20

  ctx.strokeStyle = props.boxColor || '#FF0000'
  ctx.lineWidth = props.boxLineWidth || 2
  ctx.strokeRect(boxX, boxY, boxW, boxH)

  // 标签
  const rawName = props.labelName || '黑烟'
  const displayName = ['black_smoke', 'smoke'].includes(String(rawName).toLowerCase())
    ? '黑烟'
    : rawName
  const label = `${displayName}（0.95）`
  ctx.font = '14px "Microsoft YaHei", Arial, sans-serif'
  const labelWidth = ctx.measureText(label).width + 8
  ctx.fillStyle = props.labelBgColor || '#FF0000'
  ctx.fillRect(boxX, boxY - 20, labelWidth, 20)
  ctx.fillStyle = props.labelTextColor || '#FFFFFF'
  ctx.fillText(label, boxX + 4, boxY - 6)

  animId = requestAnimationFrame(draw)
}

watch(() => props.detecting, (val) => {
  if (val) {
    draw()
  } else if (animId) {
    cancelAnimationFrame(animId)
    animId = null
  }
})

onUnmounted(() => {
  if (animId) cancelAnimationFrame(animId)
})
</script>

<style scoped>
.detection-overlay-canvas {
  position: absolute;
  top: 0;
  left: 0;
  width: 100%;
  height: 100%;
  pointer-events: none;
}
</style>
