<template>
  <div class="batch-offline-page" v-loading="loading">
    <div class="page-header">
      <h2>批量离线检测</h2>
      <p class="page-desc">
        从 U 盘或系统盘点选<strong>视频所在文件夹</strong>即可预览/批量检测（不必再填 IP、文件号）。
        可用数量上限先试跑。结果写入上报记录（车牌栏为视频名），默认不外发。
      </p>
    </div>

    <el-row :gutter="16">
      <el-col :span="14">
        <el-card shadow="hover" class="section-card">
          <template #header>
            <div class="card-header">
              <span>扫描配置</span>
              <div class="header-actions">
                <el-button size="small" :loading="refreshingRoots" @click="refreshRoots">
                  刷新磁盘/U盘
                </el-button>
                <el-button size="small" :loading="saving" @click="onSaveConfig">保存配置</el-button>
              </div>
            </div>
          </template>

          <el-form label-width="110px" class="config-form">
            <el-form-item label="根目录">
              <el-select
                v-model="form.rootId"
                filterable
                clearable
                placeholder="选择 U 盘或系统目录"
                style="width: 100%"
                @change="onRootChange"
              >
                <el-option
                  v-for="r in roots"
                  :key="r.id"
                  :label="rootOptionLabel(r)"
                  :value="r.id"
                />
              </el-select>
            </el-form-item>

            <el-form-item label="视频目录">
              <div class="subdir-panel">
                <div class="subdir-toolbar">
                  <el-button size="small" :disabled="!browsePath" @click="goParent">上一级</el-button>
                  <el-button size="small" :disabled="!form.rootId" :loading="loadingDirs" @click="loadDirs()">
                    刷新
                  </el-button>
                  <el-button size="small" type="primary" plain @click="useBrowseAsSubPath">选用当前为检测目录</el-button>
                  <el-button size="small" type="warning" plain @click="clearSubPath">清空</el-button>
                </div>
                <div class="breadcrumb">
                  <button type="button" class="crumb" @click="clearSubPath">根</button>
                  <template v-for="(seg, i) in breadcrumbSegs" :key="i">
                    <span class="crumb-sep">/</span>
                    <button type="button" class="crumb" @click="enterFolder(breadcrumbPath(i))">{{ seg }}</button>
                  </template>
                </div>
                <el-scrollbar max-height="200px" class="subdir-list">
                  <div v-if="!form.rootId" class="subdir-empty">请先选择根目录</div>
                  <div v-else-if="loadingDirs" class="subdir-empty">加载中…</div>
                  <div v-else-if="!dirFolders.length" class="subdir-empty">
                    本层无子文件夹 — 若 mp4 就在本层，直接点「选用当前为检测目录」
                  </div>
                  <button
                    v-for="f in dirFolders"
                    :key="f.path"
                    type="button"
                    class="subdir-item"
                    :class="{ active: form.subPath === f.path }"
                    @click="enterFolder(f.path)"
                  >
                    <span class="subdir-name">{{ f.name }}</span>
                    <span class="subdir-mtime">{{ f.mtime || '' }}</span>
                  </button>
                </el-scrollbar>
                <div class="selected-path">
                  已选检测目录：<b>{{ form.subPath || '（根目录）' }}</b>
                </div>
              </div>
            </el-form-item>

            <el-form-item label="定位方式">
              <el-radio-group v-model="form.folderMode" size="small">
                <el-radio-button label="direct">直接点选目录</el-radio-button>
                <el-radio-button label="ipFileNo">IP+文件号（旧）</el-radio-button>
              </el-radio-group>
            </el-form-item>

            <template v-if="form.folderMode === 'ipFileNo'">
              <el-form-item label="IP">
                <el-input v-model="form.ip" clearable placeholder="例如 160.169.13.202" />
              </el-form-item>
              <el-form-item label="文件号">
                <el-input v-model="form.fileNo" clearable placeholder="例如 5_1，将拼成 IP_文件号" />
              </el-form-item>
              <el-alert
                type="info"
                :closable="false"
                show-icon
                class="mb-12"
                title="旧模式：在上面选中的「视频目录」之下，再进入 IP_文件号 文件夹"
              />
            </template>

            <el-form-item label="起始时间">
              <el-date-picker
                v-model="sincePicker"
                type="datetime"
                value-format="YYYY-MM-DD HH:mm:ss"
                format="YYYY-MM-DD HH:mm:ss"
                placeholder="从此时间起（按文件修改时间）"
                style="width: 100%"
              />
            </el-form-item>

            <el-form-item label="数量上限">
              <el-input-number
                v-model="form.limitCount"
                :min="0"
                :max="99999"
                :step="1"
                controls-position="right"
              />
              <el-text class="hint" type="info">按修改时间升序取前 N 个；填 0 表示全部</el-text>
            </el-form-item>

            <el-form-item label="检测线">
              <el-select v-model="form.line" clearable placeholder="可选，默认当前检测线" style="width: 180px">
                <el-option v-for="line in detectLines" :key="line" :label="`${line} 线`" :value="line" />
              </el-select>
              <el-text class="hint" type="info">留空则使用顶部当前检测线对应模型</el-text>
            </el-form-item>

            <el-form-item label="允许前台打断">
              <el-switch
                v-model="form.allowForegroundInterrupt"
                active-text="开"
                inactive-text="关"
                @change="onInterruptSwitch"
              />
              <el-text class="hint" type="info">
                默认关闭：批量运行中禁止视频测试/摄像头检测启动。开启后前台可打断并停止批量队列。车检信号始终优先。
              </el-text>
            </el-form-item>

            <el-form-item label="目标文件夹">
              <el-text truncated>{{ folderPreview }}</el-text>
            </el-form-item>

            <el-alert
              v-if="usbHint"
              :title="usbHint"
              type="warning"
              :closable="false"
              show-icon
              class="mb-12"
            />

            <el-form-item>
              <el-button type="primary" :loading="previewing" @click="onPreview">预览列表</el-button>
              <el-button
                type="success"
                :loading="starting"
                :disabled="status.state === 'running' || status.state === 'stopping'"
                @click="onStart"
              >
                开始批量检测
              </el-button>
              <el-button
                type="danger"
                plain
                :loading="stopping"
                :disabled="status.state !== 'running' && status.state !== 'stopping'"
                @click="onStop"
              >
                停止
              </el-button>
            </el-form-item>
          </el-form>
        </el-card>
      </el-col>

      <el-col :span="10">
        <el-card shadow="hover" class="section-card">
          <template #header>
            <div class="card-header">
              <span>运行进度</span>
              <el-tag :type="statusTagType" size="small">{{ statusLabel }}</el-tag>
            </div>
          </template>

          <el-descriptions :column="1" size="small" border>
            <el-descriptions-item label="消息">{{ status.message || '-' }}</el-descriptions-item>
            <el-descriptions-item label="目录">{{ status.folder || '-' }}</el-descriptions-item>
            <el-descriptions-item label="当前文件">{{ status.currentFile || '-' }}</el-descriptions-item>
            <el-descriptions-item label="进度">
              {{ status.done || 0 }} / {{ status.total || 0 }}
              （失败 {{ status.failed || 0 }}，跳过 {{ status.skipped || 0 }}）
            </el-descriptions-item>
            <el-descriptions-item label="开始">{{ status.startedAt || '-' }}</el-descriptions-item>
            <el-descriptions-item label="结束">{{ status.finishedAt || '-' }}</el-descriptions-item>
          </el-descriptions>

          <el-progress
            class="progress-bar"
            :percentage="progressPercent"
            :status="progressStatus"
          />

          <div v-if="(status.errors || []).length" class="error-box">
            <div class="error-title">失败明细</div>
            <el-scrollbar max-height="160px">
              <div v-for="(e, idx) in status.errors" :key="idx" class="error-line">
                {{ e.file }}：{{ e.message }}
              </div>
            </el-scrollbar>
          </div>
        </el-card>
      </el-col>
    </el-row>

    <el-card shadow="hover" class="section-card list-card">
      <template #header>
        <div class="card-header">
          <span>待测视频预览</span>
          <el-tag size="small" type="info">{{ previewCountLabel }}</el-tag>
        </div>
      </template>
      <el-table :data="previewVideos" stripe height="360" empty-text="请先预览或确认目录下有符合条件的 mp4">
        <el-table-column type="index" width="60" label="#" />
        <el-table-column prop="name" label="文件名" min-width="260" show-overflow-tooltip />
        <el-table-column prop="stem" label="写入车牌栏" min-width="220" show-overflow-tooltip />
        <el-table-column prop="mtime" label="修改时间" width="180" />
        <el-table-column prop="sizeMb" label="大小(MB)" width="100" />
      </el-table>
    </el-card>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  fetchBatchRoots,
  fetchBatchDirs,
  fetchBatchConfig,
  saveBatchConfig,
  previewBatch,
  startBatch,
  stopBatch,
  fetchBatchStatus,
  type BatchOfflineConfig,
  type BatchOfflineStatus,
  type BatchVideoItem,
  type BatchDirFolder,
} from '@/api/black-smoke/batch-offline'
import { useDetectLine } from '@/composables/useDetectLine'

