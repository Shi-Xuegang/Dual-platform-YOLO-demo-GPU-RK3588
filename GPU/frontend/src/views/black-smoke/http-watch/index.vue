<template>
  <div class="http-watch-page" v-loading="loading">
    <div class="page-header">
      <div class="page-header-main">
        <h2>HTTP 目录监视</h2>
        <el-tag :type="stateTagType" effect="dark" size="small">{{ stateLabel }}</el-tag>
      </div>
      <p class="page-desc">
        下载可三线并行；YOLO 检测最多 {{ parallelLimit }} 路并行（可下方调整）。点选线号编辑本线。
      </p>
    </div>

    <!-- ========== 共用区（紧凑） ========== -->
    <div class="shared-compact">
      <div class="shared-compact-top">
        <div class="shared-compact-lines">
          <button
            v-for="ln in detectLines"
            :key="ln"
            type="button"
            class="line-chip"
            :class="{ active: activeLine === ln }"
            @click="onSelectWatchLine(ln)"
          >
            <span class="line-chip-name">{{ ln }}</span>
            <el-tag :type="lineChipTagType(ln)" size="small" effect="plain">
              {{ lineChipLabel(ln) }}
            </el-tag>
            <span class="line-chip-meta">
              {{ lineOverview(ln).downloaded }}/{{ lineOverview(ln).enqueued }}/{{ lineOverview(ln).detectDone }}
            </span>
          </button>
        </div>
        <div class="shared-compact-tags">
          <el-tag :type="sharedQueueTagType" size="small" effect="dark">{{ sharedQueueStateLabel }}</el-tag>
          <el-tag size="small" type="warning" effect="plain">
            并行 {{ queueRunningCount }}/{{ parallelLimit }}
          </el-tag>
          <el-tag size="small" type="info">排队 {{ queuePending }}</el-tag>
          <el-tag size="small" type="success" effect="plain">完成 {{ queueDone }}</el-tag>
        </div>
      </div>

      <div class="shared-parallel-row">
        <span class="shared-parallel-label">YOLO 并行路数</span>
        <el-radio-group
          v-model="parallelLimit"
          size="small"
          :disabled="savingParallel"
          @change="onParallelLimitChange"
        >
          <el-radio-button :value="1">1</el-radio-button>
          <el-radio-button :value="2">2</el-radio-button>
          <el-radio-button :value="3">3</el-radio-button>
          <el-radio-button :value="4">4</el-radio-button>
        </el-radio-group>
        <span class="muted">摄像头 / 离线队列共用；建议空闲时改</span>
      </div>

      <el-scrollbar max-height="168" class="shared-queue-scroll">
        <div v-if="!sharedQueueRows.length" class="shared-queue-empty">检测队列空闲</div>
        <div
          v-for="(row, idx) in sharedQueueRows"
          :key="`${row.role}-${row.source}-${row.name}-${idx}`"
          class="queue-row"
          :class="{ active: row.role === '检测中' || row.role === '启动中' || row.role === '停止中' }"
        >
          <el-tag
            size="small"
            :type="
              row.role === '检测中' || row.role === '启动中'
                ? 'danger'
                : row.role === '停止中'
                  ? 'warning'
                  : 'info'
            "
            effect="plain"
            class="queue-row-role"
          >
            {{ row.role }}
          </el-tag>
          <el-tag v-if="row.source" size="small" type="warning" effect="plain">{{ row.source }}</el-tag>
          <span class="queue-row-name" :title="row.name">{{ row.name || '—' }}</span>
        </div>
      </el-scrollbar>
    </div>

    <!-- ========== 本线区 ========== -->
    <div class="line-section-banner">
      <div class="line-section-title">
        <span>本线</span>
        <el-tag type="primary" effect="dark" size="small">{{ activeLine }}</el-tag>
        <el-tag :type="stateTagType" size="small">{{ stateLabel }}</el-tag>
      </div>
    </div>

    <div class="action-bar">
      <div class="action-left">
        <el-button type="primary" :loading="previewing" @click="onPreview">预览视频</el-button>
        <el-button type="success" :loading="starting" :disabled="isBusy" @click="onStart">
          开启监视
        </el-button>
        <el-button type="danger" plain :loading="stopping" :disabled="!isBusy" @click="onStop">
          停止本线
        </el-button>
        <el-button :loading="saving" @click="onSave">保存本线配置</el-button>
      </div>
      <div class="action-right">
        <span class="muted">本线最近轮询</span>
        <b>{{ status.lastPollAt || '—' }}</b>
      </div>
    </div>

    <div class="stat-grid line-stats">
      <div class="stat-card">
        <div class="stat-label">本线已下载</div>
        <div class="stat-value">{{ status.downloaded || 0 }}</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">本线已入队</div>
        <div class="stat-value">{{ status.enqueued || 0 }}</div>
      </div>
      <div class="stat-card ok">
        <div class="stat-label">本线检测完成</div>
        <div class="stat-value">{{ status.detectDone || 0 }}</div>
      </div>
      <div class="stat-card" :class="{ bad: (status.detectFailed || 0) > 0 }">
        <div class="stat-label">本线检测失败</div>
        <div class="stat-value">{{ status.detectFailed || 0 }}</div>
      </div>
    </div>

    <el-row :gutter="16">
      <el-col :span="14">
        <el-card shadow="never" class="section-card">
          <template #header>
            <div class="card-header">
              <span>连接与目录（{{ activeLine }} 线）</span>
              <el-button size="small" :disabled="!form.baseUrl" :loading="loadingDirs" @click="loadDirs()">
                刷新目录
              </el-button>
            </div>
          </template>

          <el-form label-width="96px" class="config-form">
            <el-form-item label="电脑地址">
              <el-input
                v-model="form.baseUrl"
                clearable
                placeholder="例如 http://192.168.40.133:21345/"
                @change="onBaseUrlChange"
              />
              <div class="field-tip">你电脑上先启动 HTTP 服务；不要填 GPU 的 127.0.0.1</div>
            </el-form-item>

            <el-form-item label="选择目录">
              <div class="subdir-panel">
                <div class="subdir-toolbar">
                  <el-button size="small" :disabled="!browsePath" @click="goParent">上一级</el-button>
                  <el-button size="small" @click="useBrowseAsRelPath">选用当前</el-button>
                  <el-button size="small" type="warning" plain @click="clearRelPath">清空</el-button>
                </div>
                <div class="breadcrumb">
                  <button type="button" class="crumb" @click="goBrowseRoot">根目录</button>
                  <template v-for="(seg, i) in breadcrumbSegs" :key="i">
                    <span class="crumb-sep">/</span>
                    <button type="button" class="crumb" @click="enterFolder(breadcrumbPath(i))">
                      {{ seg }}
                    </button>
                  </template>
                </div>
                <el-scrollbar max-height="200px" class="subdir-list">
                  <div v-if="!form.baseUrl" class="subdir-empty">请先填写电脑地址</div>
                  <div v-else-if="loadingDirs" class="subdir-empty">正在读取远程目录…</div>
                  <div v-else-if="!dirFolders.length" class="subdir-empty">
                    本层没有子文件夹，可直接点「预览视频」
                  </div>
                  <button
                    v-for="f in dirFolders"
                    :key="f.path"
                    type="button"
                    class="subdir-item"
                    :class="{ active: isActiveFolder(f.path) }"
                    @click="enterFolder(f.path)"
                  >
                    <span class="folder-ico">[目录]</span>
                    <span class="subdir-name">{{ f.name }}</span>
                  </button>
                </el-scrollbar>
                <div class="selected-path">
                  已选：<b>{{ form.relPath || '（根目录）' }}</b>
                </div>
              </div>
            </el-form-item>
          </el-form>
        </el-card>

        <el-card shadow="never" class="section-card">
          <template #header>
            <span>过滤与选项（{{ activeLine }} 线）</span>
          </template>
          <el-form label-width="96px" class="config-form">
            <el-form-item label="起始时间">
              <el-date-picker
                v-model="sincePicker"
                type="datetime"
                value-format="YYYY-MM-DD HH:mm:ss"
                format="YYYY-MM-DD HH:mm:ss"
                placeholder="只处理此时间及之后的视频"
                style="width: 100%"
              />
            </el-form-item>
            <el-form-item label="已处理进度">
              <div class="progress-reset-row">
                <span>{{ status.processedProgress || '尚未成功处理过' }}</span>
                <el-button
                  size="small"
                  plain
                  type="warning"
                  :loading="resettingProgress"
                  @click="onResetProgress"
                >
                  重置已处理进度
                </el-button>
              </div>
              <div class="field-tip">
                仅展示最近完成时间，不参与跳过；是否已处理看去重标记。重置会：清已处理标记、进度回到起始时间，并清零本线「下载/入队/完成」计数。
              </div>
            </el-form-item>
            <el-form-item label="轮询间隔">
              <el-input-number v-model="form.pollIntervalSec" :min="5" :max="600" />
              <span class="field-tip inline">秒</span>
            </el-form-item>
            <el-form-item label="稳定等待">
              <el-input-number v-model="form.stableWaitSec" :min="0" :max="120" />
              <span class="field-tip inline">秒（文件大小不变后再下载）</span>
            </el-form-item>
            <el-form-item label="预览条数">
              <el-input-number v-model="form.previewLimit" :min="0" :max="5000" :step="100" />
              <span class="field-tip inline">条（0=全部，默认 500）</span>
            </el-form-item>
            <el-form-item label="上传保留">
              <el-input-number v-model="form.retainHours" :min="1" :max="720" />
              <span class="field-tip inline">小时</span>
            </el-form-item>
            <el-form-item label="uploads 上限">
              <el-input-number v-model="form.maxUploadsGb" :min="1" :max="500" />
              <span class="field-tip inline">GB</span>
            </el-form-item>
            <el-form-item label="前台打断">
              <el-switch v-model="form.allowForegroundInterrupt" active-text="允许" inactive-text="禁止" />
            </el-form-item>
          </el-form>
        </el-card>
      </el-col>

      <el-col :span="10">
        <el-card shadow="hover" class="section-card">
          <template #header>
            <div class="card-header">
              <span>本线监视进度</span>
              <el-tag :type="stateTagType" size="small">{{ stateLabel }}</el-tag>
            </div>
          </template>

          <el-descriptions :column="1" size="small" border>
            <el-descriptions-item label="消息">{{ formatWatchError(status.message) || '-' }}</el-descriptions-item>
            <el-descriptions-item label="目录">
              <span class="path-text" :title="status.listUrl || listUrlPreview">{{ displayRemotePath }}</span>
            </el-descriptions-item>
            <el-descriptions-item label="当前下载">{{ lineDownloadLabel }}</el-descriptions-item>
            <el-descriptions-item label="本线进度">
              完成 {{ status.detectDone || 0 }} / 入队 {{ status.enqueued || 0 }}
              （失败 {{ status.detectFailed || 0 }}，下载 {{ status.downloaded || 0 }}）
            </el-descriptions-item>
            <el-descriptions-item label="最近轮询">{{ status.lastPollAt || '-' }}</el-descriptions-item>
            <el-descriptions-item label="开始">{{ status.startedAt || '-' }}</el-descriptions-item>
            <el-descriptions-item label="结束">{{ status.finishedAt || '-' }}</el-descriptions-item>
          </el-descriptions>

          <el-progress
            class="progress-bar"
            :percentage="progressPercent"
            :status="progressStatus"
          />

          <div v-if="(status.errors || []).length" class="error-box">
            <div class="error-title">本线失败明细</div>
            <el-scrollbar max-height="140px">
              <div v-for="(e, idx) in status.errors.slice().reverse()" :key="idx" class="error-line">
                {{ e.file || '系统' }}：{{ formatWatchError(e.message) }}
              </div>
            </el-scrollbar>
          </div>
        </el-card>

        <el-card shadow="never" class="section-card">
          <template #header>
            <div class="card-header">
              <span>本线远程待处理视频</span>
              <div class="header-right-tags">
                <el-tag v-if="autoPreviewHint" size="small" type="success" effect="plain">轮询后已刷新</el-tag>
                <el-tag size="small" type="info">{{ previewVideos.length }} 个</el-tag>
              </div>
            </div>
          </template>
          <el-table
            :data="previewVideos"
            stripe
            height="320"
            size="small"
            empty-text="点「预览视频」列出本线目录；监视轮询后会自动刷新状态"
          >
            <el-table-column type="index" width="44" />
            <el-table-column prop="name" label="文件名" min-width="160" show-overflow-tooltip />
            <el-table-column prop="mtime" label="时间" width="150" />
            <el-table-column prop="size" label="大小" width="78">
              <template #default="{ row }">{{ formatSize(row.size) }}</template>
            </el-table-column>
            <el-table-column prop="processStatus" label="状态" width="78">
              <template #default="{ row }">
                <el-tag size="small" :type="processTagType(row.processStatus)" effect="plain">
                  {{ processLabel(row.processStatus) }}
                </el-tag>
              </template>
            </el-table-column>
          </el-table>
        </el-card>
      </el-col>
    </el-row>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  fetchHttpWatchConfig,
  fetchHttpWatchDirs,
  saveHttpWatchConfig,
  previewHttpWatch,
  startHttpWatch,
  stopHttpWatch,
  fetchHttpWatchStatus,
  resetHttpWatchProgress,
  type HttpWatchConfig,
  type HttpWatchStatus,
} from '@/api/black-smoke/http-watch'
import {
  getRuntimeFeatures,
  saveRuntimeFeatures,
} from '@/api/black-smoke/system-config'
import { useDetectLine } from '@/composables/useDetectLine'

