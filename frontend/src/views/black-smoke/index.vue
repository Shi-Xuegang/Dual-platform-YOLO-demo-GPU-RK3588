<template>
  <el-container class="layout-container">
    <!-- 侧边栏 -->
    <el-aside width="210px" class="layout-aside">
      <div class="logo-wrap">
        <el-icon :size="22" color="#409eff"><VideoCamera /></el-icon>
        <span class="logo-text">黑烟检测系统</span>
      </div>
      <el-menu
        :default-active="activeMenu"
        class="side-menu"
        background-color="#001529"
        text-color="#b7bdc6"
        active-text-color="#ffffff"
        @select="handleMenuSelect"
      >
        <el-menu-item index="report-review">
          <el-icon><Document /></el-icon>
          <template #title>上报记录管理</template>
        </el-menu-item>
        <el-menu-item index="nvr-config">
          <el-icon><Camera /></el-icon>
          <template #title>NVR摄像头配置</template>
        </el-menu-item>
        <el-menu-item index="yolo-config">
          <el-icon><Setting /></el-icon>
          <template #title>拉流&推理</template>
        </el-menu-item>
        <el-menu-item index="camera-detect">
          <el-icon><Monitor /></el-icon>
          <template #title>摄像头检测</template>
        </el-menu-item>
        <el-menu-item index="video-test">
          <el-icon><VideoPlay /></el-icon>
          <template #title>视频测试</template>
        </el-menu-item>
        <el-menu-item index="batch-offline">
          <el-icon><FolderOpened /></el-icon>
          <template #title>批量离线检测</template>
        </el-menu-item>
        <el-menu-item index="http-watch">
          <el-icon><Link /></el-icon>
          <template #title>HTTP目录监视</template>
        </el-menu-item>
        <el-menu-item v-if="isAdmin" index="system-config">
          <el-icon><Tools /></el-icon>
          <template #title>系统配置</template>
        </el-menu-item>
      </el-menu>
    </el-aside>

    <el-container>
      <!-- 顶部 Header -->
      <el-header class="layout-header">
        <div class="header-left">
          <div v-if="showDetectLineSwitch" class="line-switch">
            <span class="line-switch-label">当前检测线</span>
            <el-select
              :model-value="currentLine"
              class="line-select"
              placeholder="检测线"
              @change="onDetectLineChange"
            >
              <el-option
                v-for="line in detectLines"
                :key="line"
                :label="`${line} 线`"
                :value="line"
              />
            </el-select>
          </div>
          <span class="system-title">机动车黑烟尾气检测系统</span>
          <el-tag size="small" type="info" effect="plain">{{ deviceLabel }}</el-tag>
        </div>
        <div class="header-right">
          <el-icon><Clock /></el-icon>
          <span class="current-time">{{ currentTime }}</span>
          <el-divider direction="vertical" />
          <el-dropdown @command="handleCommand">
            <span class="user-info">
              <el-icon><UserFilled /></el-icon>
              {{ currentUser }}
              <el-icon class="el-icon--right"><ArrowDown /></el-icon>
            </span>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item command="logout">
                  <el-icon><SwitchButton /></el-icon>
                  退出登录
                </el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </div>
      </el-header>

      <div v-if="offlineBarActive" class="batch-status-bar">
        <div class="batch-status-main">
          <el-tag type="warning" effect="dark" size="small">{{ offlineBarTitle }}</el-tag>
          <el-tag v-if="queueSource" size="small" effect="plain">{{ queueSource }}</el-tag>
          <span class="batch-status-text">
            {{ offlineBarText }}
          </span>
          <el-tag v-if="!batchAllowInterrupt" size="small" type="info" effect="plain">
            已禁止前台打断
          </el-tag>
          <el-tag v-else size="small" type="danger" effect="plain">
            允许前台打断
          </el-tag>
        </div>
        <div class="batch-status-actions">
          <el-button size="small" @click="goOfflinePage">查看</el-button>
        </div>
      </div>

      <!-- 内容区 -->
      <el-main class="layout-main">
        <keep-alive>
          <VideoTest v-if="activeMenu === 'video-test'" />
          <CameraDetect v-else-if="activeMenu === 'camera-detect'" />
          <BatchOffline v-else-if="activeMenu === 'batch-offline'" />
          <HttpWatch v-else-if="activeMenu === 'http-watch'" />
          <YoloConfig v-else-if="activeMenu === 'yolo-config'" />
          <NvrConfig v-else-if="activeMenu === 'nvr-config'" />
          <ReportReview v-else-if="activeMenu === 'report-review'" />
          <SystemConfig v-else-if="activeMenu === 'system-config' && isAdmin" />
        </keep-alive>
      </el-main>

      <!-- 底部系统资源监控条 -->
      <el-footer class="layout-footer">
        <SystemMonitorBar />
      </el-footer>
    </el-container>
  </el-container>
