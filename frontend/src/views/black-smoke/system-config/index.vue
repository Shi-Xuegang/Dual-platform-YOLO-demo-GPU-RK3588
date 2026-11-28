<template>
  <div class="system-config-page" v-loading="loading">
    <div class="page-toolbar">
      <div class="page-toolbar-text">
        <h2>系统配置</h2>
        <p class="page-desc">管理员可改运行环境、检测并发、车检回传、数据库与磁盘。改完请点右上角「保存配置」。</p>
      </div>
      <div class="page-toolbar-actions">
        <el-button @click="loadConfig" :disabled="saving">重新加载</el-button>
        <el-button type="primary" :loading="saving" @click="onSave">保存配置</el-button>
      </div>
    </div>

    <el-form label-width="128px" class="config-form" label-position="right">
      <!-- ① 运行环境 -->
      <el-row :gutter="16" class="section-row">
        <el-col :xs="24" :lg="12">
          <el-card shadow="never" class="section-card">
            <template #header>
              <div class="section-title">
                <span class="section-index">1</span>
                <div>
                  <div class="section-name">运行环境</div>
                  <div class="section-hint">选本机算力平台；检测进行中不可切换</div>
                </div>
              </div>
            </template>
            <el-alert type="info" :closable="false" show-icon class="mb-12" :title="platformBusyTip" />
            <el-form-item label="算力平台">
              <el-radio-group
                v-model="platformDraft"
                :disabled="!canSwitch || switchingPlatform"
                @change="onPlatformChange"
              >
                <el-radio-button value="gpu">GPU 服务器</el-radio-button>
                <el-radio-button value="rk3588">RK3588 板端</el-radio-button>
              </el-radio-group>
              <span class="hint-text ml-8">{{ platformLabel }}</span>
            </el-form-item>
            <el-form-item label="车牌识别">
              <div class="switch-with-hint">
                <el-switch v-model="form.plateRecognitionEnabled" />
                <span class="hint-text">
                  {{ form.plateRecognitionEnabled
                    ? '开：摄像头页可拉车牌流并识牌'
                    : '关：车牌靠车检信号或人工填写' }}
                </span>
              </div>
            </el-form-item>
            <el-form-item label="启用检测">
              <div class="switch-with-hint">
                <el-switch v-model="form.detectEnabled" />
                <span class="hint-text">关闭后不再接受新的检测任务</span>
              </div>
            </el-form-item>
          </el-card>
        </el-col>

        <el-col :xs="24" :lg="12">
          <el-card shadow="never" class="section-card">
            <template #header>
              <div class="section-title">
                <span class="section-index">2</span>
                <div>
                  <div class="section-name">{{ isRk ? '推理并发（RK3588）' : '推理并发（GPU）' }}</div>
                  <div class="section-hint">
                    {{ isRk
                      ? '同时决定检测线数量（01～N）与 YOLO 并行；建议 NPU 用 single 分核'
                      : '同时决定检测线数量（01～N）与 YOLO 并行；改后只影响新任务' }}
                  </div>
                </div>
              </div>
            </template>
            <el-form-item label="同时推理路数">
              <el-radio-group v-model="form.maxInferConcurrent">
                <el-radio-button :value="1">1 路</el-radio-button>
                <el-radio-button :value="2">2 路</el-radio-button>
                <el-radio-button :value="3">3 路</el-radio-button>
                <el-radio-button :value="4">4 路</el-radio-button>
                <el-radio-button :value="5">5 路</el-radio-button>
                <el-radio-button :value="6">6 路</el-radio-button>
              </el-radio-group>
            </el-form-item>
            <el-form-item v-if="isRk" label="NPU 加载">
              <el-radio-group v-model="form.rknnLoadMode">
                <el-radio-button value="single">分核 single</el-radio-button>
                <el-radio-button value="auto">调度 auto</el-radio-button>
                <el-radio-button value="multi">multi</el-radio-button>
              </el-radio-group>
            </el-form-item>
            <el-row :gutter="12">
              <el-col :span="12">
                <el-form-item label="单视频超时">
                  <el-input-number
                    v-model="form.videoDetectTimeoutSec"
                    :min="60"
                    :max="7200"
                    :step="60"
                    controls-position="right"
                    style="width: 100%"
                  />
                  <div class="field-unit">秒</div>
                </el-form-item>
              </el-col>
              <el-col :span="12">
                <el-form-item label="排队等待">
                  <el-input-number
                    v-model="form.videoJobWaitSec"
                    :min="60"
                    :max="10800"
                    :step="60"
                    controls-position="right"
                    style="width: 100%"
                  />
                  <div class="field-unit">秒</div>
                </el-form-item>
              </el-col>
            </el-row>
            <el-divider content-position="left">NVR 回放下载</el-divider>
            <el-row :gutter="12">
              <el-col :xs="24" :sm="8">
                <el-form-item label="最长时长">
                  <el-input-number
                    v-model="form.nvrPlayback.maxDurationSec"
                    :min="60"
                    :max="3600"
                    :step="30"
                    controls-position="right"
                    style="width: 100%"
                  />
                  <div class="field-unit">秒</div>
                </el-form-item>
              </el-col>
              <el-col :xs="24" :sm="8">
                <el-form-item label="下载超时">
                  <el-input-number
                    v-model="form.nvrPlayback.downloadTimeoutSec"
                    :min="30"
                    :max="600"
                    :step="10"
                    controls-position="right"
                    style="width: 100%"
                  />
                  <div class="field-unit">秒</div>
                </el-form-item>
              </el-col>
              <el-col :xs="24" :sm="8">
                <el-form-item label="尝试子码流">
                  <el-switch v-model="form.nvrPlayback.trySubStream" />
                </el-form-item>
              </el-col>
            </el-row>
          </el-card>
        </el-col>
      </el-row>

      <!-- ③ 车检回传 -->
      <el-card shadow="never" class="section-card">
        <template #header>
          <div class="card-header">
            <div class="section-title">
              <span class="section-index">3</span>
              <div>
                <div class="section-name">车检结果回传</div>
                <div class="section-hint">优先填完整地址；两项都空时，才用下方主机信息拼接</div>
              </div>
            </div>
            <div class="header-actions">
              <el-button size="small" :loading="testingVehicle" @click="onTestVehicle('both')">试连全部</el-button>
              <el-button size="small" :loading="testingVehicle" @click="onTestVehicle('results')">试连结果</el-button>
              <el-button size="small" :loading="testingVehicle" @click="onTestVehicle('upload')">试连影像</el-button>
            </div>
          </div>
        </template>

        <el-row :gutter="16">
          <el-col :xs="24" :md="12">
            <el-form-item label="结果回传地址">
              <el-input v-model="form.vehicleResultsUrl" clearable placeholder="完整 URL，可留空走拼接" />
            </el-form-item>
          </el-col>
          <el-col :xs="24" :md="12">
            <el-form-item label="影像上传地址">
              <el-input v-model="form.vehicleUploadUrl" clearable placeholder="完整 URL，可留空走拼接" />
            </el-form-item>
          </el-col>
        </el-row>

        <el-form-item label="当前将使用">
          <div class="effective-block">
            <div class="effective-row">
              <span class="effective-label">结果</span>
              <el-text type="primary" truncated>{{ effectiveResultsUrl }}</el-text>
              <el-tag size="small" effect="plain">{{ resultsUrlSource }}</el-tag>
            </div>
            <div class="effective-row">
              <span class="effective-label">影像</span>
              <el-text type="primary" truncated>{{ effectiveUploadUrl }}</el-text>
              <el-tag size="small" effect="plain">{{ uploadUrlSource }}</el-tag>
            </div>
            <el-alert
              v-if="localhostWarn"
              type="warning"
              :closable="false"
              show-icon
              class="mt-8"
              title="目标是本机地址。车检服务若不在本机，回传会失败。"
            />
          </div>
        </el-form-item>

        <el-divider content-position="left">
          {{ usingAnyExplicitUrl ? '拼接备用（已填完整地址时不生效）' : '地址留空时按下面拼接' }}
        </el-divider>
        <el-row :gutter="12">
          <el-col :xs="12" :sm="6" :md="4">
            <el-form-item label="协议" label-width="56px">
              <el-select v-model="form.vehicleScheme" style="width: 100%" :disabled="usingBothExplicitUrl">
                <el-option label="http" value="http" />
                <el-option label="https" value="https" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :xs="24" :sm="12" :md="10">
            <el-form-item label="主机" label-width="56px">
              <el-input
                v-model="form.vehicleHost"
                clearable
                placeholder="如 192.168.40.88"
                :disabled="usingBothExplicitUrl"
              />
            </el-form-item>
          </el-col>
          <el-col :xs="12" :sm="6" :md="4">
            <el-form-item label="端口" label-width="56px">
              <el-input-number
                v-model="form.vehiclePort"
                :min="1"
                :max="65535"
                controls-position="right"
                style="width: 100%"
                :disabled="usingBothExplicitUrl"
              />
            </el-form-item>
          </el-col>
          <el-col :xs="24" :sm="12" :md="6">
            <el-form-item label="工程名" label-width="56px">
              <el-input v-model="form.vehicleProjectName" clearable :disabled="usingBothExplicitUrl" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :xs="24" :md="8">
            <el-form-item label="API 前缀">
              <el-input v-model="form.vehicleApiPrefix" clearable :disabled="usingBothExplicitUrl" />
            </el-form-item>
          </el-col>
          <el-col :xs="12" :md="4">
            <el-form-item label="超时">
              <el-input-number v-model="form.timeoutSec" :min="3" :max="120" controls-position="right" style="width: 100%" />
              <div class="field-unit">秒</div>
            </el-form-item>
          </el-col>
          <el-col :xs="12" :md="4">
            <el-form-item label="自动推送">
              <el-switch v-model="form.autoPush" />
            </el-form-item>
          </el-col>
          <el-col :xs="12" :md="4">
            <el-form-item label="失败重试">
              <el-switch v-model="form.pushAutoRetry" />
            </el-form-item>
          </el-col>
          <el-col :xs="12" :md="4">
            <el-form-item label="最多重试">
              <el-input-number v-model="form.pushMaxRetry" :min="0" :max="20" controls-position="right" style="width: 100%" />
            </el-form-item>
          </el-col>
        </el-row>
        <div v-if="vehicleTestMsg" class="test-msg" :class="vehicleTestOk ? 'ok' : 'fail'">
          {{ vehicleTestMsg }}
        </div>
      </el-card>

      <!-- ④⑤ 本机接口 + 安全 -->
      <el-row :gutter="16" class="section-row">
        <el-col :xs="24" :lg="12">
          <el-card shadow="never" class="section-card">
            <template #header>
              <div class="section-title">
                <span class="section-index">4</span>
                <div>
                  <div class="section-name">本机对接口（只读）</div>
                  <div class="section-hint">给车检系统调用本机用，无需手改</div>
                </div>
              </div>
            </template>
            <el-form-item label="开始/结束信号">
              <el-text truncated class="readonly-url">{{ form.localSignalUrl || '-' }}</el-text>
            </el-form-item>
            <el-form-item label="心跳">
              <el-text truncated class="readonly-url">{{ form.localHeartbeatUrl || '-' }}</el-text>
            </el-form-item>
            <el-form-item label="受理状态">
              <el-text truncated class="readonly-url">{{ form.localStatusUrl || '-' }}</el-text>
            </el-form-item>
          </el-card>
        </el-col>

        <el-col :xs="24" :lg="12">
          <el-card shadow="never" class="section-card">
            <template #header>
              <div class="section-title">
                <span class="section-index">5</span>
                <div>
                  <div class="section-name">访问安全</div>
                  <div class="section-hint">限制谁可以调用本机车检接口</div>
                </div>
              </div>
            </template>
            <el-form-item label="启用防护">
              <el-switch v-model="form.security.enabled" />
            </el-form-item>
            <el-form-item label="对接 Token">
              <el-input
                v-model="form.security.token"
                type="password"
                show-password
                clearable
                :placeholder="form.security.tokenSet ? '已配置，留空则不修改' : '请求头 X-Heiyan-Token'"
              />
            </el-form-item>
            <el-form-item label="IP 白名单">
              <el-input
                v-model="allowIpsText"
                type="textarea"
                :rows="3"
                placeholder="每行一个 IP；可写前缀，如 192.168.40."
              />
            </el-form-item>
          </el-card>
        </el-col>
      </el-row>

      <!-- ⑥⑦ 数据库 + 磁盘 -->
      <el-row :gutter="16" class="section-row">
        <el-col :xs="24" :lg="12">
          <el-card shadow="never" class="section-card">
            <template #header>
              <div class="card-header">
                <div class="section-title">
                  <span class="section-index">6</span>
                  <div>
                    <div class="section-name">业务数据库（MySQL）</div>
                    <div class="section-hint">
                      {{ isRk ? 'RK 板建议 127.0.0.1 + 库 rk_detect' : 'GPU 机按现场库连接' }}
                    </div>
                  </div>
                </div>
                <el-button size="small" :loading="testingMysql" @click="onTestMysql">试连</el-button>
              </div>
            </template>
            <el-form-item label="启用">
              <el-switch v-model="form.mysql.enabled" />
            </el-form-item>
            <el-row :gutter="12">
              <el-col :span="14">
                <el-form-item label="主机">
                  <el-input v-model="form.mysql.host" clearable />
                </el-form-item>
              </el-col>
              <el-col :span="10">
                <el-form-item label="端口">
                  <el-input-number
                    v-model="form.mysql.port"
                    :min="1"
                    :max="65535"
                    controls-position="right"
                    style="width: 100%"
                  />
                </el-form-item>
              </el-col>
            </el-row>
            <el-row :gutter="12">
              <el-col :span="12">
                <el-form-item label="用户">
                  <el-input v-model="form.mysql.user" clearable />
                </el-form-item>
              </el-col>
              <el-col :span="12">
                <el-form-item label="库名">
                  <el-input v-model="form.mysql.database" clearable />
                </el-form-item>
              </el-col>
            </el-row>
            <el-form-item label="密码">
              <el-input
                v-model="form.mysql.password"
                type="password"
                show-password
                clearable
                :placeholder="form.mysql.passwordSet ? '已配置，留空则不修改' : '也可写在 conf/mysql_secret.json'"
              />
            </el-form-item>
            <div v-if="mysqlTestMsg" class="test-msg" :class="mysqlTestOk ? 'ok' : 'fail'">
              {{ mysqlTestMsg }}
            </div>
          </el-card>
        </el-col>

        <el-col :xs="24" :lg="12">
          <el-card shadow="never" class="section-card">
            <template #header>
              <div class="card-header">
                <div class="section-title">
                  <span class="section-index">7</span>
                  <div>
                    <div class="section-name">结果目录清理</div>
                    <div class="section-hint">控制 outputs 占用，避免磁盘写满</div>
                  </div>
                </div>
                <el-button size="small" type="warning" :loading="cleaning" @click="onCleanup">立即清理</el-button>
              </div>
            </template>
            <el-row :gutter="12">
              <el-col :span="8">
                <el-form-item label="保留天数" label-width="80px">
                  <el-input-number
                    v-model="form.outputsRetentionDays"
                    :min="1"
                    :max="365"
                    controls-position="right"
                    style="width: 100%"
                  />
                </el-form-item>
              </el-col>
              <el-col :span="8">
                <el-form-item label="配额 MB" label-width="80px">
                  <el-input-number
                    v-model="form.outputsMaxSizeMb"
                    :min="256"
                    :max="102400"
                    :step="256"
                    controls-position="right"
                    style="width: 100%"
                  />
                </el-form-item>
              </el-col>
              <el-col :span="8">
                <el-form-item label="告警 %" label-width="80px">
                  <el-input-number
                    v-model="form.outputsDiskWarnPercent"
                    :min="50"
                    :max="99"
                    controls-position="right"
                    style="width: 100%"
                  />
                </el-form-item>
              </el-col>
            </el-row>
            <el-descriptions v-if="disk" :column="1" border size="small" class="disk-desc">
              <el-descriptions-item label="磁盘占用">
                {{ disk.mountPercent ?? '-' }}%
                <el-tag v-if="disk.warn" type="danger" size="small" class="ml-6">告警</el-tag>
              </el-descriptions-item>
              <el-descriptions-item label="outputs 约">
                {{ formatMb(disk.outputsBytes) }}
              </el-descriptions-item>
              <el-descriptions-item label="路径">
                {{ disk.outputsPath || '-' }}
              </el-descriptions-item>
            </el-descriptions>
          </el-card>
        </el-col>
      </el-row>
    </el-form>
  </div>