const { currentLine, detectLines, setDetectLine } = useDetectLine()

const loading = ref(false)
const saving = ref(false)
const savingParallel = ref(false)
const parallelLimit = ref(3)
/** 上次成功保存的并行路数（失败时回滚） */
let parallelLimitSaved = 3
const previewing = ref(false)
const starting = ref(false)
const stopping = ref(false)
const resettingProgress = ref(false)
const loadingDirs = ref(false)
const previewVideos = ref<any[]>([])
const queueStatus = ref<any>(null)
const browsePath = ref('')
const dirFolders = ref<Array<{ name: string; path: string }>>([])
const autoPreviewHint = ref(false)
/** 当前编辑/操作的监视线 */
const activeLine = ref(currentLine.value || '01')
/** 三线运行态摘要（chips） */
const lineStates = reactive<Record<string, string>>({
  '01': 'idle',
  '02': 'idle',
  '03': 'idle',
})
/** 三线计数总览（共用区 chips 旁展示） */
type LineOverview = {
  downloaded: number
  enqueued: number
  detectDone: number
  detectFailed: number
}
const lineOverviews = reactive<Record<string, LineOverview>>({
  '01': { downloaded: 0, enqueued: 0, detectDone: 0, detectFailed: 0 },
  '02': { downloaded: 0, enqueued: 0, detectDone: 0, detectFailed: 0 },
  '03': { downloaded: 0, enqueued: 0, detectDone: 0, detectFailed: 0 },
})
/** 切换线时保留本页未点「保存」的草稿（含已选目录 / 浏览位置 / 待处理列表） */
type LineDraft = HttpWatchConfig & { browsePath?: string; previewVideos?: any[] }
const lineDrafts: Record<string, LineDraft> = {}
let previewRefreshing = false
/** 各线最近一次已用于刷新预览的 poll 时间，避免串线漏刷/重刷 */
const lastSeenPollAtByLine: Record<string, string> = {}
let autoPreviewHintTimer: ReturnType<typeof setTimeout> | null = null

