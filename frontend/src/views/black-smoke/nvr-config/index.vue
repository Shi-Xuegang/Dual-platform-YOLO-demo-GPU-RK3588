<template>
  <div class="nvr-config-page">
    <!-- 顶部：页面标题 + 描述 -->
    <div class="page-header">
      <h2>摄像头 / NVR 配置 <el-tag size="small" type="success">检测线 {{ currentLine }}</el-tag></h2>
      <p class="page-desc">
        当前检测线独立保存 NVR 参数；切换侧栏「检测线」后互不影响。支持 RTSP，可管理多路通道。
      </p>
    </div>

    <!-- 中部：配置表单 + 测试结果 -->
    <el-row :gutter="20" class="config-section">
      <!-- 配置表单卡片 -->
      <el-col :span="16">
        <el-card shadow="hover" class="config-form-card">
          <template #header>
            <div class="card-header">
              <span>{{ formTitle }}</span>
              <el-tag v-if="isEditing" type="warning" size="small">编辑模式</el-tag>
            </div>
          </template>

          <el-form
            ref="formRef"
            :model="formData"
            :rules="formRules"
            label-width="120px"
            class="config-form"
          >
            <!-- NVR IP -->
            <el-form-item label="NVR IP 地址" prop="ip">
              <el-input
                v-model="formData.ip"
                placeholder="例如：192.168.1.100"
                :disabled="testing"
                clearable
              />
            </el-form-item>

            <!-- 端口 -->
            <el-form-item label="端口" prop="port">
              <el-input-number
                v-model="formData.port"
                :min="1"
                :max="65535"
                :disabled="testing"
                controls-position="right"
              />
            </el-form-item>

            <!-- 账号 -->
            <el-form-item label="账号" prop="account">
              <el-input
                v-model="formData.account"
                placeholder="NVR 登录账号"
                :disabled="testing"
                clearable
              />
            </el-form-item>

            <!-- 密码 -->
            <el-form-item label="密码" prop="password">
              <el-input
                v-model="formData.password"
                type="password"
                show-password
                placeholder="NVR 登录密码"
                :disabled="testing"
              />
            </el-form-item>

            <!-- 通道号 -->
            <el-form-item label="通道号" prop="channel">
              <el-select
                v-model="formData.channel"
                placeholder="选择通道号"
                :disabled="testing"
              >
                <el-option
                  v-for="ch in 16"
                  :key="ch"
                  :label="`通道 ${ch}`"
                  :value="ch"
                />
              </el-select>
            </el-form-item>

            <!-- 码流类型 -->
            <el-form-item label="码流类型" prop="streamType">
              <el-radio-group v-model="formData.streamType" :disabled="testing">
                <el-radio value="main">主码流</el-radio>
                <el-radio value="sub">子码流</el-radio>
              </el-radio-group>
            </el-form-item>

            <!-- RTSP 地址：默认同步上方字段，可改、可复制 -->
            <el-form-item label="RTSP 地址">
              <el-input
                v-model="rtspUrl"
                :disabled="testing"
                placeholder="填写上方信息后自动生成，也可粘贴厂家完整地址"
                @input="onRtspUrlInput"
              >
                <template #prepend>
                  <el-icon><Connection /></el-icon>
                </template>
                <template #append>
                  <el-button :disabled="!rtspUrl" @click="copyRtspUrl">复制</el-button>
                </template>
              </el-input>
              <div class="rtsp-hint">
                <span v-if="rtspUrlManual">已手动修改，测试/保存将使用此地址。</span>
                <span v-else>随 IP、通道、码流自动生成。</span>
                <el-button
                  v-if="rtspUrlManual"
                  type="primary"
                  link
                  @click="restoreAutoRtspUrl"
                >
                  恢复自动生成
                </el-button>
              </div>
            </el-form-item>

            <!-- 操作按钮 -->
            <el-form-item class="form-actions">
              <el-button
                type="warning"
                :loading="testing"
                @click="handleTestConnection"
              >
                <el-icon><Connection /></el-icon>
                {{ testing ? '测试中...' : '测试连接' }}
              </el-button>
              <el-button
                type="primary"
                :loading="saving"
                @click="handleSave"
              >
                <el-icon><Check /></el-icon>
                {{ saving ? '保存中...' : '保存配置' }}
              </el-button>
              <el-button @click="handleReset" :disabled="testing || saving">
                重置
              </el-button>
            </el-form-item>
          </el-form>
        </el-card>
      </el-col>

      <!-- 测试结果卡片 -->
      <el-col :span="8">
        <el-card shadow="hover" class="test-result-card">
          <template #header>
            <span>测试结果</span>
          </template>

          <div class="test-result-content">
            <!-- 待测试 -->
            <div v-if="testResult.status === 'idle'" class="result-placeholder">
              <el-icon :size="48" color="#c0c4cc"><Connection /></el-icon>
              <p>点击"测试连接"开始检测</p>
            </div>

            <!-- 测试中 -->
            <div v-else-if="testing" class="result-placeholder">
              <el-icon :size="48" color="#e6a23c" class="is-loading"><Loading /></el-icon>
              <p>正在连接 NVR...</p>
            </div>

            <!-- 测试成功 -->
            <div v-else-if="testResult.status === 'success'" class="result-block">
              <el-tag type="success" effect="dark" size="large">
                <el-icon><CircleCheck /></el-icon>
                连接成功
              </el-tag>
              <div class="result-detail">
                <div class="detail-item">
                  <span class="detail-label">延迟</span>
                  <span class="detail-value">{{ testResult.latency }} ms</span>
                </div>
                <div class="detail-item">
                  <span class="detail-label">状态</span>
                  <span class="detail-value">{{ testResult.message }}</span>
                </div>
                <div class="detail-item">
                  <span class="detail-label">RTSP</span>
                  <span class="detail-value rtsp-url">{{ rtspUrl }}</span>
                </div>
              </div>
            </div>

            <!-- 测试失败 -->
            <div v-else class="result-block">
              <el-tag type="danger" effect="dark" size="large">
                <el-icon><CircleClose /></el-icon>
                连接失败
              </el-tag>
              <div class="result-detail">
                <div class="detail-item">
                  <span class="detail-label">状态</span>
                  <span class="detail-value">{{ testResult.message }}</span>
                </div>
                <div class="detail-item">
                  <span class="detail-label">建议</span>
                  <span class="detail-value">请检查 IP、端口、账号密码是否正确</span>
                </div>
              </div>
            </div>
          </div>
        </el-card>
      </el-col>
    </el-row>

    <!-- 底部：已保存配置列表 -->
    <el-card shadow="hover" class="saved-list-card">
      <template #header>
        <div class="card-header">
          <span>已保存配置</span>
          <el-button type="primary" size="small" @click="handleAdd">
            <el-icon><Plus /></el-icon>
            新增配置
          </el-button>
        </div>
      </template>

      <el-table :data="configList" v-loading="listLoading" stripe>
        <el-table-column type="index" label="序号" width="60" align="center" />
        <el-table-column prop="ip" label="NVR IP" width="160" />
        <el-table-column prop="port" label="端口" width="80" align="center" />
        <el-table-column label="通道" width="100" align="center">
          <template #default="{ row }">
            <el-tag size="small">通道 {{ row.channel }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="码流" width="100" align="center">
          <template #default="{ row }">
            <el-tag
              size="small"
              :type="row.streamType === 'main' ? 'primary' : 'info'"
            >
              {{ row.streamType === 'main' ? '主码流' : '子码流' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="100" align="center">
          <template #default="{ row }">
            <el-tag
              :type="row.status === 'normal' ? 'success' : 'danger'"
              size="small"
            >
              {{ row.status === 'normal' ? '正常' : '离线' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="160" align="center" fixed="right">
          <template #default="{ row }">
            <el-button type="primary" size="small" text @click="handleEdit(row)">
              编辑
            </el-button>
            <el-button type="danger" size="small" text @click="handleDelete(row)">
              删除
            </el-button>
          </template>
        </el-table-column>

        <template #empty>
          <el-empty description="暂无配置，点击右上角新增配置" />
        </template>
      </el-table>
    </el-card>
  </div>
</template>

<script setup lang="ts">
import { ref, reactive, computed, watch, onMounted } from 'vue'
import { ElMessage, ElMessageBox, type FormInstance, type FormRules } from 'element-plus'
import {
  Connection,
  Check,
  Loading,
  CircleCheck,
  CircleClose,
  Plus
} from '@element-plus/icons-vue'
import { buildRtspUrl } from '@/utils/black-smoke/rtsp-url'
import { useDetectLine } from '@/composables/useDetectLine'
import {
  getNvrConfigList,
  saveNvrConfig,
  deleteNvrConfig,
  testNvrConnection
} from '@/api/black-smoke/nvr-config'
import type { NvrConfig, StreamType } from '@/types/black-smoke/common'

const { currentLine } = useDetectLine()

// ========== 表单数据 ==========
interface FormData {
  id?: number
  ip: string
  port: number
  account: string
  password: string
  channel: number
  streamType: StreamType
}

const formRef = ref<FormInstance>()
const isEditing = ref(false)

const formData = reactive<FormData>({
  id: undefined,
  ip: '',
  port: 554,
  account: '',
  password: '',
  channel: 1,
  streamType: 'main'
})

// ========== IP 校验器 ==========
function validateIp(_rule: any, value: string, callback: any) {
  if (!value) {
    callback(new Error('请输入 NVR IP 地址'))
    return
  }
  const pattern = /^(\d{1,3}\.){3}\d{1,3}$/
  if (!pattern.test(value)) {
    callback(new Error('IP 地址格式不正确'))
    return
  }
  const valid = value.split('.').every(part => {
    const num = parseInt(part)
    return num >= 0 && num <= 255
  })
  if (!valid) {
    callback(new Error('IP 地址每段范围 0~255'))
    return
  }
  callback()
}

// ========== 表单校验规则 ==========
const formRules: FormRules = {
  ip: [{ required: true, validator: validateIp, trigger: 'blur' }],
  port: [{ required: true, message: '请输入端口', trigger: 'blur' }],
  account: [{ required: true, message: '请输入账号', trigger: 'blur' }],
  password: [{ required: true, message: '请输入密码', trigger: 'blur' }],
  channel: [{ required: true, message: '请选择通道号', trigger: 'change' }],
  streamType: [{ required: true, message: '请选择码流类型', trigger: 'change' }]
}

// ========== 计算属性 ==========
const formTitle = computed(() => (isEditing.value ? '编辑 NVR 配置' : '新增 NVR 配置'))

/** 按表单字段自动拼接 */
const autoRtspUrl = computed(() => {
  if (!formData.ip || !formData.account || !formData.password) {
    return ''
  }
  return buildRtspUrl({
    id: formData.id,
    ip: formData.ip,
    port: formData.port,
    account: formData.account,
    password: formData.password,
    channel: formData.channel,
    streamType: formData.streamType,
    rtspUrl: '',
    status: 'offline'
  })
})

const rtspUrl = ref('')
const rtspUrlManual = ref(false)

watch(autoRtspUrl, (next) => {
  if (!rtspUrlManual.value) {
    rtspUrl.value = next
  }
})

function onRtspUrlInput() {
  rtspUrlManual.value = rtspUrl.value.trim() !== autoRtspUrl.value
}

function restoreAutoRtspUrl() {
  rtspUrlManual.value = false
  rtspUrl.value = autoRtspUrl.value
}

async function copyRtspUrl() {
  const text = (rtspUrl.value || '').trim()
  if (!text) {
    ElMessage.warning('暂无 RTSP 地址可复制')
    return
  }
  try {
    await navigator.clipboard.writeText(text)
    ElMessage.success('RTSP 地址已复制')
  } catch {
    ElMessage.error('复制失败，请手动选中后复制')
  }
}

// ========== 测试结果 ==========
interface TestResult {
  status: 'idle' | 'success' | 'failed'
  message: string
  latency: number
}

const testResult = reactive<TestResult>({
  status: 'idle',
  message: '',
  latency: 0
})

const testing = ref(false)
const saving = ref(false)

// ========== 列表数据 ==========
const listLoading = ref(false)
const configList = ref<NvrConfig[]>([])

// ========== 方法 ==========

/** 加载配置列表 */
async function loadConfigList() {
  listLoading.value = true
  try {
    const res: any = await getNvrConfigList(currentLine.value)
    configList.value = res.list || []
  } catch {
    configList.value = []
  } finally {
    listLoading.value = false
  }
}

/** 测试连接：真实探测 TCP + OpenCV 打开 RTSP 读帧 */
async function handleTestConnection() {
  if (!formRef.value) return
  await formRef.value.validate(async (valid) => {
    if (!valid) {
      ElMessage.warning('请填写完整配置信息')
      return
    }

    testing.value = true
    testResult.status = 'idle'
    const t0 = Date.now()
    try {
      const res: any = await testNvrConnection({
        ip: formData.ip,
        port: formData.port,
        account: formData.account,
        password: formData.password,
        channel: formData.channel,
        streamType: formData.streamType,
        stream_type: formData.streamType,
        rtspUrl: rtspUrl.value
      })
      const latency = Date.now() - t0
      const opened = res?.status === 'ok' && res?.rtsp_open === true
      if (opened) {
        testResult.status = 'success'
        testResult.message = res.message || 'RTSP 拉流探测成功'
        testResult.latency = latency
        ElMessage.success(res.message || `连接成功，耗时 ${latency}ms`)
      } else {
        testResult.status = 'failed'
        testResult.message = res?.message || '连接失败'
        testResult.latency = latency
        ElMessage.error(res?.message || '连接失败：无法打开视频流')
      }
    } catch (e: any) {
      testResult.status = 'failed'
      testResult.message = e?.message || '请求异常'
      ElMessage.error(e?.message || '测试请求异常')
    } finally {
      testing.value = false
    }
  })
}

/** 保存配置：表单校验通过后保存，刷新列表 */
async function handleSave() {
  if (!formRef.value) return
  await formRef.value.validate(async (valid) => {
    if (!valid) {
      ElMessage.warning('请填写完整配置信息')
      return
    }

    saving.value = true
    try {
      const config: NvrConfig = {
        id: formData.id,
        ip: formData.ip,
        port: formData.port,
        account: formData.account,
        password: formData.password,
        channel: formData.channel,
        streamType: formData.streamType,
        rtspUrl: rtspUrl.value,
        status: testResult.status === 'success' ? 'normal' : 'offline'
      }
      await saveNvrConfig(config, currentLine.value)
      ElMessage.success(isEditing.value ? '配置已更新' : '配置已保存')
      resetForm()
      await loadConfigList()
    } catch {
      ElMessage.error('保存失败')
    } finally {
      saving.value = false
    }
  })
}

/** 重置表单 */
function resetForm() {
  isEditing.value = false
  formData.id = undefined
  formData.ip = ''
  formData.port = 554
  formData.account = ''
  formData.password = ''
  formData.channel = 1
  formData.streamType = 'main'
  rtspUrl.value = ''
  rtspUrlManual.value = false
  testResult.status = 'idle'
  testResult.message = ''
  testResult.latency = 0
  formRef.value?.resetFields()
}

/** 重置按钮 */
function handleReset() {
  resetForm()
}

/** 新增配置（打开空白表单） */
function handleAdd() {
  resetForm()
}

/** 编辑：将数据加载到表单 */
function handleEdit(row: NvrConfig) {
  isEditing.value = true
  formData.id = row.id
  formData.ip = row.ip
  formData.port = row.port
  formData.account = row.account
  formData.password = row.password === '***' ? '' : row.password
  formData.channel = row.channel
  formData.streamType = row.streamType
  const autoUrl = buildRtspUrl({
    id: row.id,
    ip: row.ip,
    port: row.port,
    account: row.account,
    password: formData.password,
    channel: row.channel,
    streamType: row.streamType,
    rtspUrl: '',
    status: 'offline'
  })
  const savedUrl = (row.rtspUrl || '').trim()
  if (savedUrl && savedUrl !== autoUrl) {
    rtspUrl.value = savedUrl
    rtspUrlManual.value = true
  } else {
    rtspUrlManual.value = false
    rtspUrl.value = autoUrl
  }
  formRef.value?.clearValidate()
  ElMessage.info('已加载配置，请修改后保存')
}

/** 删除：el-message-box 确认后删除 */
function handleDelete(row: NvrConfig) {
  ElMessageBox.confirm(
    `确定删除 NVR 配置 ${row.ip}（通道 ${row.channel}）吗？删除后不可恢复。`,
    '删除确认',
    {
      confirmButtonText: '确定删除',
      cancelButtonText: '取消',
      type: 'warning'
    }
  )
    .then(async () => {
      try {
        await deleteNvrConfig(row.id!, currentLine.value)
        ElMessage.success('删除成功')
        await loadConfigList()
      } catch {
        ElMessage.error('删除失败')
      }
    })
    .catch(() => {})
}

// ========== 生命周期 ==========
onMounted(() => {
  loadConfigList()
})

watch(currentLine, () => {
  loadConfigList()
})
</script>

<style scoped>
.nvr-config-page {
  padding: 16px 18px 20px;
  height: 100%;
  overflow-y: auto;
  font-size: 15px;
  color: #303133;
}

.nvr-config-page :deep(.el-button) {
  font-size: 14px;
}

.nvr-config-page :deep(.el-input__inner),
.nvr-config-page :deep(.el-select .el-select__wrapper),
.nvr-config-page :deep(.el-checkbox__label),
.nvr-config-page :deep(.el-radio__label),
.nvr-config-page :deep(.el-tag),
.nvr-config-page :deep(.el-form-item__label),
.nvr-config-page :deep(.el-table),
.nvr-config-page :deep(.el-table th),
.nvr-config-page :deep(.el-table td),
.nvr-config-page :deep(.el-alert__title) {
  font-size: 14px;
}

.page-header {
  margin-bottom: 16px;
}

.page-header h2 {
  margin: 0 0 8px 0;
  font-size: 20px;
  color: #303133;
}

.page-desc {
  margin: 0;
  font-size: 15px;
  color: #909399;
  line-height: 1.6;
}

.config-section {
  margin-bottom: 20px;
}

.config-form-card,
.test-result-card,
.saved-list-card {
  border-radius: 8px;
}

.card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 16px;
  font-weight: 600;
}

.config-form {
  max-width: 600px;
}

.form-actions {
  display: flex;
  gap: 12px;
  margin-top: 16px;
}

.test-result-content {
  min-height: 240px;
  display: flex;
  align-items: center;
  justify-content: center;
}

.result-placeholder {
  text-align: center;
  color: #909399;
}

.result-placeholder p {
  margin: 12px 0 0 0;
  font-size: 15px;
}

.result-block {
  width: 100%;
  text-align: center;
}

.result-detail {
  margin-top: 16px;
  text-align: left;
}

.detail-item {
  display: flex;
  justify-content: space-between;
  padding: 8px 0;
  border-bottom: 1px solid #f0f0f0;
  font-size: 14px;
}

.detail-item:last-child {
  border-bottom: none;
}

.detail-label {
  color: #909399;
  flex-shrink: 0;
}

.detail-value {
  color: #303133;
  font-weight: 500;
  text-align: right;
}

.detail-value.rtsp-url {
  max-width: 260px;
  word-break: break-all;
  font-family: monospace;
  font-size: 13px;
}

.saved-list-card {
  margin-top: 20px;
}
</style>