</template>

<script setup lang="ts">
import { reactive, ref, computed, onMounted } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  getSystemConfig,
  saveSystemConfig,
  testVehicleEndpoints,
  testMysqlConnection,
  cleanupOutputs,
  AuthExpiredError,
} from '@/api/black-smoke/system-config'
import { clearAuthSession } from '@/utils/black-smoke/auth-session'
import { usePlatform } from '@/composables/usePlatform'
import { useDetectLine } from '@/composables/useDetectLine'
import type { PlatformId } from '@/api/black-smoke/platform'

/** 与后端 vehicle_base_url 空主机默认一致 */
const DEFAULT_VEHICLE_HOST = '192.168.40.88'

const {
  isGpu,
  isRk,
  canSwitch,
  platformLabel,
  platform,
  busy,
  status: platformStatus,
  refreshPlatform,
  choosePlatform,
} = usePlatform()
const { setDetectLineCount } = useDetectLine()

const platformDraft = ref<PlatformId>('gpu')
const switchingPlatform = ref(false)
const platformBusyTip = computed(() => {
  if (busy.value) {
    return `检测进行中不可切换平台${platformStatus.value?.busyReason ? `（${platformStatus.value.busyReason}）` : ''}`
  }
  return '空闲时可切换；切换后模型后缀与推理路径会按新平台调整，请确认本机已安装对应环境。'
})