const form = reactive<HttpWatchConfig>({
  baseUrl: 'http://192.168.40.133:21345/',
  relPath: '',
  sinceDatetime: '2026-09-21 12:00:00',
  line: '01',
  pollIntervalSec: 15,
  stableWaitSec: 3,
  retainHours: 168,
  maxUploadsGb: 20,
  allowForegroundInterrupt: false,
  previewLimit: 500,
})

function snapshotLineDraft(ln: string) {
  const key = String(ln || '').trim() || '01'
  lineDrafts[key] = {
    baseUrl: form.baseUrl,
    relPath: form.relPath,
    sinceDatetime: form.sinceDatetime,
    line: key,
    pollIntervalSec: form.pollIntervalSec,
    stableWaitSec: form.stableWaitSec,
    retainHours: form.retainHours,
    maxUploadsGb: form.maxUploadsGb,
    allowForegroundInterrupt: form.allowForegroundInterrupt,
    previewLimit: form.previewLimit,
    browsePath: browsePath.value,
    previewVideos: Array.isArray(previewVideos.value) ? previewVideos.value.slice() : [],
  }
}

function applyLineDraft(draft: LineDraft) {
  Object.assign(form, {
    baseUrl: draft.baseUrl || '',
    relPath: draft.relPath || '',
    sinceDatetime: draft.sinceDatetime || '',
    line: draft.line || activeLine.value,
    pollIntervalSec: Number(draft.pollIntervalSec || 15),
    stableWaitSec: Number(draft.stableWaitSec || 3),
    retainHours: Number(draft.retainHours || 168),
    maxUploadsGb: Number(draft.maxUploadsGb || 20),
    allowForegroundInterrupt: !!draft.allowForegroundInterrupt,
    previewLimit: Number.isFinite(Number(draft.previewLimit)) ? Number(draft.previewLimit) : 500,
  })
  const bp = (draft.browsePath !== undefined ? draft.browsePath : form.relPath) || ''
  browsePath.value = String(bp).replace(/^\/+|\/+$/g, '')
  previewVideos.value = Array.isArray(draft.previewVideos) ? draft.previewVideos.slice() : []
}

