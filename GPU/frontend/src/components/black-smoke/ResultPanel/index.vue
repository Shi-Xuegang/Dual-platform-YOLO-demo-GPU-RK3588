<template>
  <el-card shadow="hover" class="result-panel">
    <template #header><span>检测结果</span></template>
    <el-descriptions :column="2" border size="small">
      <el-descriptions-item label="检测状态">
        <el-tag :type="statusTagType" size="small">{{ statusText }}</el-tag>
      </el-descriptions-item>
      <el-descriptions-item label="检测帧数">{{ totalFrames }}</el-descriptions-item>
      <el-descriptions-item label="检出黑烟帧">{{ smokeFrames }}</el-descriptions-item>
      <el-descriptions-item label="推理速度">{{ fps }} FPS</el-descriptions-item>
      <el-descriptions-item label="林格曼等级">
        <el-tag v-if="ringelmannLevel > 0" :color="getRingelmannColor(ringelmannLevel)" size="small">
          {{ formatRingelmannLevel(ringelmannLevel) }} 级
        </el-tag>
        <span v-else>-</span>
      </el-descriptions-item>
      <el-descriptions-item label="光吸收系数k">
        {{ flowK > 0 ? flowK.toFixed(2) + ' m⁻¹' : '-' }}
      </el-descriptions-item>
    </el-descriptions>
  </el-card>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { getRingelmannColor, formatRingelmannLevel } from '@/utils/black-smoke/format'
import type { DetectStatus } from '@/types/black-smoke/common'

const props = defineProps<{
  status: DetectStatus
  totalFrames: number
  smokeFrames: number
  fps: number
  ringelmannLevel: number
  flowK: number
}>()

const statusText = computed(() => {
  const map: Record<string, string> = {
    idle: '待检测', running: '检测中', completed: '已完成', failed: '失败'
  }
  return map[props.status] || '待检测'
})

const statusTagType = computed<'info' | 'warning' | 'success' | 'danger'>(() => {
  const map: Record<string, 'info' | 'warning' | 'success' | 'danger'> = {
    idle: 'info', running: 'warning', completed: 'success', failed: 'danger'
  }
  return map[props.status] || 'info'
})
</script>