async function onPlatformChange(val: string | number | boolean | undefined) {
  const next = String(val || '') as PlatformId
  if (next !== 'gpu' && next !== 'rk3588') return
  if (next === platform.value) return
  switchingPlatform.value = true
  try {
    await ElMessageBox.confirm(
      `确认切换到 ${next === 'gpu' ? 'GPU' : 'RK3588'}？请确保本机已安装对应推理环境。`,
      '切换运行平台',
      { type: 'warning' },
    )
    const res = await choosePlatform(next)
    if (res.status === 'ok') {
      ElMessage.success(res.message || '平台已切换')
      platformDraft.value = next
      // 刷新页面使各页签立即按新平台渲染
      window.location.reload()
      return
    }
    ElMessage.error(res.message || '切换失败')
    platformDraft.value = (platform.value as PlatformId) || 'gpu'
  } catch {
    platformDraft.value = (platform.value as PlatformId) || 'gpu'
  } finally {
    switchingPlatform.value = false
  }
}

const loading = ref(false)
const saving = ref(false)
const testingVehicle = ref(false)
const testingMysql = ref(false)
const cleaning = ref(false)
const vehicleTestMsg = ref('')
const vehicleTestOk = ref(false)
const mysqlTestMsg = ref('')
const mysqlTestOk = ref(false)
const disk = ref<Record<string, any> | null>(null)
const allowIpsText = ref('')