const status = reactive<HttpWatchStatus>({
  state: 'idle',
  message: '',
  listUrl: '',
  lastPollAt: '',
  downloaded: 0,
  enqueued: 0,
  detectDone: 0,
  detectFailed: 0,
  skipped: 0,
  currentDownload: '',
  processedProgress: '',
  startedAt: '',
  finishedAt: '',
  errors: [],
})

const sincePicker = computed({
  get: () => form.sinceDatetime || '',
  set: (v: string) => {
    form.sinceDatetime = v || ''
  },
})

const isBusy = computed(
  () => status.state === 'running' || status.state === 'stopping'
)

const stateLabel = computed(() => {
  if (status.state === 'running') return '监视中'
  if (status.state === 'stopping') return '停止中'
  return '空闲'
})

const stateTagType = computed(() => {
  if (status.state === 'running') return 'success'
  if (status.state === 'stopping') return 'warning'
  return 'info'
})

const listUrlPreview = computed(() => {
  let base = (form.baseUrl || '').trim()
  if (!base) return ''
  if (!base.endsWith('/')) base += '/'
  let rel = (form.relPath || '').replace(/\\/g, '/').replace(/^\/+/, '')
  if (rel && !rel.endsWith('/')) rel += '/'
  return base + rel
})

/** 把 %E4%B8%80 这类编码还原成可读中文 */
function decodeUrlDisplay(url: string): string {
  if (!url) return '—'
  try {
    return decodeURIComponent(url)
  } catch {
    try {
      return decodeURI(url)
    } catch {
      return url
    }
  }
}

/** 失败明细：把 urlopen / errno 转成现场能看懂的中文（兼容旧后端原文） */
function formatWatchError(raw: string | undefined | null): string {
  const text = String(raw || '').trim()
  if (!text) return ''
  // 后端已人性化的文案直接展示
  if (
    text.includes('连不上提供视频的电脑') ||
    text.includes('连接超时') ||
    text.includes('端口拒绝连接') ||
    text.includes('地址无法解析') ||
    text.includes('网络不可达') ||
    text.includes('远程目录不存在') ||
    text.includes('远程拒绝访问')
  ) {
    return text
  }
  let body = text
  const m = body.match(/^<urlopen error\s+(.+)>$/i)
  if (m) body = m[1]
  const low = body.toLowerCase()
  let tip = ''
  if (low.includes('no route to host') || low.includes('errno 113')) {
    tip = '连不上提供视频的电脑（可能已关机、断网、IP 变了，或不在同一网段）'
  } else if (low.includes('network is unreachable') || low.includes('errno 101')) {
    tip = '网络不可达（请检查网线/Wi‑Fi，以及是否与 GPU 同一局域网）'
  } else if (low.includes('timed out') || low.includes('timeout')) {
    tip = '连接超时（请确认对方已开 HTTP 服务，且防火墙已放行对应端口）'
  } else if (low.includes('connection refused') || low.includes('errno 111') || low.includes('10061')) {
    tip = '端口拒绝连接（HTTP 服务未开，或端口号填错）'
  } else if (
    low.includes('name or service not known') ||
    low.includes('getaddrinfo') ||
    low.includes('nodename nor servname')
  ) {
    tip = '地址无法解析（请检查「电脑地址」是否填写正确）'
  } else if (/\b404\b/.test(low)) {
    tip = '远程目录不存在（路径选错，或文件夹已删除/改名）'
  } else if (/\b403\b/.test(low)) {
    tip = '远程拒绝访问（对方服务无权限或禁止目录浏览）'
  } else if (low.includes('urlopen') || low.includes('errno')) {
    tip = '访问远程目录失败'
  } else {
    return text
  }
  return `${tip}（${body}）`
}

const displayRemotePath = computed(() => {
  const raw = status.listUrl || listUrlPreview.value
  return decodeUrlDisplay(raw)
})

const breadcrumbSegs = computed(() =>
  (browsePath.value || '').split('/').filter(Boolean)
)

function breadcrumbPath(index: number): string {
  return breadcrumbSegs.value.slice(0, index + 1).join('/')
}

const queuePending = computed(() => Number(queueStatus.value?.pending || 0))
const queueDone = computed(() => Number(queueStatus.value?.done || 0))
const queueRunningCount = computed(() => {
  const running = queueStatus.value?.running
  if (Array.isArray(running) && running.length) return running.length
  const cur = String(queueStatus.value?.currentFile || '').trim()
  return cur ? 1 : 0
})

const sharedQueueStateLabel = computed(() => {
  const st = String(queueStatus.value?.state || 'idle')
  if (st === 'running') {
    return queueRunningCount.value > 1 ? `并行检测×${queueRunningCount.value}` : '检测中'
  }
  if (st === 'stopping') return '停止中'
  if (queuePending.value > 0) return '有排队'
  return '队列空闲'
})

const sharedQueueTagType = computed(() => {
  const st = String(queueStatus.value?.state || 'idle')
  if (st === 'running') return 'danger'
  if (st === 'stopping') return 'warning'
  if (queuePending.value > 0) return 'warning'
  return 'info'
})

