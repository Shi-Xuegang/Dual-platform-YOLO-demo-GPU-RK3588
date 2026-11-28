<template>
  <div class="system-monitor-bar">
    <div class="monitor-item">
      <el-icon><Cpu /></el-icon>
      <span class="monitor-label">CPU</span>
      <el-progress
        :percentage="safePercent(data?.cpu.percent)"
        :stroke-width="8"
        :show-text="false"
        class="monitor-progress"
      />
      <span class="monitor-value">{{ formatPercent(data?.cpu.percent) }}</span>
    </div>

    <div class="monitor-item">
      <el-icon><Collection /></el-icon>
      <span class="monitor-label">内存</span>
      <el-progress
        :percentage="safePercent(data?.memory.percent)"
        :stroke-width="8"
        :show-text="false"
        class="monitor-progress"
      />
      <span class="monitor-value">{{ formatPercent(data?.memory.percent) }} / {{ data?.memory.total_gb ?? '-' }}GB</span>
    </div>

    <div class="monitor-item" :title="accelHint">
      <el-icon><MagicStick /></el-icon>
      <span class="monitor-label">GPU</span>
      <el-progress
        :percentage="safePercent(data?.npu?.percent ?? data?.gpu?.percent)"
        :stroke-width="8"
        :show-text="false"
        class="monitor-progress"
      />
      <span class="monitor-value">
        {{ accelText }}
        <span v-if="npuFreqText">@{{ npuFreqText }}</span>
      </span>
    </div>

    <div class="monitor-item">
      <el-icon><MostlyCloudy /></el-icon>
      <span class="monitor-label">温度</span>
      <span class="monitor-value" :class="tempClass(data?.temperature.max_c)">
        {{ data?.temperature.max_c != null ? `${data.temperature.max_c.toFixed(1)}°C` : '未识别' }}
      </span>
    </div>

    <div class="monitor-item">
      <el-icon><Folder /></el-icon>
      <span class="monitor-label">磁盘</span>
      <el-progress
        :percentage="safePercent(data?.disk.percent)"
        :stroke-width="8"
        :show-text="false"
        class="monitor-progress"
      />
      <span class="monitor-value">{{ formatPercent(data?.disk.percent) }}</span>
    </div>

    <div class="monitor-item network-item">
      <el-icon><Connection /></el-icon>
      <span class="monitor-label">网络</span>
      <span class="monitor-value">
        <span class="net-dir">↓{{ formatNet(data?.network.rx_kb_s) }}</span>
        <span class="net-dir">↑{{ formatNet(data?.network.tx_kb_s) }}</span>
      </span>
    </div>

    <div
      class="monitor-item clock-item"
      title="服务器系统时间（与 GPU 主机时钟一致）"
    >
      <el-icon><Clock /></el-icon>
      <span class="monitor-label">时钟</span>
      <span class="monitor-value">
        {{ displayServerTime }}
      </span>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { Cpu, Collection, MagicStick, MostlyCloudy, Folder, Connection, Clock } from '@element-plus/icons-vue'
import {
  getSystemMonitor, getSystemClock,
  type SystemMonitorData, type SystemClockData
} from '@/api/black-smoke/system-monitor'

const props = defineProps<{
  interval?: number
}>()

const data = ref<SystemMonitorData | null>(null)
const clock = ref<SystemClockData | null>(null)
/** 本地推算的服务器时间展示（秒级跳动，避免只靠轮询） */
const displayServerTime = ref('-')
let timer: ReturnType<typeof setInterval> | null = null
let clockTick = 0
let clockSecondTimer: ReturnType<typeof setInterval> | null = null
let serverEpochBase = 0
let localEpochBase = 0

const accelHint = computed(() => {
  return '黑烟 YOLO 使用 GPU（CUDA + Ultralytics .pt）；拉流/OCR/画框仍可能占用 CPU'
})