const { currentLine, detectLines } = useDetectLine()

const loading = ref(false)
const refreshingRoots = ref(false)
const saving = ref(false)
const previewing = ref(false)
const starting = ref(false)
const stopping = ref(false)
const loadingDirs = ref(false)

const roots = ref<Array<{ id: string; label: string; path: string; displayPath?: string }>>([])
const usbHint = ref('')
const previewVideos = ref<BatchVideoItem[]>([])
const previewFolder = ref('')
const matchedCount = ref(0)

const browsePath = ref('')
const dirFolders = ref<BatchDirFolder[]>([])

const form = reactive<BatchOfflineConfig>({
  rootId: '',
  subPath: '',
  folderMode: 'direct',
  ip: '',
  fileNo: '',
  sinceDatetime: '2026-09-21 12:00:00',
  line: '',
  allowForegroundInterrupt: false,
  limitCount: 10,
})

const sincePicker = computed({
  get: () => form.sinceDatetime || '',
  set: (v: string) => {
    form.sinceDatetime = v || ''
  },
})

const status = reactive<BatchOfflineStatus>({
  state: 'idle',
  message: '',
  folder: '',
  total: 0,
  done: 0,
  failed: 0,
  skipped: 0,
  currentFile: '',
  currentTaskId: '',
  startedAt: '',
  finishedAt: '',
  errors: [],
  queue: [],
})