/** 共用检测队列视频列表：并行检测中 + 排队中 */
const sharedQueueRows = computed(() => {
  const rows: Array<{ role: string; source: string; name: string; plate: string }> = []
  const st = String(queueStatus.value?.state || '')
  const running = Array.isArray(queueStatus.value?.running) ? queueStatus.value.running : []
  if (running.length) {
    for (const r of running) {
      const phase = String(r?.phase || 'running')
      let role = '检测中'
      if (st === 'stopping') role = '停止中'
      else if (phase === 'starting') role = '启动中'
      rows.push({
        role,
        source: String(r?.source || ''),
        name: String(r?.name || ''),
        plate: String(r?.plate || ''),
      })
    }
  } else {
    // 兼容旧后端：仅有 currentFile
    const cur = String(queueStatus.value?.currentFile || '').trim()
    const src = String(queueStatus.value?.currentSource || '').trim()
    if (cur && (st === 'running' || st === 'stopping')) {
      rows.push({
        role: st === 'stopping' ? '停止中' : '检测中',
        source: src,
        name: cur,
        plate: '',
      })
    }
  }
  const q = Array.isArray(queueStatus.value?.queue) ? queueStatus.value.queue : []
  for (const j of q) {
    rows.push({
      role: '排队',
      source: String(j?.source || ''),
      name: String(j?.name || ''),
      plate: String(j?.plate || ''),
    })
  }
  return rows
})

/** 本线当前下载（不再混入共用队列正在检的文件） */
const lineDownloadLabel = computed(() => {
  if (status.currentDownload) return `下载中：${status.currentDownload}`
  return '—'
})

function lineOverview(ln: string): LineOverview {
  return (
    lineOverviews[ln] || {
      downloaded: 0,
      enqueued: 0,
      detectDone: 0,
      detectFailed: 0,
    }
  )
}

function lineChipLabel(ln: string) {
  const st = lineStates[ln] || 'idle'
  if (st === 'running') return '监视中'
  if (st === 'stopping') return '停止中'
  return '空闲'
}

function lineChipTagType(ln: string) {
  const st = lineStates[ln] || 'idle'
  if (st === 'running') return 'success'
  if (st === 'stopping') return 'warning'
  return 'info'
}

async function onSelectWatchLine(ln: string) {
  if (activeLine.value === ln) {
    setDetectLine(ln)
    return
  }
  // 离开前先记下当前线草稿（含待处理列表），回来时恢复
  snapshotLineDraft(activeLine.value)
  activeLine.value = ln
  form.line = ln
  setDetectLine(ln)
  loading.value = true
  try {
    const draft = lineDrafts[ln]
    if (draft) {
      applyLineDraft(draft)
      if (form.baseUrl) await loadDirs(browsePath.value)
    } else {
      previewVideos.value = []
      await loadConfig({ loadRemoteDirs: true })
      snapshotLineDraft(ln)
    }
    await pollActiveLine()
    // 该线若在监视中，切回来时再拉一次最新状态
    if (status.state === 'running' || status.state === 'stopping') {
      void refreshPreviewSilent()
    }
  } finally {
    loading.value = false
  }
}

/** 顶部「当前检测线」变更时，HTTP 监视页内线号跟随切换 */
watch(currentLine, (ln) => {
  if (!ln || activeLine.value === ln) return
  void onSelectWatchLine(ln)
})

const progressPercent = computed(() => {
  const enqueued = Number(status.enqueued || 0)
  if (enqueued <= 0) return 0
  const finished = Number(status.detectDone || 0) + Number(status.detectFailed || 0)
  return Math.min(100, Math.round((finished / enqueued) * 100))
})

const progressStatus = computed(() => {
  if (status.state === 'running' || status.state === 'stopping') return undefined
  if ((status.detectFailed || 0) > 0) return 'warning'
  if ((status.detectDone || 0) > 0 && status.state === 'idle') return 'success'
  return undefined
})

function formatSize(n: number) {
  const v = Number(n || 0)
  if (v <= 0) return '-'
  if (v < 1024) return `${v} B`
  if (v < 1024 * 1024) return `${(v / 1024).toFixed(1)} KB`
  return `${(v / 1024 / 1024).toFixed(1)} MB`
}

function processLabel(st: string) {
  const s = String(st || 'pending')
  if (s === 'pending') return '待处理'
  if (s === 'done') return '已完成'
  if (s === 'detect_failed') return '失败'
  if (s === 'queued') return '排队中'
  if (s === 'downloaded') return '已下载'
  return s
}

function processTagType(st: string) {
  const s = String(st || '')
  if (s === 'done') return 'success'
  if (s === 'detect_failed') return 'danger'
  if (s === 'queued' || s === 'downloaded') return 'warning'
  return 'info'
}

function isActiveFolder(path: string) {
  const cur = (form.relPath || '').replace(/\/+$/, '')
  const p = (path || '').replace(/\/+$/, '')
  return cur === p
}

async function loadDirs(path?: string) {
  if (!form.baseUrl) {
    dirFolders.value = []
    browsePath.value = ''
    return
  }
  const target = path !== undefined ? path : browsePath.value
  loadingDirs.value = true
  try {
    const res = await fetchHttpWatchDirs(form.baseUrl, target, activeLine.value)
    const d = res.data || {}
    browsePath.value = d.path || ''
    dirFolders.value = Array.isArray(d.folders) ? d.folders : []
  } catch (e: any) {
    dirFolders.value = []
    ElMessage.error(e?.message || '列出远程目录失败（请确认本机 http.server 已开）')
  } finally {
    loadingDirs.value = false
  }
}