function syncDisplayFromServerClock(c: SystemClockData) {
  if (c.serverEpochMs != null && Number.isFinite(Number(c.serverEpochMs))) {
    serverEpochBase = Number(c.serverEpochMs)
    localEpochBase = Date.now()
  } else if (c.serverTime) {
    displayServerTime.value = c.serverTime
    return
  }
  tickServerClock()
}

function tickServerClock() {
  if (!serverEpochBase) {
    displayServerTime.value = clock.value?.serverTime || (data.value ? formatTime(data.value.timestamp) : '-')
    return
  }
  const ms = serverEpochBase + (Date.now() - localEpochBase)
  const d = new Date(ms)
  const pad = (n: number) => String(n).padStart(2, '0')
  displayServerTime.value =
    `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ` +
    `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`
}

const accelText = computed(() => {
  const gpu = (data.value as any)?.gpu
  if (gpu?.percent != null) return formatPercent(gpu.percent)
  const npu = data.value?.npu
  if (npu?.percent != null) return formatPercent(npu.percent)
  if (gpu?.name) return String(gpu.name)
  return 'CUDA'
})

const npuFreqText = computed(() => {
  const f = data.value?.npu?.freq_mhz
  if (f == null || Number.isNaN(f)) return ''
  if (f < 50 || f > 2000) return ''
  return `${Math.round(f)}MHz`
})

async function fetchData() {
  const snapshot = await getSystemMonitor()
  if (snapshot) {
    data.value = snapshot
  }
  // 资源条 60s 一轮；约每 5 分钟对一次服务器时钟，其余本地推算秒针
  clockTick += 1
  if (clockTick === 1 || clockTick % 5 === 0) {
    const c = await getSystemClock()
    if (c) {
      clock.value = c
      syncDisplayFromServerClock(c)
    }
  }
}

function safePercent(value: number | null | undefined): number {
  if (value == null || Number.isNaN(value)) return 0
  return Math.min(100, Math.max(0, value))
}

function formatPercent(value: number | null | undefined): string {
  if (value == null || Number.isNaN(value)) return '-'
  return `${value.toFixed(1)}%`
}

function formatNet(kbS: number | undefined): string {
  const v = kbS ?? 0
  if (v >= 1024) return `${(v / 1024).toFixed(1)}MB/s`
  return `${v.toFixed(1)}KB/s`
}

function tempClass(temp: number | null | undefined): string {
  if (temp == null) return ''
  if (temp >= 80) return 'temp-high'
  if (temp >= 60) return 'temp-warn'
  return 'temp-normal'
}

function formatTime(ts: number): string {
  const d = new Date(ts * 1000)
  return d.toLocaleTimeString('zh-CN', { hour12: false })
}

onMounted(() => {
  fetchData()
  // 资源条慢刷新即可；默认 60s（可经 props.interval 覆盖）
  timer = setInterval(fetchData, props.interval ?? 60000)
  clockSecondTimer = setInterval(tickServerClock, 1000)
})

onUnmounted(() => {
  if (timer) {
    clearInterval(timer)
    timer = null
  }
  if (clockSecondTimer) {
    clearInterval(clockSecondTimer)
    clockSecondTimer = null
  }
})
</script>

<style scoped>
.system-monitor-bar {
  display: flex;
  align-items: center;
  gap: 20px;
  padding: 0 16px;
  height: 40px;
  background: #fff;
  border-top: 1px solid #e4e7ed;
  font-size: 12px;
  color: #606266;
  flex-wrap: wrap;
}

.monitor-item {
  display: flex;
  align-items: center;
  gap: 6px;
  white-space: nowrap;
}

.monitor-label {
  color: #909399;
  min-width: 30px;
}

.monitor-value {
  color: #303133;
  font-weight: 500;
}

.monitor-progress {
  width: 60px;
}

.network-item .monitor-value {
  display: flex;
  gap: 10px;
}

.net-dir {
  color: #409eff;
}

.temp-normal {
  color: #67c23a;
}

.temp-warn {
  color: #e6a23c;
}

.temp-high {
  color: #f56c6c;
}

.clock-item {
  margin-left: auto;
}
</style>