const form = reactive({
  vehicleResultsUrl: '',
  vehicleUploadUrl: '',
  vehicleScheme: 'http',
  vehicleHost: '',
  vehiclePort: 19003,
  vehicleProjectName: 'vehicle-smoke',
  vehicleApiPrefix: 'works/v1',
  timeoutSec: 15,
  autoPush: true,
  pushAutoRetry: true,
  pushMaxRetry: 3,
  plateRecognitionEnabled: false,
  maxInferConcurrent: 3,
  rknnLoadMode: 'single',
  detectEnabled: true,
  videoDetectTimeoutSec: 1200,
  videoJobWaitSec: 1800,
  nvrPlayback: {
    maxDurationSec: 900,
    downloadTimeoutSec: 90,
    trySubStream: false,
  },
  outputsRetentionDays: 30,
  outputsMaxSizeMb: 5120,
  outputsDiskWarnPercent: 85,
  localSignalUrl: '',
  localHeartbeatUrl: '',
  localStatusUrl: '',
  effectiveResultsUrl: '',
  effectiveUploadUrl: '',
  mysql: {
    enabled: true,
    host: '',
    port: 3306,
    user: '',
    password: '',
    database: '',
    passwordSet: false,
  },
  security: {
    enabled: false,
    token: '',
    tokenSet: false,
    allowIps: [] as string[],
  },
})