function enterFolder(rel: string) {
  form.relPath = rel || ''
  loadDirs(rel || '')
  snapshotLineDraft(activeLine.value)
}

function goParent() {
  const parts = (browsePath.value || '').split('/').filter(Boolean)
  parts.pop()
  const parent = parts.join('/')
  form.relPath = parent
  loadDirs(parent)
  snapshotLineDraft(activeLine.value)
}

/** 仅回到根目录浏览，不清空「已选」路径 */
function goBrowseRoot() {
  loadDirs('')
}

function useBrowseAsRelPath() {
  form.relPath = browsePath.value || ''
  snapshotLineDraft(activeLine.value)
  ElMessage.success(form.relPath ? `已选用：${form.relPath}` : '已选用根目录')
}

function clearRelPath() {
  form.relPath = ''
  loadDirs('')
  snapshotLineDraft(activeLine.value)
}

function onBaseUrlChange() {
  browsePath.value = ''
  form.relPath = ''
  loadDirs('')
  snapshotLineDraft(activeLine.value)
}

function applyStatus(d: any) {
  if (!d || typeof d !== 'object') return
  Object.assign(status, {
    state: d.state || 'idle',
    message: d.message || '',
    listUrl: d.listUrl || '',
    lastPollAt: d.lastPollAt || '',
    downloaded: d.downloaded || 0,
    enqueued: d.enqueued || 0,
    detectDone: d.detectDone || 0,
    detectFailed: d.detectFailed || 0,
    skipped: d.skipped || 0,
    currentDownload: d.currentDownload || '',
    processedProgress: d.processedProgress || '',
    startedAt: d.startedAt || '',
    finishedAt: d.finishedAt || '',
    errors: Array.isArray(d.errors) ? d.errors : [],
    allowForegroundInterrupt: !!d.allowForegroundInterrupt,
    active: !!d.active,
  })
  queueStatus.value = d.queue || null
  if (typeof d.allowForegroundInterrupt === 'boolean') {
    form.allowForegroundInterrupt = d.allowForegroundInterrupt
  }
}

function payload() {
  return {
    ...form,
    line: activeLine.value || form.line || '01',
  }
}

function applyLineStatesFromAggregate(d: any) {
  const lines = d?.lines
  if (!lines || typeof lines !== 'object') return
  for (const ln of detectLines) {
    const st = lines[ln]
    lineStates[ln] = String(st?.state || 'idle')
    lineOverviews[ln] = {
      downloaded: Number(st?.downloaded || 0),
      enqueued: Number(st?.enqueued || 0),
      detectDone: Number(st?.detectDone || 0),
      detectFailed: Number(st?.detectFailed || 0),
    }
  }
}

async function loadConfig(options?: { loadRemoteDirs?: boolean }) {
  const ln = activeLine.value || '01'
  const res = await fetchHttpWatchConfig(ln)
  const d = res.data || {}
  Object.assign(form, {
    baseUrl: d.baseUrl || form.baseUrl,
    relPath: d.relPath || '',
    sinceDatetime: d.sinceDatetime || form.sinceDatetime,
    line: ln,
    pollIntervalSec: Number(d.pollIntervalSec || 15),
    stableWaitSec: Number(d.stableWaitSec || 3),
    retainHours: Number(d.retainHours || 168),
    maxUploadsGb: Number(d.maxUploadsGb || 20),
    allowForegroundInterrupt: !!d.allowForegroundInterrupt,
    previewLimit: Number.isFinite(Number(d.previewLimit)) ? Number(d.previewLimit) : 500,
  })
  browsePath.value = (form.relPath || '').replace(/^\/+|\/+$/g, '')
  snapshotLineDraft(ln)
  if (options?.loadRemoteDirs !== false && form.baseUrl) {
    void loadDirs(browsePath.value)
  }
}

async function onSave() {
  saving.value = true
  try {
    await saveHttpWatchConfig(payload())
    snapshotLineDraft(activeLine.value)
    ElMessage.success('配置已保存')
  } catch (e: any) {
    ElMessage.error(e?.message || '保存失败')
  } finally {
    saving.value = false
  }
}

async function refreshPreviewSilent() {
  if (!form.baseUrl || previewRefreshing) return
  previewRefreshing = true
  try {
    const res = await previewHttpWatch(payload())
    const data = res.data || {}
    previewVideos.value = Array.isArray(data.videos) ? data.videos : []
    snapshotLineDraft(activeLine.value)
    autoPreviewHint.value = true
    if (autoPreviewHintTimer) clearTimeout(autoPreviewHintTimer)
    autoPreviewHintTimer = setTimeout(() => {
      autoPreviewHint.value = false
    }, 2500)
  } catch {
    /* 轮询自动刷新失败时不弹窗，避免刷屏 */
  } finally {
    previewRefreshing = false
  }
}

async function onPreview() {
  previewing.value = true
  try {
    const res = await previewHttpWatch(payload())
    const data = res.data || {}
    previewVideos.value = Array.isArray(data.videos) ? data.videos : []
    snapshotLineDraft(activeLine.value)
    const pending = Number(data.pendingCount)
    const shown = previewVideos.value.length
    const remote = Number(data.remoteCount || 0)
    if (Number.isFinite(pending) && pending > shown) {
      ElMessage.success(`待处理 ${pending} 个，列表显示前 ${shown} 个（远程共 ${remote}）`)
    } else {
      ElMessage.success(`待处理 ${shown} 个（远程共 ${remote}）`)
    }
  } catch (e: any) {
    previewVideos.value = []
    snapshotLineDraft(activeLine.value)
    ElMessage.error(e?.message || '预览失败')
  } finally {
    previewing.value = false
  }
}