</template>

<script setup lang="ts">
import { ref, computed, watch, onMounted, onUnmounted } from 'vue'
import {
  VideoCamera,
  VideoPlay,
  Monitor,
  Setting,
  Camera,
  Document,
  Clock,
  UserFilled,
  ArrowDown,
  SwitchButton,
  Tools,
  FolderOpened,
  Link
} from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import VideoTest from './video-test/index.vue'
import CameraDetect from './camera-detect/index.vue'
import BatchOffline from './batch-offline/index.vue'
import HttpWatch from './http-watch/index.vue'
import YoloConfig from './yolo-config/index.vue'
import NvrConfig from './nvr-config/index.vue'
import ReportReview from './report-review/index.vue'
import SystemConfig from './system-config/index.vue'
import SystemMonitorBar from '@/components/black-smoke/SystemMonitorBar/index.vue'
import { formatDateTime } from '@/utils/black-smoke/format'
import { getAuthUser } from '@/utils/black-smoke/auth-session'
import { useDetectLine } from '@/composables/useDetectLine'
import { getRuntimeFeatures } from '@/api/black-smoke/system-config'
import { fetchBatchStatus } from '@/api/black-smoke/batch-offline'
import {
  fetchHttpWatchStatus,
  fetchOfflineQueueStatus,
} from '@/api/black-smoke/http-watch'

const { currentLine, detectLines, setDetectLine, setDetectLineCount } = useDetectLine()

async function syncDetectLineCountFromConfig() {
  try {
    const res = await getRuntimeFeatures()
    if (res?.status === 'ok' && res.data) {
      const n = Number(res.data.detectLineCount ?? res.data.maxInferConcurrent ?? 3)
      setDetectLineCount(n)
    }
  } catch {
    /* ignore */
  }
}

type MenuKey =
  | 'video-test'
  | 'camera-detect'
  | 'batch-offline'
  | 'http-watch'
  | 'yolo-config'
  | 'nvr-config'
  | 'report-review'
  | 'system-config'

const MENU_KEYS: MenuKey[] = [
  'video-test',
  'camera-detect',
  'batch-offline',
  'http-watch',
  'yolo-config',
  'nvr-config',
  'report-review',
  'system-config'
]
const ACTIVE_MENU_STORAGE_KEY = 'smoke_active_menu'

function readStoredMenu(): MenuKey {
  try {
    const raw = sessionStorage.getItem(ACTIVE_MENU_STORAGE_KEY) || ''
    if (MENU_KEYS.includes(raw as MenuKey)) {
      // 系统配置仅 admin；刷新后会话清空时应回到列表页
      if (raw === 'system-config' && getAuthUser() !== 'admin') {
        return 'report-review'
      }
      return raw as MenuKey
    }
  } catch {
    /* ignore */
  }
  return 'report-review'
}

const activeMenu = ref<MenuKey>(readStoredMenu())

watch(activeMenu, (key) => {
  try {
    sessionStorage.setItem(ACTIVE_MENU_STORAGE_KEY, key)
  } catch {
    /* ignore */
  }
})

/** 上报记录 / 系统配置不按检测线切换 */
const showDetectLineSwitch = computed(
  () => activeMenu.value !== 'report-review' && activeMenu.value !== 'system-config',
)

const emit = defineEmits<{
  (e: 'logout'): void
}>()

const currentUser = ref(getAuthUser() || '')
const isAdmin = computed(() => currentUser.value === 'admin')

const deviceLabel = ref('检测中...')