function maskDisplayPath(p: string) {
  return String(p || '')
    .replace(/\/mnt\/usb_[^/]+/gi, '/mnt/usb_***')
    .replace(/^\/media\/[^/]+\//, '/media/***/')
    .replace(/^\/run\/media\/[^/]+\//, '/run/media/***/')
}

function rootOptionLabel(r: { label: string; path: string; displayPath?: string }) {
  const shown = r.displayPath || maskDisplayPath(r.path)
  return `${r.label}  (${shown})`
}

const breadcrumbSegs = computed(() => (browsePath.value || '').split('/').filter(Boolean))

function breadcrumbPath(index: number) {
  return breadcrumbSegs.value.slice(0, index + 1).join('/')
}

const folderPreview = computed(() => {
  const root = roots.value.find((r) => r.id === form.rootId)
  if (!root) return '（请先选择根目录）'
  const rootShown = root.displayPath || maskDisplayPath(root.path)
  const mid = (form.subPath || '').replace(/\\/g, '/').replace(/^\/+|\/+$/g, '')
  if (form.folderMode === 'ipFileNo') {
    const name = `${(form.ip || '').trim()}_${(form.fileNo || '').trim()}`
    return [rootShown, mid, name].filter(Boolean).join('/').replace(/\/+/g, '/')
  }
  return [rootShown, mid].filter(Boolean).join('/').replace(/\/+/g, '/') || rootShown
})

const previewCountLabel = computed(() => {
  const n = previewVideos.value.length
  const m = matchedCount.value
  if (m > n && n > 0) return `本次 ${n} / 匹配 ${m}`
  return `共 ${n} 个`
})

const statusLabel = computed(() => {
  if (status.state === 'running') return '运行中'
  if (status.state === 'stopping') return '停止中'
  return '空闲'
})

const statusTagType = computed(() => {
  if (status.state === 'running') return 'success'
  if (status.state === 'stopping') return 'warning'
  return 'info'
})

const progressPercent = computed(() => {
  const total = Number(status.total || 0)
  if (total <= 0) return 0
  const finished = Number(status.done || 0) + Number(status.failed || 0) + Number(status.skipped || 0)
  return Math.min(100, Math.round((finished / total) * 100))
})

const progressStatus = computed(() => {
  if (status.state === 'running' || status.state === 'stopping') return undefined
  if ((status.failed || 0) > 0) return 'warning'
  if ((status.done || 0) > 0 && status.state === 'idle') return 'success'
  return undefined
})

let pollTimer: ReturnType<typeof setInterval> | null = null

function applyStatus(data: any) {
  if (!data || typeof data !== 'object') return
  Object.assign(status, {
    state: data.state || 'idle',
    message: data.message || '',
    folder: data.folder || '',
    total: data.total || 0,
    done: data.done || 0,
    failed: data.failed || 0,
    skipped: data.skipped || 0,
    currentFile: data.currentFile || '',
    currentTaskId: data.currentTaskId || '',
    startedAt: data.startedAt || '',
    finishedAt: data.finishedAt || '',
    errors: Array.isArray(data.errors) ? data.errors : [],
    queue: Array.isArray(data.queue) ? data.queue : [],
    allowForegroundInterrupt: !!data.allowForegroundInterrupt,
    active: !!data.active,
  })
  if (typeof data.allowForegroundInterrupt === 'boolean') {
    form.allowForegroundInterrupt = data.allowForegroundInterrupt
  }
}

async function loadDirs(path?: string) {
  if (!form.rootId) {
    dirFolders.value = []
    browsePath.value = ''
    return
  }
  const target = path !== undefined ? path : browsePath.value
  loadingDirs.value = true
  try {
    const res = await fetchBatchDirs(form.rootId, target)
    const d = res.data || {}
    browsePath.value = d.path || ''
    dirFolders.value = Array.isArray(d.folders) ? d.folders : []
  } catch (e: any) {
    dirFolders.value = []
    ElMessage.error(e?.message || '列出子目录失败')
  } finally {
    loadingDirs.value = false
  }
}

function enterFolder(relPath: string) {
  form.subPath = relPath || ''
  loadDirs(relPath || '')
}

function goParent() {
  const parts = (browsePath.value || '').split('/').filter(Boolean)
  parts.pop()
  const parent = parts.join('/')
  form.subPath = parent
  loadDirs(parent)
}

function useBrowseAsSubPath() {
  form.subPath = browsePath.value || ''
  form.folderMode = 'direct'
  ElMessage.success(form.subPath ? `已选检测目录：${form.subPath}` : '已选根目录作为检测目录')
}

function clearSubPath() {
  form.subPath = ''
  loadDirs('')
}

function syncBrowseFromSubPath() {
  const mid = (form.subPath || '').replace(/\\/g, '/').replace(/^\/+|\/+$/g, '')
  form.subPath = mid
  loadDirs(mid)
}

async function onRootChange() {
  form.subPath = ''
  browsePath.value = ''
  await loadDirs('')
}

async function refreshRoots() {
  refreshingRoots.value = true
  try {
    const res = await fetchBatchRoots()
    roots.value = Array.isArray(res.data) ? res.data : []
    const usb = res.usb || {}
    if (usb.message) {
      usbHint.value = String(usb.message)
    } else if (usb.hint) {
      usbHint.value = String(usb.hint)
    } else {
      usbHint.value = ''
    }
    if (!form.rootId && roots.value.length) {
      const usbRoot = roots.value.find((r) => String(r.id).startsWith('usb'))
      form.rootId = (usbRoot || roots.value[0]).id
    }
    if (form.rootId) {
      await loadDirs(form.subPath || '')
    }
  } catch (e: any) {
    ElMessage.error(e?.message || '刷新根目录失败')
  } finally {
    refreshingRoots.value = false
  }
}

async function loadConfig() {
  try {
    const res = await fetchBatchConfig()
    const d = res.data || {}
    form.rootId = d.rootId || form.rootId
    form.subPath = d.subPath || ''
    form.folderMode = d.folderMode === 'ipFileNo' ? 'ipFileNo' : 'direct'
    form.ip = d.ip || ''
    form.fileNo = d.fileNo || ''
    form.sinceDatetime = d.sinceDatetime || form.sinceDatetime
    form.line = d.line || ''
    form.allowForegroundInterrupt = !!d.allowForegroundInterrupt
    const lim = Number(d.limitCount)
    form.limitCount = Number.isFinite(lim) ? lim : 10
    browsePath.value = form.subPath || ''
    if (form.rootId) {
      await loadDirs(form.subPath || '')
    }
  } catch (e: any) {
    ElMessage.error(e?.message || '加载配置失败')
  }
}

async function onInterruptSwitch(val: string | number | boolean) {
  const on = !!val
  form.allowForegroundInterrupt = on
  try {
    await saveBatchConfig({ allowForegroundInterrupt: on })
    ElMessage.success(on ? '已允许前台打断批量' : '已禁止前台打断批量（默认）')
  } catch (e: any) {
    form.allowForegroundInterrupt = !on
    ElMessage.error(e?.message || '保存开关失败')
  }
}

async function onSaveConfig() {
  saving.value = true
  try {
    await saveBatchConfig({ ...form })
    ElMessage.success('配置已保存')
  } catch (e: any) {
    ElMessage.error(e?.message || '保存失败')
  } finally {
    saving.value = false
  }
}

function payload() {
  return {
    rootId: form.rootId,
    subPath: form.subPath,
    folderMode: form.folderMode === 'ipFileNo' ? 'ipFileNo' : 'direct',
    ip: form.ip,
    fileNo: form.fileNo,
    sinceDatetime: form.sinceDatetime,
    line: form.line || currentLine.value || '',
    allowForegroundInterrupt: !!form.allowForegroundInterrupt,
    limitCount: Number(form.limitCount) || 0,
  }
}

function applyPreviewMeta(data: any) {
  previewVideos.value = Array.isArray(data.videos) ? data.videos : []
  previewFolder.value = data.folder || ''
  matchedCount.value = Number(data.matchedCount || previewVideos.value.length) || 0
}

async function onPreview() {
  previewing.value = true
  try {
    const res = await previewBatch(payload())
    const data = res.data || {}
    applyPreviewMeta(data)
    const n = previewVideos.value.length
    const m = matchedCount.value
    if (m > n) {
      ElMessage.success(`匹配 ${m} 个，按上限取前 ${n} 个`)
    } else {
      ElMessage.success(`找到 ${n} 个视频`)
    }
  } catch (e: any) {
    previewVideos.value = []
    matchedCount.value = 0
    ElMessage.error(e?.message || '预览失败')
  } finally {
    previewing.value = false
  }
}

async function onStart() {
  if (!form.rootId) {
    ElMessage.warning('请先选择根目录')
    return
  }
  const lim = Number(form.limitCount) || 0
  const limText = lim > 0 ? `本次最多 ${lim} 个（mtime 升序）` : '全部符合条件的视频'
  try {
    await ElMessageBox.confirm(
      `将从 ${form.sinceDatetime || '最早'} 起串行检测。\n${limText}。\n车牌栏写入视频名；结果写入上报记录，默认不外发。`,
      '开始批量离线检测',
      { type: 'warning', confirmButtonText: '开始', cancelButtonText: '取消' }
    )
  } catch {
    return
  }
  starting.value = true
  try {
    const res = await startBatch(payload())
    if (res.preview) applyPreviewMeta(res.preview)
    applyStatus(res.status || {})
    if (res.conflictHint) {
      ElMessage.warning(String(res.conflictHint))
    }
    ElMessage.success(res.message || '已启动')
    startPolling()
  } catch (e: any) {
    ElMessage.error(e?.message || '启动失败')
  } finally {
    starting.value = false
  }
}

async function onStop() {
  stopping.value = true
  try {
    const res = await stopBatch()
    applyStatus(res.status || {})
    ElMessage.success(res.message || '已请求停止')
  } catch (e: any) {
    ElMessage.error(e?.message || '停止失败')
  } finally {
    stopping.value = false
  }
}

async function pollStatus() {
  try {
    const res = await fetchBatchStatus()
    applyStatus(res.data || {})
    if (status.state !== 'running' && status.state !== 'stopping') {
      stopPolling()
    }
  } catch {
    /* ignore transient */
  }
}

function startPolling() {
  stopPolling()
  pollTimer = setInterval(pollStatus, 15000)
  pollStatus()
}

function stopPolling() {
  if (pollTimer) {
    clearInterval(pollTimer)
    pollTimer = null
  }
}

onMounted(async () => {
  loading.value = true
  try {
    await refreshRoots()
    await loadConfig()
    await pollStatus()
    if (status.state === 'running' || status.state === 'stopping') {
      startPolling()
    }
  } finally {
    loading.value = false
  }
})

onUnmounted(() => {
  stopPolling()
})
</script>

<style scoped>
.batch-offline-page {
  padding: 4px 2px 20px;
}
.page-header h2 {
  margin: 0 0 6px;
  font-size: 20px;
}
.page-desc {
  margin: 0 0 16px;
  color: #606266;
  font-size: 13px;
  line-height: 1.5;
}
.section-card {
  margin-bottom: 16px;
}
.card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.header-actions {
  display: flex;
  gap: 8px;
}
.config-form .hint {
  margin-left: 10px;
  font-size: 12px;
}
.mb-12 {
  margin-bottom: 12px;
}
.progress-bar {
  margin-top: 16px;
}
.error-box {
  margin-top: 12px;
  padding: 8px 10px;
  background: #fef0f0;
  border-radius: 4px;
  color: #c45656;
  font-size: 12px;
}
.error-title {
  font-weight: 600;
  margin-bottom: 6px;
}
.error-line {
  line-height: 1.5;
  margin-bottom: 4px;
}
.list-card {
  margin-top: 0;
}
.subdir-panel {
  width: 100%;
  border: 1px solid #e4e7ed;
  border-radius: 4px;
  padding: 8px;
  background: #fafafa;
}
.subdir-toolbar {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-bottom: 6px;
}
.subdir-crumb {
  font-size: 12px;
  color: #606266;
  margin-bottom: 6px;
  word-break: break-all;
}
.subdir-list {
  border: 1px solid #ebeef5;
  border-radius: 4px;
  background: #fff;
  margin-bottom: 8px;
}
.subdir-empty {
  padding: 16px;
  text-align: center;
  color: #909399;
  font-size: 13px;
}
.subdir-item {
  display: flex;
  width: 100%;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 8px 10px;
  border: 0;
  border-bottom: 1px solid #f0f2f5;
  background: transparent;
  cursor: pointer;
  text-align: left;
  font-size: 13px;
  color: #303133;
}
.subdir-item:last-child {
  border-bottom: 0;
}
.subdir-item:hover {
  background: #ecf5ff;
}
.subdir-item.active {
  background: #d9ecff;
}
.subdir-name {
  font-weight: 500;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.subdir-mtime {
  flex-shrink: 0;
  color: #909399;
  font-size: 12px;
}
.subdir-input {
  width: 100%;
}
.breadcrumb {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 2px;
  margin-bottom: 8px;
  font-size: 12px;
}
.crumb {
  border: 0;
  background: transparent;
  color: #409eff;
  cursor: pointer;
  padding: 0 2px;
  font-size: 12px;
}
.crumb:hover {
  text-decoration: underline;
}
.crumb-sep {
  color: #c0c4cc;
}
.selected-path {
  font-size: 12px;
  color: #606266;
  word-break: break-all;
}
</style>