const hasResultsUrl = computed(() => !!(form.vehicleResultsUrl || '').trim())
const hasUploadUrl = computed(() => !!(form.vehicleUploadUrl || '').trim())
const usingAnyExplicitUrl = computed(() => hasResultsUrl.value || hasUploadUrl.value)
const usingBothExplicitUrl = computed(() => hasResultsUrl.value && hasUploadUrl.value)

const resultsUrlSource = computed(() => (hasResultsUrl.value ? '完整 URL' : '回退拼接'))
const uploadUrlSource = computed(() => (hasUploadUrl.value ? '完整 URL' : '回退拼接'))

const effectiveResultsUrl = computed(() => {
  const explicit = (form.vehicleResultsUrl || '').trim()
  if (explicit) return explicit
  return assembledFallback('results')
})

const effectiveUploadUrl = computed(() => {
  const explicit = (form.vehicleUploadUrl || '').trim()
  if (explicit) return explicit
  return assembledFallback('upload')
})

const localhostWarn = computed(() => {
  return isLocalHostUrl(effectiveResultsUrl.value) || isLocalHostUrl(effectiveUploadUrl.value)
})

function assembledFallback(kind: 'results' | 'upload') {
  const scheme = (form.vehicleScheme || 'http').replace(/[:/]+$/, '')
  const host = (form.vehicleHost || '').trim() || DEFAULT_VEHICLE_HOST
  const port = form.vehiclePort || 19003
  const project = (form.vehicleProjectName || 'vehicle-smoke').replace(/^\/+|\/+$/g, '')
  const prefix = (form.vehicleApiPrefix || 'works/v1').replace(/^\/+|\/+$/g, '')
  const suffix = kind === 'results' ? 'smoke/results' : 'file/upload'
  return `${scheme}://${host}:${port}/${project}/${prefix}/${suffix}`
}

function isLocalHostUrl(url: string): boolean {
  try {
    const u = new URL(url)
    const h = (u.hostname || '').toLowerCase()
    return h === '127.0.0.1' || h === 'localhost' || h === '::1'
  } catch {
    return false
  }
}

function hostOfUrl(url: string): string {
  try {
    return new URL(url).hostname.toLowerCase()
  } catch {
    return ''
  }
}

async function promptReLogin(detail?: string) {
  clearAuthSession()
  try {
    await ElMessageBox.alert(
      detail || '登录已失效（常见原因：服务刚重启）。请重新登录后再改系统配置。',
      '需要重新登录',
      { type: 'warning', confirmButtonText: '去登录' },
    )
  } catch {
    /* 关闭也跳转 */
  }
  window.location.reload()
}

function validateVehicleUrls(): string {
  const results = (form.vehicleResultsUrl || '').trim()
  const upload = (form.vehicleUploadUrl || '').trim()
  const host = (form.vehicleHost || '').trim()
  if (!results && !upload && !host) {
    return '请填写结果/影像完整 URL，或至少填写回退拼接的主机 IP'
  }
  for (const [label, url] of [
    ['结果回传 URL', results],
    ['影像上传 URL', upload],
  ] as const) {
    if (!url) continue
    try {
      const u = new URL(url)
      if (!['http:', 'https:'].includes(u.protocol) || !u.hostname) {
        return `${label} 无效，须为 http(s)://主机/路径`
      }
    } catch {
      return `${label} 无效，须为 http(s)://主机/路径`
    }
  }
  return ''
}