const fetchDeviceInfo = async () => {
  try {
    const resp = await fetch('/api/system/env')
    const data = await resp.json()
    const plat = String(data.platform || data.deployment || '').toLowerCase()
    const backend = String(data.inference_backend || '').toLowerCase()
    if (plat === 'gpu' || backend === 'gpu' || backend === 'cuda') {
      deviceLabel.value = data.inference_available === false ? 'GPU（推理不可用）' : 'GPU CUDA'
    } else if (plat === 'rk3588' || backend === 'npu' || backend === 'rknn') {
      deviceLabel.value = data.inference_available === false ? 'RK3588（推理不可用）' : 'RK3588 NPU'
    } else if (backend === 'cpu') {
      deviceLabel.value = 'CPU YOLO'
    } else if (data.inference_available) {
      deviceLabel.value = '推理可用'
    } else {
      deviceLabel.value = '未选择平台'
    }
  } catch {
    deviceLabel.value = '系统'
  }
}

const handleCommand = (command: string) => {
  if (command === 'logout') {
    ElMessage.success('已退出登录')
    emit('logout')
  }
}

const currentTime = ref('')

const handleMenuSelect = (key: string) => {
  activeMenu.value = key as MenuKey
}

const onDetectLineChange = (line: string) => {
  setDetectLine(line)
  ElMessage.success(`已切换到检测线 ${line}`)
}

let timeTimer: ReturnType<typeof setInterval>
let batchPollTimer: ReturnType<typeof setInterval> | null = null

const batchAllowInterrupt = ref(false)
const batchDone = ref(0)
const batchTotal = ref(0)
const batchCurrent = ref('')
const batchState = ref('idle')
const httpWatchState = ref('idle')
const httpWatchMsg = ref('')
const queueSource = ref('')
const queueCurrent = ref('')
const queuePending = ref(0)
const queueActive = ref(false)

const offlineBarActive = computed(() => {
  return (
    batchState.value === 'running' ||
    batchState.value === 'stopping' ||
    httpWatchState.value === 'running' ||
    httpWatchState.value === 'stopping' ||
    queueActive.value
  )
})

const offlineBarTitle = computed(() => {
  if (batchState.value === 'running' || batchState.value === 'stopping') return '批量离线检测'
  if (httpWatchState.value === 'running' || httpWatchState.value === 'stopping') return 'HTTP目录监视'
  return '离线检测队列'
})

const offlineBarText = computed(() => {
  const src = queueSource.value ? `[${queueSource.value}] ` : ''
  const cur = queueCurrent.value || batchCurrent.value || httpWatchMsg.value || ''
  if (batchState.value === 'running' || batchState.value === 'stopping') {
    const st = batchState.value === 'stopping' ? '停止中' : '运行中'
    return `${st} ${batchDone.value}/${batchTotal.value}${cur ? ` · ${src}${cur}` : ''}`
  }
  if (httpWatchState.value === 'running' || httpWatchState.value === 'stopping') {
    const st = httpWatchState.value === 'stopping' ? '停止中' : 'HTTP监视中'
    return `${st}${cur ? ` · ${src}${cur}` : ''} · 排队 ${queuePending.value}`
  }
  return `${src}${cur || '处理中'} · 排队 ${queuePending.value}`
})

function goOfflinePage() {
  if (httpWatchState.value === 'running' || httpWatchState.value === 'stopping') {
    activeMenu.value = 'http-watch'
  } else {
    activeMenu.value = 'batch-offline'
  }
}

async function pollBatchStatus() {
  try {
    const [batchRes, httpRes, qRes] = await Promise.all([
      fetchBatchStatus().catch(() => null),
      fetchHttpWatchStatus().catch(() => null),
      fetchOfflineQueueStatus().catch(() => null),
    ])
    if (batchRes) {
      const d = batchRes.data || {}
      const state = String(d.state || 'idle')
      batchState.value = state
      batchDone.value = Number(d.done || 0)
      batchTotal.value = Number(d.total || 0)
      batchCurrent.value = String(d.currentFile || '')
      batchAllowInterrupt.value = !!d.allowForegroundInterrupt
    }
    if (httpRes) {
      const d = httpRes.data || {}
      // 三线汇总：anyRunning / activeCount；兼容旧扁平 state
      const anyRun = !!(d.anyRunning || d.active || d.state === 'running' || d.state === 'stopping')
      httpWatchState.value = anyRun
        ? String(d.state === 'stopping' ? 'stopping' : 'running')
        : 'idle'
      const n = Number(d.activeCount || (d.activeLines || []).length || 0)
      const msg = String(d.currentDownload || d.message || '')
      httpWatchMsg.value = n > 1 ? `${msg || '多线监视中'}（${n} 线）` : msg
      if (typeof d.allowForegroundInterrupt === 'boolean' && httpWatchState.value !== 'idle') {
        batchAllowInterrupt.value = !!d.allowForegroundInterrupt
      }
    }
    if (qRes) {
      const d = qRes.data || {}
      queueSource.value = String(d.currentSource || '')
      queueCurrent.value = String(d.currentFile || '')
      queuePending.value = Number(d.pending || 0)
      queueActive.value = !!(d.active || d.state === 'running' || d.state === 'stopping')
    }
  } catch {
    /* ignore */
  }
}