async function onResetProgress() {
  const since = (form.sinceDatetime || '').trim()
  try {
    await ElMessageBox.confirm(
      `将清除已处理标记，并把「已处理进度」改回起始时间：\n${since || '（空）'}\n\n同时清零本线下载/入队/完成计数；时间过滤仍只看起始时间。是否继续？`,
      '重置已处理进度',
      { type: 'warning', confirmButtonText: '重置', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  resettingProgress.value = true
  try {
    // 先保存当前起始时间，避免页面已改未存导致重置用旧配置
    await saveHttpWatchConfig(payload())
    const res = await resetHttpWatchProgress(since, activeLine.value)
    const d = res.data || {}
    if (d.status) applyStatus(d.status)
    else {
      status.processedProgress = d.processedProgress || since
      status.downloaded = 0
      status.enqueued = 0
      status.detectDone = 0
      status.detectFailed = 0
      status.skipped = 0
      status.currentDownload = ''
      status.errors = []
      status.lastPollAt = ''
      status.startedAt = ''
      status.finishedAt = ''
      status.message = String(d.message || status.message || '')
    }
    lineOverviews[activeLine.value] = {
      downloaded: 0,
      enqueued: 0,
      detectDone: 0,
      detectFailed: 0,
    }
    ElMessage.success(res.message || '进度已重置')
    await onPreview()
  } catch (e: any) {
    ElMessage.error(e?.message || '重置失败')
  } finally {
    resettingProgress.value = false
  }
}

async function onStart() {
  try {
    await ElMessageBox.confirm(
      `将监视 ${activeLine.value} 线：\n${displayRemotePath.value || listUrlPreview.value}\n\n起始时间：${form.sinceDatetime || '-'}\n下载到 uploads/ 后自动检测（与其它线并行；YOLO 最多 ${parallelLimit.value} 路并行）。`,
      '开启 HTTP 监视',
      { type: 'warning', confirmButtonText: '开启', cancelButtonText: '取消' }
    )
  } catch {
    return
  }
  starting.value = true
  try {
    const res = await startHttpWatch(payload())
    applyStatus(res.status || {})
    lineStates[activeLine.value] = String(res.status?.state || 'running')
    ElMessage.success(res.message || '已启动')
    startPolling()
    refreshPreviewSilent()
  } catch (e: any) {
    ElMessage.error(e?.message || '启动失败')
  } finally {
    starting.value = false
  }
}

async function onStop() {
  stopping.value = true
  try {
    const res = await stopHttpWatch({ line: activeLine.value })
    applyStatus(res.status || {})
    lineStates[activeLine.value] = String(res.status?.state || 'stopping')
    ElMessage.success(res.message || '已请求停止')
  } catch (e: any) {
    ElMessage.error(e?.message || '停止失败')
  } finally {
    stopping.value = false
  }
}

let pollTimer: ReturnType<typeof setTimeout> | null = null

async function pollActiveLine() {
  const res = await fetchHttpWatchStatus(activeLine.value)
  applyStatus(res.data || {})
  lineStates[activeLine.value] = String(res.data?.state || 'idle')
}

async function poll() {
  try {
    // 汇总刷新 chips；当前线详情
    const [aggRes, lineRes] = await Promise.all([
      fetchHttpWatchStatus(),
      fetchHttpWatchStatus(activeLine.value),
    ])
    applyLineStatesFromAggregate(aggRes.data || {})
    const ln = activeLine.value
    const prevPollAt = lastSeenPollAtByLine[ln] || ''
    applyStatus(lineRes.data || {})
    if (aggRes.data?.queue) queueStatus.value = aggRes.data.queue
    const nowPollAt = String(status.lastPollAt || '')
    // 后端完成一次远程轮询后，自动刷新当前线「待处理视频」状态
    if (nowPollAt && nowPollAt !== prevPollAt) {
      lastSeenPollAtByLine[ln] = nowPollAt
      if (status.state === 'running' || status.state === 'stopping') {
        await refreshPreviewSilent()
      }
    }
  } catch {
    /* ignore */
  }
}

function startPolling() {
  stopPolling()
  // 有监视或检测队列时 5s 刷共用队列；闲时 15s
  const tick = () => {
    const busy =
      Object.values(lineStates).some((s) => s === 'running' || s === 'stopping') ||
      String(queueStatus.value?.state || '') === 'running' ||
      String(queueStatus.value?.state || '') === 'stopping' ||
      queuePending.value > 0
    void poll()
    pollTimer = setTimeout(tick, busy ? 5000 : 15000)
  }
  tick()
}

function stopPolling() {
  if (pollTimer) {
    clearTimeout(pollTimer)
    pollTimer = null
  }
}

function clampParallel(n: unknown): number {
  const v = Number(n)
  if (!Number.isFinite(v)) return 3
  return Math.max(1, Math.min(4, Math.round(v)))
}

async function loadParallelLimit() {
  try {
    const res = await getRuntimeFeatures()
    if (res?.status === 'ok' && res.data) {
      parallelLimit.value = clampParallel(res.data.maxInferConcurrent)
      parallelLimitSaved = parallelLimit.value
      return
    }
  } catch {
    /* 回落队列状态 */
  }
  const fromQueue = Number(queueStatus.value?.maxWorkers)
  if (Number.isFinite(fromQueue) && fromQueue > 0) {
    parallelLimit.value = clampParallel(fromQueue)
    parallelLimitSaved = parallelLimit.value
  }
}

async function onParallelLimitChange(val: number | string) {
  const next = clampParallel(val)
  if (next === parallelLimitSaved) return
  parallelLimit.value = next
  savingParallel.value = true
  try {
    const res = await saveRuntimeFeatures({ maxInferConcurrent: next })
    if (res?.status === 'ok') {
      parallelLimit.value = clampParallel(res.data?.maxInferConcurrent ?? next)
      parallelLimitSaved = parallelLimit.value
      if (queueStatus.value) {
        queueStatus.value = { ...queueStatus.value, maxWorkers: parallelLimit.value }
      }
      ElMessage.success(`并行路数已设为 ${parallelLimit.value}`)
    } else {
      parallelLimit.value = parallelLimitSaved
      ElMessage.error(res?.message || '保存失败')
    }
  } catch (e: any) {
    parallelLimit.value = parallelLimitSaved
    ElMessage.error(e?.message || '保存失败')
  } finally {
    savingParallel.value = false
  }
}

onMounted(async () => {
  loading.value = true
  try {
    // 先读本地配置+状态，远程目录后台加载，避免打开页白屏久等
    await loadConfig({ loadRemoteDirs: false })
    await poll()
    await loadParallelLimit()
    startPolling()
    if (form.baseUrl) {
      void loadDirs(browsePath.value)
    }
  } catch (e: any) {
    ElMessage.error(e?.message || '加载失败')
  } finally {
    loading.value = false
  }
})

onUnmounted(() => {
  stopPolling()
  if (autoPreviewHintTimer) clearTimeout(autoPreviewHintTimer)
})
</script>

<style scoped>
.http-watch-page {
  padding: 4px 2px 20px;
}
.page-header {
  margin-bottom: 12px;
}
.page-header-main {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 6px;
}
.page-header h2 {
  margin: 0;
  font-size: 20px;
}
.page-desc {
  margin: 0;
  color: #606266;
  font-size: 13px;
  line-height: 1.5;
}
.shared-compact {
  margin-bottom: 12px;
  padding: 10px 12px;
  border: 1px solid #f5dab1;
  background: #fffdf9;
  border-radius: 6px;
  max-width: 920px;
}
.shared-compact-top {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px 12px;
  margin-bottom: 8px;
}
.shared-compact-lines {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}
.shared-compact-tags {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}
.shared-parallel-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  margin-bottom: 8px;
  padding-top: 2px;
}
.shared-parallel-label {
  font-size: 13px;
  color: #606266;
  font-weight: 600;
}
.line-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  border: 1px solid #dcdfe6;
  background: #fff;
  border-radius: 6px;
  padding: 4px 10px;
  cursor: pointer;
  transition: border-color 0.15s, box-shadow 0.15s;
}
.line-chip:hover {
  border-color: #409eff;
}
.line-chip.active {
  border-color: #409eff;
  box-shadow: 0 0 0 1px rgba(64, 158, 255, 0.25);
  background: #ecf5ff;
}
.line-chip-name {
  font-size: 13px;
  color: #303133;
  font-weight: 600;
}
.line-chip-meta {
  font-size: 11px;
  color: #909399;
  font-variant-numeric: tabular-nums;
}
.shared-queue-scroll {
  border: 1px solid #f0e6d6;
  border-radius: 4px;
  background: #fff;
}
.shared-queue-empty {
  padding: 14px 12px;
  text-align: center;
  color: #909399;
  font-size: 13px;
}
.queue-row {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px 10px;
  border-bottom: 1px solid #f5f5f5;
  font-size: 13px;
}
.queue-row:last-child {
  border-bottom: 0;
}
.queue-row.active {
  background: #fef0f0;
}
.queue-row-role {
  flex-shrink: 0;
}
.queue-row-name {
  min-width: 0;
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: #303133;
}
.line-section-banner {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  margin: 2px 0 8px;
}
.line-section-title {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 15px;
  font-weight: 600;
  color: #303133;
}
.action-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 12px;
  padding: 10px 12px;
  background: #f5f7fa;
  border: 1px solid #e4e7ed;
  border-radius: 6px;
}
.action-left {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.action-right {
  font-size: 13px;
  color: #303133;
}
.muted {
  color: #909399;
  margin-right: 6px;
}
.stat-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;
  margin-bottom: 12px;
}
.stat-grid.line-stats .stat-label {
  color: #606266;
}
.stat-card {
  background: #fff;
  border: 1px solid #ebeef5;
  border-radius: 6px;
  padding: 10px 12px;
}
.stat-card.ok .stat-value {
  color: #67c23a;
}
.stat-card.bad .stat-value {
  color: #f56c6c;
}
.stat-label {
  font-size: 12px;
  color: #909399;
  margin-bottom: 4px;
}
.stat-value {
  font-size: 22px;
  font-weight: 600;
  color: #303133;
  line-height: 1.2;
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
.header-right-tags {
  display: flex;
  align-items: center;
  gap: 6px;
}
.path-text {
  word-break: break-all;
  line-height: 1.4;
}
.progress-bar {
  margin-top: 14px;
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
.field-tip {
  margin-top: 4px;
  font-size: 12px;
  color: #909399;
  line-height: 1.4;
}
.field-tip.inline {
  margin-top: 0;
  margin-left: 10px;
}
.progress-reset-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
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
  margin-bottom: 8px;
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
.subdir-list {
  border: 1px solid #ebeef5;
  border-radius: 4px;
  background: #fff;
  margin-bottom: 8px;
}
.subdir-empty {
  padding: 20px 12px;
  text-align: center;
  color: #909399;
  font-size: 13px;
}
.subdir-item {
  display: flex;
  width: 100%;
  align-items: center;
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
.subdir-item:hover {
  background: #ecf5ff;
}
.subdir-item.active {
  background: #d9ecff;
}
.folder-ico {
  flex-shrink: 0;
}
.subdir-name {
  font-weight: 500;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.selected-path {
  font-size: 12px;
  color: #606266;
  word-break: break-all;
}
.error-line {
  font-size: 12px;
  color: #c45656;
  line-height: 1.5;
  margin-bottom: 6px;
}
@media (max-width: 1200px) {
  .stat-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