function formatMb(bytes: number | undefined) {
  if (bytes == null || Number.isNaN(Number(bytes))) return '-'
  return `${(Number(bytes) / (1024 * 1024)).toFixed(1)} MB`
}

function applyData(data: Record<string, any>) {
  form.vehicleResultsUrl = data.vehicleResultsUrl || ''
  form.vehicleUploadUrl = data.vehicleUploadUrl || ''
  form.vehicleScheme = data.vehicleScheme || 'http'
  form.vehicleHost = data.vehicleHost || ''
  form.vehiclePort = Number(data.vehiclePort || 19003)
  form.vehicleProjectName = data.vehicleProjectName || 'vehicle-smoke'
  form.vehicleApiPrefix = data.vehicleApiPrefix || 'works/v1'
  form.timeoutSec = Number(data.timeoutSec || 15)
  form.autoPush = data.autoPush !== false
  form.pushAutoRetry = data.pushAutoRetry !== false
  form.pushMaxRetry = Number(data.pushMaxRetry ?? 3)
  form.plateRecognitionEnabled = !!data.plateRecognitionEnabled
  {
    const n = Number(data.maxInferConcurrent ?? 3)
    const allowed = [1, 2, 3, 4, 5, 6]
    form.maxInferConcurrent = allowed.includes(n) ? n : 3
  }
  {
    const m = String(data.rknnLoadMode || 'single').toLowerCase()
    form.rknnLoadMode = ['auto', 'single', 'multi'].includes(m) ? m : 'single'
  }
  form.detectEnabled = data.detectEnabled !== false
  form.videoDetectTimeoutSec = Number(data.videoDetectTimeoutSec || 1200)
  form.videoJobWaitSec = Number(data.videoJobWaitSec || 1800)
  const nvr = data.nvrPlayback || {}
  form.nvrPlayback.maxDurationSec = Number(nvr.maxDurationSec || 900)
  form.nvrPlayback.downloadTimeoutSec = Number(nvr.downloadTimeoutSec || 90)
  form.nvrPlayback.trySubStream = !!nvr.trySubStream
  form.outputsRetentionDays = Number(data.outputsRetentionDays || 30)
  form.outputsMaxSizeMb = Number(data.outputsMaxSizeMb || 5120)
  form.outputsDiskWarnPercent = Number(data.outputsDiskWarnPercent || 85)
  form.localSignalUrl = data.localSignalUrl || ''
  form.localHeartbeatUrl = data.localHeartbeatUrl || ''
  form.localStatusUrl = data.localStatusUrl || ''
  form.effectiveResultsUrl = data.effectiveResultsUrl || ''
  form.effectiveUploadUrl = data.effectiveUploadUrl || ''

  const mysql = data.mysql || {}
  form.mysql.enabled = mysql.enabled !== false
  form.mysql.host = mysql.host || ''
  form.mysql.port = Number(mysql.port || 3306)
  form.mysql.user = mysql.user || ''
  form.mysql.database = mysql.database || ''
  form.mysql.password = ''
  form.mysql.passwordSet = !!mysql.passwordSet

  const sec = data.security || {}
  form.security.enabled = !!sec.enabled
  form.security.token = sec.token || ''
  form.security.tokenSet = !!sec.tokenSet
  form.security.allowIps = Array.isArray(sec.allowIps) ? [...sec.allowIps] : []
  allowIpsText.value = form.security.allowIps.join('\n')

  disk.value = data.disk || null
}

async function loadConfig() {
  loading.value = true
  vehicleTestMsg.value = ''
  mysqlTestMsg.value = ''
  try {
    const res = await getSystemConfig()
    if (res.status === 'ok' && res.data) {
      applyData(res.data)
    } else {
      ElMessage.error(res.message || '加载配置失败')
    }
  } catch (e: any) {
    if (e instanceof AuthExpiredError) {
      await promptReLogin(e.message)
      return
    }
    ElMessage.error(e?.message || '加载配置失败')
  } finally {
    loading.value = false
  }
}

