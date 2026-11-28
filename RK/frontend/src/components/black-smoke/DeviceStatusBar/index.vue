<template>
  <div class="device-status-bar">
    <span class="status-item">
      <el-icon><Cpu /></el-icon>
      NPU: <el-progress :percentage="status.npuUsage" :size="'small'" :stroke-width="10" />
    </span>
    <span class="status-item">
      <el-icon><Monitor /></el-icon>
      CPU: <el-progress :percentage="status.cpuUsage" :size="'small'" :stroke-width="10" />
    </span>
    <span class="status-item">
      <el-icon><DataLine /></el-icon>
      内存: <el-progress :percentage="status.memoryUsage" :size="'small'" :stroke-width="10" />
    </span>
    <span class="status-item">
      <el-icon><Connection /></el-icon>
      连接状态: <el-tag size="small" type="success">已连接</el-tag>
    </span>
  </div>
</template>

<script setup lang="ts">
import type { DeviceStatus } from '@/types/black-smoke/common'

defineProps<{ status: DeviceStatus }>()
</script>

<style scoped>
.device-status-bar {
  display: flex;
  align-items: center;
  gap: 30px;
  padding: 0 20px;
  height: 36px;
  background: #fff;
  border-top: 1px solid #e4e7ed;
}
.status-item {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  color: #606266;
}
.status-item :deep(.el-progress) {
  width: 80px;
}
</style>
