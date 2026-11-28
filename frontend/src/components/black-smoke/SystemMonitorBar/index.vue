<template>
  <div class="system-monitor-bar">
    <div class="monitor-item platform-item" :title="platformHint">
      <el-icon><Monitor /></el-icon>
      <span class="monitor-label">平台</span>
      <span class="monitor-value">{{ platformLabel }}</span>
    </div>

    <div class="monitor-item">
      <el-icon><Cpu /></el-icon>
      <span class="monitor-label">CPU</span>
      <el-progress
        :percentage="safePercent(data?.cpu.percent)"
        :stroke-width="10"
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
        :stroke-width="10"
        :show-text="false"
        class="monitor-progress"
      />
      <span class="monitor-value">
        {{ formatPercent(data?.memory.percent) }}
        <span class="monitor-sub">{{ memText }}</span>
      </span>
    </div>

    <div class="monitor-item accel-item" :title="accelHint">
      <el-icon><MagicStick /></el-icon>
      <span class="monitor-label">{{ accelLabel }}</span>
      <el-progress
        :percentage="safePercent(accelPercent)"
        :stroke-width="10"
        :show-text="false"
        class="monitor-progress"
      />
      <span class="monitor-value">
        {{ accelText }}
        <span v-if="accelExtra" class="monitor-sub">{{ accelExtra }}</span>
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
        :stroke-width="10"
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
      title="服务器系统时间"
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
import {
  Cpu, Collection, MagicStick, MostlyCloudy, Folder, Connection, Clock, Monitor,
} from '@element-plus/icons-vue'
import {
  getSystemMonitor, getSystemClock,
  type SystemMonitorData, type SystemClockData,
} from '@/api/black-smoke/system-monitor'

const props = defineProps<{
  /** 轮询间隔毫秒；默认 5s（后端 1s 采样，此处不必过高频） */
  interval?: number
}>()

const data = ref<SystemMonitorData | null>(null)
const clock = ref<SystemClockData | null>(null)
const displayServerTime = ref('-')
let timer: ReturnType<typeof setInterval> | null = null
let clockTick = 0
let clockSecondTimer: ReturnType<typeof setInterval> | null = null
let serverEpochBase = 0
let localEpochBase = 0

const isRk = computed(() => {
  const p = String(data.value?.platform || '').toLowerCase()
  if (p === 'rk3588') return true
  if (p === 'gpu') return false
  // 回落：有 NPU 核数据则视为板端
  return Array.isArray(data.value?.npu?.cores) && (data.value?.npu?.cores?.length || 0) > 0
})

const isGpu = computed(() => {
  const p = String(data.value?.platform || '').toLowerCase()
  if (p === 'gpu') return true
  if (p === 'rk3588') return false
  return data.value?.gpu?.percent != null || !!data.value?.gpu?.name
})

const platformLabel = computed(() => {
  if (isRk.value) return 'RK3588'
  if (isGpu.value) return 'GPU'
  return '未识别'
})

const platformHint = computed(() => {
  if (isRk.value) return '当前算力平台：RK3588（NPU 推理）'
  if (isGpu.value) {
    const name = data.value?.gpu?.name
    return name ? `当前算力平台：GPU（${name}）` : '当前算力平台：GPU（CUDA）'
  }
  return '尚未识别平台；请先在系统配置选择 GPU / RK3588'
})

const accelLabel = computed(() => (isRk.value ? 'NPU' : 'GPU'))

const accelHint = computed(() => {
  if (isRk.value) {
    const st = data.value?.npu?.status
    if (st === 'no_permission') {
      return '读不到 NPU 负载（多为无 debugfs 权限）。可在板端执行：sudo cat /sys/kernel/debug/rknpu/load'
    }
    if (st === 'unavailable') return '本机未检测到 RKNPU 负载节点'
    const cores = data.value?.npu?.cores || []
    if (cores.length) {
      return `NPU 各核负载：${cores.map((v, i) => `Core${i} ${Number(v).toFixed(0)}%`).join(' / ')}`
    }
    return '黑烟 YOLO 使用 RKNN NPU；拉流/OCR/画框仍可能占用 CPU'
  }
  const name = data.value?.gpu?.name
  const memU = data.value?.gpu?.mem_used_mb
  const memT = data.value?.gpu?.mem_total_mb
  const parts = [
    name ? `GPU：${name}` : 'GPU（CUDA + Ultralytics）',
    memU != null && memT != null ? `显存 ${formatMb(memU)} / ${formatMb(memT)}` : '',
  ].filter(Boolean)
  return parts.join(' · ')
})

const accelPercent = computed(() => {
  if (isRk.value) return data.value?.npu?.percent
  return data.value?.gpu?.percent ?? data.value?.npu?.percent
})

const accelText = computed(() => {
  if (isRk.value) {
    const st = data.value?.npu?.status
    if (data.value?.npu?.percent != null) return formatPercent(data.value.npu.percent)
    if (st === 'no_permission') return '无权限'
    if (st === 'unavailable') return '不可用'
    return '-'
  }
  if (data.value?.gpu?.percent != null) return formatPercent(data.value.gpu.percent)
  if (data.value?.gpu?.name) return String(data.value.gpu.name)
  return '-'
})

const accelExtra = computed(() => {
  if (isRk.value) {
    const cores = data.value?.npu?.cores || []
    const freq = data.value?.npu?.freq_mhz
    const bits: string[] = []
    if (cores.length) {
      bits.push(cores.map((v) => `${Number(v).toFixed(0)}%`).join('/'))
    }
    if (freq != null && !Number.isNaN(freq) && freq >= 50 && freq <= 2000) {
      bits.push(`${Math.round(freq)}MHz`)
    }
    return bits.length ? bits.join(' · ') : ''
  }
  const memU = data.value?.gpu?.mem_used_mb
  const memT = data.value?.gpu?.mem_total_mb
  if (memU != null && memT != null && memT > 0) {
    return `${formatMb(memU)}/${formatMb(memT)}`
  }
  return ''
})

const memText = computed(() => {
  const u = data.value?.memory.used_gb
  const t = data.value?.memory.total_gb
  if (u == null || t == null) return ''
  return `${u}/${t}GB`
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

async function fetchData() {
  const snapshot = await getSystemMonitor()
  if (snapshot) {
    data.value = snapshot
  }
  // 资源约 5s 一轮；时钟约每 5 次对一次服务器时间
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

function formatMb(mb: number): string {
  if (mb >= 1024) return `${(mb / 1024).toFixed(1)}G`
  return `${Math.round(mb)}M`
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
  timer = setInterval(fetchData, props.interval ?? 5000)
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
  gap: 18px;
  padding: 6px 16px;
  min-height: 48px;
  background: #fff;
  border-top: 1px solid #e4e7ed;
  font-size: 14px;
  color: #606266;
  flex-wrap: wrap;
}

.monitor-item {
  display: flex;
  align-items: center;
  gap: 7px;
  white-space: nowrap;
}

.monitor-label {
  color: #909399;
  min-width: 32px;
  font-size: 13px;
  font-weight: 500;
}

.monitor-value {
  color: #303133;
  font-weight: 600;
  font-size: 14px;
}

.monitor-sub {
  margin-left: 4px;
  color: #909399;
  font-weight: 500;
  font-size: 13px;
}

.monitor-progress {
  width: 72px;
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

.platform-item .monitor-value {
  color: #409eff;
}
</style>