onMounted(() => {
  fetchDeviceInfo()
  syncDetectLineCountFromConfig()
  currentTime.value = formatDateTime(new Date())
  timeTimer = setInterval(() => {
    currentTime.value = formatDateTime(new Date())
  }, 1000)
  pollBatchStatus()
  // 闲时顶栏进度条：慢轮询即可（与批量/HTTP 页一致 15s）
  batchPollTimer = setInterval(pollBatchStatus, 15000)
})

onUnmounted(() => {
  clearInterval(timeTimer)
  if (batchPollTimer) {
    clearInterval(batchPollTimer)
    batchPollTimer = null
  }
})
</script>

<style scoped>
.layout-container {
  height: 100vh;
  width: 100%;
}

.layout-aside {
  background-color: #001529;
  color: #fff;
  overflow: hidden;
}

.logo-wrap {
  display: flex;
  align-items: center;
  gap: 8px;
  height: 50px;
  padding: 0 20px;
  background-color: #002140;
  color: #fff;
}

.logo-text {
  font-size: 16px;
  font-weight: 600;
  color: #fff;
}

.side-menu {
  border-right: none;
  height: calc(100vh - 50px);
}

.side-menu:not(.el-menu--collapse) {
  width: 210px;
}

/* 左侧栏菜单文字加大 2px（默认约 14px → 16px） */
.side-menu :deep(.el-menu-item) {
  font-size: 16px;
}

.side-menu :deep(.el-menu-item .el-icon) {
  font-size: 18px;
}

.line-switch {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 4px 10px;
  border-radius: 6px;
  background: #ecf5ff;
  border: 1px solid #b3d8ff;
}

.line-switch-label {
  font-size: 13px;
  font-weight: 600;
  color: #1d4ed8;
  white-space: nowrap;
}

.line-select {
  width: 96px;
}

.line-select :deep(.el-select__wrapper) {
  min-height: 32px;
  box-shadow: 0 0 0 1px #409eff inset;
  background: #fff;
}

.layout-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  background-color: #fff;
  border-bottom: 1px solid #e4e7ed;
  padding: 0 20px;
  height: 50px;
}

.header-left {
  display: flex;
  align-items: center;
  gap: 12px;
}

.system-title {
  font-size: 16px;
  font-weight: 600;
  color: #303133;
}

.header-right {
  display: flex;
  align-items: center;
  gap: 6px;
  color: #606266;
  font-size: 14px;
}

.user-info {
  display: flex;
  align-items: center;
  gap: 4px;
  cursor: pointer;
  color: #303133;
  outline: none;
}

.user-info:hover {
  color: #409eff;
}

.batch-status-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 8px 16px;
  background: #fdf6ec;
  border-bottom: 1px solid #f5dab1;
  color: #8a5a00;
  font-size: 13px;
}

.batch-status-main {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
  flex: 1;
}

.batch-status-text {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.batch-status-actions {
  display: flex;
  gap: 8px;
  flex-shrink: 0;
}

.layout-main {
  background-color: #f0f2f5;
  padding: 16px;
  overflow: auto;
}

.placeholder-wrap {
  display: flex;
  justify-content: center;
  align-items: center;
  height: 100%;
  min-height: 400px;
}

.layout-footer {
  padding: 0;
  background-color: #fff;
  border-top: 1px solid #e4e7ed;
  height: auto !important;
  min-height: 52px;
}

.layout-footer :deep(.system-monitor-bar) {
  border-top: none;
  padding: 6px 20px;
}
</style>