function buildPayload() {
  const allowIps = allowIpsText.value
    .split(/[\n,;]+/)
    .map((s) => s.trim())
    .filter(Boolean)
  return {
    vehicleResultsUrl: (form.vehicleResultsUrl || '').trim(),
    vehicleUploadUrl: (form.vehicleUploadUrl || '').trim(),
    vehicleScheme: form.vehicleScheme,
    vehicleHost: (form.vehicleHost || '').trim(),
    vehiclePort: form.vehiclePort,
    vehicleProjectName: (form.vehicleProjectName || '').trim(),
    vehicleApiPrefix: (form.vehicleApiPrefix || '').trim(),
    timeoutSec: form.timeoutSec,
    autoPush: form.autoPush,
    pushAutoRetry: form.pushAutoRetry,
    pushMaxRetry: form.pushMaxRetry,
    plateRecognitionEnabled: !!form.plateRecognitionEnabled,
    maxInferConcurrent: form.maxInferConcurrent,
    rknnLoadMode: form.rknnLoadMode,
    detectEnabled: !!form.detectEnabled,
    videoDetectTimeoutSec: form.videoDetectTimeoutSec,
    videoJobWaitSec: form.videoJobWaitSec,
    nvrPlayback: {
      maxDurationSec: form.nvrPlayback.maxDurationSec,
      downloadTimeoutSec: form.nvrPlayback.downloadTimeoutSec,
      trySubStream: !!form.nvrPlayback.trySubStream,
    },
    outputsRetentionDays: form.outputsRetentionDays,
    outputsMaxSizeMb: form.outputsMaxSizeMb,
    outputsDiskWarnPercent: form.outputsDiskWarnPercent,
    mysql: {
      enabled: form.mysql.enabled,
      host: (form.mysql.host || '').trim(),
      port: form.mysql.port,
      user: (form.mysql.user || '').trim(),
      database: (form.mysql.database || '').trim(),
      password: form.mysql.password || '',
    },
    security: {
      enabled: form.security.enabled,
      token: form.security.token || '',
      allowIps,
    },
  }
}

async function onSave() {
  const bad = validateVehicleUrls()
  if (bad) {
    ElMessage.warning(bad)
    return
  }
  if (localhostWarn.value) {
    try {
      await ElMessageBox.confirm(
        '当前回传目标是本机（127.0.0.1 / localhost）。车检服务若不在本机将推失败，是否仍要保存？',
        '本机地址确认',
        { type: 'warning', confirmButtonText: '仍保存', cancelButtonText: '取消' },
      )
    } catch {
      return
    }
  }
  const rh = hostOfUrl(effectiveResultsUrl.value)
  const uh = hostOfUrl(effectiveUploadUrl.value)
  if (rh && uh && rh !== uh) {
    try {
      await ElMessageBox.confirm(
        `结果地址主机（${rh}）与影像地址主机（${uh}）不一致，请确认是否笔误。是否继续保存？`,
        '主机不一致',
        { type: 'warning', confirmButtonText: '继续保存', cancelButtonText: '取消' },
      )
    } catch {
      return
    }
  }

  saving.value = true
  try {
    const res = await saveSystemConfig(buildPayload())
    if (res.status === 'ok') {
      ElMessage.success(res.message || '已保存')
      if (res.data) applyData(res.data)
      // 检测线数量与「同时推理路数」同步，立刻刷新顶栏/摄像头/HTTP 线号
      setDetectLineCount(form.maxInferConcurrent)
    } else {
      ElMessage.error(res.message || '保存失败')
    }
  } catch (e: any) {
    if (e instanceof AuthExpiredError) {
      await promptReLogin(e.message)
      return
    }
    ElMessage.error(e?.message || '保存失败')
  } finally {
    saving.value = false
  }
}

async function onTestVehicle(target: 'results' | 'upload' | 'both') {
  const bad = validateVehicleUrls()
  if (bad) {
    ElMessage.warning(bad)
    return
  }
  testingVehicle.value = true
  vehicleTestMsg.value = ''
  try {
    const res = await testVehicleEndpoints({
      target,
      resultsUrl: effectiveResultsUrl.value,
      uploadUrl: effectiveUploadUrl.value,
      timeoutSec: form.timeoutSec,
    })
    const parts: string[] = []
    const data = res.data || {}
    if (data.results) {
      const u = data.results.url || effectiveResultsUrl.value
      parts.push(`结果 ${u} → ${data.results.message || (data.results.ok ? 'ok' : 'fail')}`)
    }
    if (data.upload) {
      const u = data.upload.url || effectiveUploadUrl.value
      parts.push(`影像 ${u} → ${data.upload.message || (data.upload.ok ? 'ok' : 'fail')}`)
    }
    vehicleTestOk.value = res.status === 'ok'
    vehicleTestMsg.value = parts.join('；') || res.message || '试连完成'
    if (res.status === 'ok') ElMessage.success('试连成功')
    else ElMessage.warning(vehicleTestMsg.value)
  } catch (e: any) {
    if (e instanceof AuthExpiredError) {
      await promptReLogin(e.message)
      return
    }
    vehicleTestOk.value = false
    vehicleTestMsg.value = e?.message || '试连失败'
    ElMessage.error(vehicleTestMsg.value)
  } finally {
    testingVehicle.value = false
  }
}

async function onTestMysql() {
  testingMysql.value = true
  mysqlTestMsg.value = ''
  try {
    if ((form.mysql.password || '').trim()) {
      const bad = validateVehicleUrls()
      if (bad) {
        ElMessage.warning(`请先完善回传地址后再保存密码：${bad}`)
        return
      }
      await saveSystemConfig(buildPayload())
    }
    const res = await testMysqlConnection()
    mysqlTestOk.value = res.status === 'ok'
    mysqlTestMsg.value = res.message || (res.data?.message || '')
    if (res.status === 'ok') ElMessage.success('MySQL 连接成功')
    else ElMessage.error(mysqlTestMsg.value || 'MySQL 连接失败')
  } catch (e: any) {
    if (e instanceof AuthExpiredError) {
      await promptReLogin(e.message)
      return
    }
    mysqlTestOk.value = false
    mysqlTestMsg.value = e?.message || '试连失败'
    ElMessage.error(mysqlTestMsg.value)
  } finally {
    testingMysql.value = false
  }
}

async function onCleanup() {
  try {
    await ElMessageBox.confirm(
      `将按保留天数（${form.outputsRetentionDays} 天）删除过期结果，并按配额清理超限目录。是否继续？`,
      '立即清理',
      { type: 'warning', confirmButtonText: '清理', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  cleaning.value = true
  try {
    const res = await cleanupOutputs(form.outputsRetentionDays)
    if (res.status === 'ok') {
      ElMessage.success(res.message || '清理完成')
      if (res.data?.disk) disk.value = res.data.disk
    } else {
      ElMessage.error(res.message || '清理失败')
    }
  } catch (e: any) {
    if (e instanceof AuthExpiredError) {
      await promptReLogin(e.message)
      return
    }
    ElMessage.error(e?.message || '清理失败')
  } finally {
    cleaning.value = false
  }
}

onMounted(async () => {
  try {
    await refreshPlatform()
  } catch {
    /* ignore */
  }
  if (platform.value === 'gpu' || platform.value === 'rk3588') {
    platformDraft.value = platform.value
  }
  loadConfig()
})
</script>

<style scoped>
.system-config-page {
  width: 100%;
  max-width: min(1480px, 100%);
  margin: 0 auto;
  padding-bottom: 28px;
  box-sizing: border-box;
}

.page-toolbar {
  position: sticky;
  top: 0;
  z-index: 20;
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 16px;
  padding: 12px 16px;
  background: rgba(255, 255, 255, 0.96);
  border: 1px solid #ebeef5;
  border-radius: 10px;
  box-shadow: 0 4px 14px rgba(0, 0, 0, 0.04);
  backdrop-filter: blur(6px);
}

.page-toolbar-text h2 {
  margin: 0 0 4px;
  font-size: 18px;
  color: #303133;
  font-weight: 600;
}

.page-desc {
  margin: 0;
  font-size: 13px;
  color: #909399;
  line-height: 1.5;
}

.page-toolbar-actions {
  display: flex;
  flex-shrink: 0;
  gap: 10px;
  padding-top: 2px;
}

.section-row {
  margin-bottom: 0;
}

.section-card {
  margin-bottom: 16px;
  border-radius: 10px;
  height: calc(100% - 16px);
}

.section-title {
  display: flex;
  align-items: flex-start;
  gap: 10px;
}

.section-index {
  flex: none;
  width: 24px;
  height: 24px;
  border-radius: 50%;
  background: #409eff;
  color: #fff;
  font-size: 13px;
  font-weight: 600;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  margin-top: 1px;
}

.section-name {
  font-size: 15px;
  font-weight: 600;
  color: #303133;
  line-height: 1.3;
}

.section-hint {
  margin-top: 2px;
  font-size: 12px;
  color: #909399;
  line-height: 1.4;
  font-weight: 400;
}

.card-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}

.header-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  flex-shrink: 0;
}

.field-unit {
  margin-top: 2px;
  font-size: 12px;
  color: #c0c4cc;
}

.readonly-url {
  display: block;
  max-width: 100%;
}

.mb-12 {
  margin-bottom: 12px;
}

.mt-8 {
  margin-top: 8px;
}

.ml-8 {
  margin-left: 8px;
}

.ml-6 {
  margin-left: 6px;
}

.effective-block {
  width: 100%;
}

.effective-row {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 6px;
  min-width: 0;
}

.effective-label {
  flex: none;
  width: 36px;
  color: #909399;
  font-size: 13px;
}

.effective-row .el-text {
  flex: 1;
  min-width: 0;
}

.switch-with-hint {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}

.hint-text {
  color: #909399;
  font-size: 13px;
  line-height: 1.4;
}

.test-msg {
  margin-top: 8px;
  font-size: 13px;
  padding: 8px 10px;
  border-radius: 4px;
}

.test-msg.ok {
  background: #f0f9eb;
  color: #67c23a;
}

.test-msg.fail {
  background: #fef0f0;
  color: #f56c6c;
}

.disk-desc {
  margin-top: 4px;
}

@media (max-width: 768px) {
  .page-toolbar {
    flex-direction: column;
    position: static;
  }

  .page-toolbar-actions {
    width: 100%;
    justify-content: flex-end;
  }
}
</style>
