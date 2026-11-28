<template>
  <div class="yolo-config-page">
    <el-row :gutter="16" class="main-content">
      <el-col :span="14" class="left-col">
        <!-- 拉流配置 -->
        <el-card shadow="hover" class="section-card stream-card">
          <template #header>
            <div class="card-header">
              <span>拉流</span>
              <el-tag size="small" type="success">检测线 {{ currentLine }}</el-tag>
              <el-tag size="small" type="info">目标拉流帧率 + 默认摄像头</el-tag>
            </div>
          </template>

          <el-form label-width="120px" label-position="right">
            <el-form-item label="拉流帧率">
              <div class="slider-wrapper">
                <el-slider
                  v-model="config.streamFps"
                  :min="1"
                  :max="30"
                  :step="1"
                  show-input
                />
              </div>
              <div class="form-tip">单位：帧/秒。保存后下次启动拉流按此帧率更新 latest_frame（RTSP 会读流清缓冲并节流）。</div>
            </el-form-item>

            <el-form-item v-if="nvrList.length > 1" label="默认摄像头">
              <el-select
                v-model="config.defaultNvrId"
                placeholder="请选择摄像头"
                style="width: 100%"
                clearable
              >
                <el-option
                  v-for="item in nvrList"
                  :key="item.id"
                  :label="nvrLabel(item)"
                  :value="item.id"
                />
              </el-select>
              <div class="form-tip">保存后作为「摄像头检测」页默认摄像头。</div>
            </el-form-item>

            <el-form-item v-else-if="nvrList.length === 1" label="默认摄像头">
              <el-tag type="success">{{ nvrLabel(nvrList[0]) }}</el-tag>
              <div class="form-tip">当前仅 1 路 NVR，将自动作为默认摄像头。</div>
            </el-form-item>

            <el-form-item v-else label="默认摄像头">
              <el-alert
                title="暂无 NVR 配置，请先在「NVR摄像头配置」中添加"
                type="warning"
                :closable="false"
                show-icon
              />
            </el-form-item>
          </el-form>
        </el-card>

        <!-- 推理配置 -->
        <el-card shadow="hover" class="section-card infer-card">
          <template #header>
            <div class="card-header">
              <span>推理</span>
              <el-tag v-if="modelLoaded" size="small" type="success">模型已加载</el-tag>
            </div>
          </template>

          <el-form :model="config" label-width="120px" label-position="right">
            <el-form-item label="模型文件">
              <div class="model-file-row">
                <el-select
                  v-model="config.modelFile"
                  filterable
                  allow-create
                  clearable
                  :placeholder="modelSelectPlaceholder"
                  style="flex: 1; min-width: 0"
                  @change="onModelFileInputChange"
                >
                  <el-option
                    v-for="m in availableModels"
                    :key="m"
                    :label="m"
                    :value="m"
                  />
                </el-select>
                <el-button :icon="Folder" @click="triggerFileSelect">本地</el-button>
                <el-button :icon="Delete" circle @click="clearModelFile" />
                <input
                  ref="fileInputRef"
                  type="file"
                  :accept="fileAccept"
                  style="display: none"
                  @change="handleFileChange"
                />
              </div>
              <div class="form-tip">{{ modelSelectTip }}</div>
            </el-form-item>

            <el-form-item label="置信度阈值">
              <div class="slider-wrapper">
                <el-slider
                  v-model="config.confidence"
                  :min="0"
                  :max="1"
                  :step="0.05"
                  show-input
                  @change="onConfigChange"
                />
              </div>
            </el-form-item>

            <el-form-item label="NMS阈值">
              <div class="slider-wrapper">
                <el-slider
                  v-model="config.nmsThresh"
                  :min="0.1"
                  :max="1.0"
                  :step="0.05"
                  show-input
                  @change="onConfigChange"
                />
              </div>
            </el-form-item>

            <el-form-item label="输入尺寸">
              <el-radio-group v-model="config.inputSize" @change="onConfigChange">
                <el-radio-button :value="320">320</el-radio-button>
                <el-radio-button :value="416">416</el-radio-button>
                <el-radio-button :value="640">640</el-radio-button>
              </el-radio-group>
            </el-form-item>

            <el-form-item label="推理帧率">
              <div class="slider-wrapper">
                <el-slider
                  v-model="config.fps"
                  :min="1"
                  :max="30"
                  :step="1"
                  show-input
                  @change="onConfigChange"
                />
              </div>
              <div class="form-tip">单位：帧/秒。保存后写入配置，检测时按此抽帧推理。</div>
            </el-form-item>

            <el-form-item label="绘制样式">
              <el-row :gutter="12" class="draw-config-row">
                <el-col :span="12">
                  <div class="draw-config-item">
                    <span class="draw-label">检测框颜色</span>
                    <el-color-picker v-model="config.drawConfig.boxColor" @change="onConfigChange" />
                  </div>
                </el-col>
                <el-col :span="12">
                  <div class="draw-config-item">
                    <span class="draw-label">标签名称</span>
                    <el-input v-model="config.drawConfig.labelName" size="small" @change="onConfigChange" />
                  </div>
                </el-col>
                <el-col :span="12">
                  <div class="draw-config-item">
                    <span class="draw-label">标签文字颜色</span>
                    <el-color-picker v-model="config.drawConfig.labelTextColor" @change="onConfigChange" />
                  </div>
                </el-col>
                <el-col :span="12">
                  <div class="draw-config-item">
                    <span class="draw-label">标签背景色</span>
                    <el-color-picker v-model="config.drawConfig.labelBgColor" @change="onConfigChange" />
                  </div>
                </el-col>
                <el-col :span="12">
                  <div class="draw-config-item">
                    <span class="draw-label">检测框线宽</span>
                    <el-input-number
                      v-model="config.drawConfig.boxLineWidth"
                      :min="1"
                      :max="10"
                      :step="1"
                      size="small"
                      @change="onConfigChange"
                    />
                  </div>
                </el-col>
              </el-row>
            </el-form-item>

            <el-form-item label-width="0" class="action-buttons">
              <el-button type="primary" :icon="VideoPlay" :loading="testingModel" @click="handleTestLoad">
                测试加载模型
              </el-button>
              <el-button type="success" :icon="Check" :loading="saving" @click="handleSaveConfig">
                保存配置
              </el-button>
              <el-button :icon="RefreshLeft" @click="handleResetDefault">
                恢复默认
              </el-button>
            </el-form-item>

            <el-form-item v-if="loadTime !== null" label-width="0">
              <el-alert
                :title="`模型加载成功，耗时 ${loadTime.toFixed(2)} 秒`"
                type="success"
                :closable="false"
                show-icon
              />
            </el-form-item>
          </el-form>
        </el-card>

        <!-- 画质 / 可判读阈值 -->
        <el-card shadow="hover" class="section-card quality-card">
          <template #header>
            <div class="card-header">
              <span>画质可判读</span>
              <el-tag size="small" type="warning">写入 quality_config.json</el-tag>
            </div>
          </template>

          <el-form label-width="140px" label-position="right">
            <el-form-item label="启用评估">
              <el-switch v-model="quality.enabled" />
              <div class="form-tip">关闭后检测仍跑，但可判读状态固定按可判读处理。</div>
            </el-form-item>

            <el-form-item label="抽样间隔">
              <div class="slider-wrapper">
                <el-slider v-model="quality.sampleEveryN" :min="1" :max="30" :step="1" show-input />
              </div>
              <div class="form-tip">每隔 N 帧抽 1 帧评估（减轻 RK3588 CPU）。</div>
            </el-form-item>

            <el-form-item label="平均灰度下限">
              <div class="slider-wrapper">
                <el-slider v-model="quality.meanGrayMin" :min="0" :max="255" :step="1" show-input />
              </div>
            </el-form-item>

            <el-form-item label="平均灰度上限">
              <div class="slider-wrapper">
                <el-slider v-model="quality.meanGrayMax" :min="0" :max="255" :step="1" show-input />
              </div>
              <div class="form-tip">建议区约 40–220（验收文档 8 位灰度建议值）。</div>
            </el-form-item>

            <el-form-item label="过曝占比上限">
              <div class="slider-wrapper">
                <el-slider v-model="quality.overExposeRatioMax" :min="0" :max="0.5" :step="0.01" show-input />
              </div>
            </el-form-item>

            <el-form-item label="近黑像素占比上限">
              <div class="slider-wrapper">
                <el-slider v-model="quality.underExposeRatioMax" :min="0" :max="0.5" :step="0.01" show-input />
              </div>
              <div class="form-tip">
                仅作「受限」信号，不会单独判「不可判读」（黑烟本身会产生近黑像素）。整帧过暗仍看灰度均值下限。
              </div>
            </el-form-item>

            <el-form-item label="过曝灰度门限">
              <div class="slider-wrapper">
                <el-slider v-model="quality.overThresh" :min="200" :max="255" :step="1" show-input />
              </div>
            </el-form-item>

            <el-form-item label="近黑灰度门限">
              <div class="slider-wrapper">
                <el-slider v-model="quality.underThresh" :min="0" :max="50" :step="1" show-input />
              </div>
              <div class="form-tip">像素灰度 ≤ 此值计为近黑；配合上方占比仅影响「受限」。</div>
            </el-form-item>

            <el-form-item label="不可判读占比">
              <div class="slider-wrapper">
                <el-slider v-model="quality.unreadableRatio" :min="0.05" :max="1" :step="0.05" show-input />
              </div>
              <div class="form-tip">
                抽样中不可判读帧占比 ≥ 此值 → 整次标「不可判读」。若本次已检出黑烟，系统会降为「受限」，避免浓烟误伤。
              </div>
            </el-form-item>

            <el-form-item label="受限占比">
              <div class="slider-wrapper">
                <el-slider v-model="quality.limitedRatio" :min="0.05" :max="1" :step="0.05" show-input />
              </div>
              <div class="form-tip">不可判读+受限合计占比 ≥ 此值 → 整次标为「受限」。</div>
            </el-form-item>
          </el-form>
        </el-card>

        <!-- 站点编码 / 时钟偏差阈值 -->
        <el-card shadow="hover" class="section-card station-card">
          <template #header>
            <div class="card-header">
              <span>站点与时钟</span>
              <el-tag size="small" type="success">写入 station_config.json</el-tag>
            </div>
          </template>

          <el-form label-width="140px" label-position="right">
            <el-form-item label="站点编码">
              <el-input v-model="station.stationCode" placeholder="如 31010501" maxlength="32" clearable />
              <div class="form-tip">写入上报包 StationCode，现场可改。</div>
            </el-form-item>
            <el-form-item label="站名">
              <el-input v-model="station.stationName" placeholder="检测站名称" maxlength="64" clearable />
            </el-form-item>
            <el-form-item label="检测线">
              <el-input v-model="station.lineName" placeholder="可选" maxlength="64" clearable />
            </el-form-item>
            <el-form-item label="时钟偏差告警">
              <div class="slider-wrapper">
                <el-slider v-model="station.clockSkewWarnSec" :min="1" :max="60" :step="1" show-input />
              </div>
              <div class="form-tip">设备时间与浏览器相差超过该秒数时，监控条提示校时。</div>
            </el-form-item>
          </el-form>
        </el-card>
      </el-col>

      <el-col :span="10">
        <el-card shadow="hover" class="preview-card">
          <template #header>
            <div class="card-header">
              <span>预览效果</span>
              <el-button size="small" :icon="Refresh" circle @click="renderPreview" />
            </div>
          </template>

          <div class="preview-container">
            <el-image :src="previewSvg" fit="contain" class="preview-image" preview-teleported />
            <canvas ref="previewCanvasRef" class="preview-canvas" />
          </div>

          <div class="model-status">
            <el-descriptions :column="1" border size="small">
              <el-descriptions-item label="模型状态">
                <el-tag :type="modelLoaded ? 'success' : 'info'" size="small">
                  {{ modelLoaded ? '已加载' : '未加载' }}
                </el-tag>
              </el-descriptions-item>
              <el-descriptions-item label="模型文件">
                {{ config.modelFile || '未设置' }}
              </el-descriptions-item>
              <el-descriptions-item label="拉流帧率">
                {{ config.streamFps }} 帧/秒
              </el-descriptions-item>
              <el-descriptions-item label="推理帧率">
                {{ config.fps }} 帧/秒
              </el-descriptions-item>
              <el-descriptions-item label="置信度阈值">
                {{ config.confidence.toFixed(2) }}
              </el-descriptions-item>
              <el-descriptions-item label="NMS阈值">
                {{ config.nmsThresh.toFixed(2) }}
              </el-descriptions-item>
              <el-descriptions-item label="输入尺寸">
                {{ config.inputSize }} × {{ config.inputSize }}
              </el-descriptions-item>
              <el-descriptions-item label="默认摄像头">
                {{ defaultNvrSummary }}
              </el-descriptions-item>
              <el-descriptions-item label="画质评估">
                {{ quality.enabled ? '已启用' : '已关闭' }}
              </el-descriptions-item>
              <el-descriptions-item label="灰度区间">
                {{ quality.meanGrayMin }} – {{ quality.meanGrayMax }}
              </el-descriptions-item>
              <el-descriptions-item label="不可判读占比">
                {{ quality.unreadableRatio }}
              </el-descriptions-item>
              <el-descriptions-item label="站点编码">
                {{ station.stationCode || '-' }}
              </el-descriptions-item>
              <el-descriptions-item label="站名">
                {{ station.stationName || '-' }}
              </el-descriptions-item>
              <el-descriptions-item label="时钟告警阈值">
                {{ station.clockSkewWarnSec }} 秒
              </el-descriptions-item>
            </el-descriptions>
          </div>
        </el-card>
      </el-col>
    </el-row>
  </div>
</template>

<script setup lang="ts">
import { ref, reactive, computed, onMounted, watch, nextTick } from 'vue'
import {
  Folder, Delete, VideoPlay, Check, RefreshLeft, Refresh
} from '@element-plus/icons-vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  getYoloConfig, saveYoloConfig, testLoadModel,
  getQualityConfig, saveQualityConfig,
  getStationConfig, saveStationConfig
} from '@/api/black-smoke/yolo-config'
import { getNvrConfigList } from '@/api/black-smoke/nvr-config'
import { useDetectLine } from '@/composables/useDetectLine'
import { usePlatform } from '@/composables/usePlatform'

const { isRk, isGpu, modelAcceptHint, platformLabel, refreshPlatform } = usePlatform()

const { currentLine } = useDetectLine()

const availableModels = ref<string[]>([])
const fileAccept = computed(() => (isRk.value ? '.rknn' : '.pt,.onnx,.engine'))
const modelSelectPlaceholder = computed(() =>
  isRk.value
    ? '从服务器 models/ 选择 .rknn，可手动输入文件名'
    : '从服务器 models/ 选择 .pt/.onnx/.engine，可手动输入文件名',
)
const modelSelectTip = computed(() => {
  if (isRk.value) {
    return '当前平台 RK3588：下拉列表来自服务器 models/ 的 .rknn。「本地」只取文件名，板上须用 .rknn 推理。'
  }
  if (isGpu.value) {
    return '当前平台 GPU：下拉列表来自服务器 models/ 的 .pt/.onnx/.engine。'
  }
  return `当前平台：${platformLabel.value}。请先在系统配置确认平台后再选模型。`
})

interface DrawConfig {
  boxColor: string
  labelName: string
  labelTextColor: string
  labelBgColor: string
  boxLineWidth: number
}

interface StreamInferConfig {
  modelFile: string
  confidence: number
  nmsThresh: number
  inputSize: number
  fps: number
  streamFps: number
  defaultNvrId: number | null
  drawConfig: DrawConfig
}

interface QualityConfig {
  enabled: boolean
  sampleEveryN: number
  meanGrayMin: number
  meanGrayMax: number
  overExposeRatioMax: number
  underExposeRatioMax: number
  overThresh: number
  underThresh: number
  unreadableRatio: number
  limitedRatio: number
}

interface StationConfig {
  stationCode: string
  stationName: string
  lineName: string
  clockSkewWarnSec: number
}

interface NvrItem {
  id: number
  ip?: string
  port?: number
  channel?: number
  streamType?: string
  account?: string
}

const DEFAULT_CONFIG: StreamInferConfig = {
  modelFile: '',
  confidence: 0.3,
  nmsThresh: 0.45,
  inputSize: 640,
  fps: 10,
  streamFps: 25,
  defaultNvrId: null,
  drawConfig: {
    boxColor: '#FF0000',
    labelName: '黑烟',
    labelTextColor: '#FFFFFF',
    labelBgColor: '#FF0000',
    boxLineWidth: 2
  }
}

/** 与 backend/quality_config.json 初始默认一致 */
const DEFAULT_QUALITY: QualityConfig = {
  enabled: true,
  sampleEveryN: 5,
  meanGrayMin: 40,
  meanGrayMax: 220,
  overExposeRatioMax: 0.05,
  underExposeRatioMax: 0.05,
  overThresh: 250,
  underThresh: 10,
  unreadableRatio: 0.35,
  limitedRatio: 0.15
}

const DEFAULT_STATION: StationConfig = {
  stationCode: '31010501',
  stationName: '检测站',
  lineName: '',
  clockSkewWarnSec: 5
}

const previewSvg = `data:image/svg+xml;charset=UTF-8,${encodeURIComponent(`
<svg xmlns="http://www.w3.org/2000/svg" width="640" height="400" viewBox="0 0 640 400">
  <rect width="640" height="400" fill="#1a1a2e"/>
  <rect x="0" y="300" width="640" height="100" fill="#2d2d44"/>
  <rect x="200" y="180" width="80" height="120" rx="8" fill="#4a4a6a"/>
  <rect x="280" y="200" width="100" height="100" rx="8" fill="#5a5a7a"/>
  <text x="320" y="50" font-family="Arial" font-size="18" fill="#888" text-anchor="middle">示例画面</text>
</svg>
`)}`

const config = reactive<StreamInferConfig>(JSON.parse(JSON.stringify(DEFAULT_CONFIG)))
const quality = reactive<QualityConfig>(JSON.parse(JSON.stringify(DEFAULT_QUALITY)))
const qualityDefaults = reactive<QualityConfig>(JSON.parse(JSON.stringify(DEFAULT_QUALITY)))
const station = reactive<StationConfig>(JSON.parse(JSON.stringify(DEFAULT_STATION)))
const stationDefaults = reactive<StationConfig>(JSON.parse(JSON.stringify(DEFAULT_STATION)))
const nvrList = ref<NvrItem[]>([])
const modelLoaded = ref(false)
const testingModel = ref(false)
const saving = ref(false)
const loadTime = ref<number | null>(null)
const previewCanvasRef = ref<HTMLCanvasElement | null>(null)
const fileInputRef = ref<HTMLInputElement | null>(null)

let renderTimer: ReturnType<typeof setTimeout> | null = null

function nvrLabel(item: NvrItem): string {
  const ch = item.channel ?? 1
  const stream = item.streamType === 'sub' ? '子码流' : '主码流'
  return `${item.ip || '未知'}:${item.port || 554} / 通道${ch} / ${stream}`
}

const defaultNvrSummary = computed(() => {
  if (!nvrList.value.length) return '未配置'
  const id = config.defaultNvrId
  const found = id != null
    ? nvrList.value.find(n => n.id === id)
    : nvrList.value[0]
  return found ? nvrLabel(found) : '未选择'
})

function onConfigChange() {
  if (renderTimer) clearTimeout(renderTimer)
  renderTimer = setTimeout(() => {
    renderPreview()
  }, 100)
}

function onModelFileInputChange() {
  modelLoaded.value = false
  loadTime.value = null
  onConfigChange()
}

function triggerFileSelect() {
  fileInputRef.value?.click()
}

function handleFileChange(event: Event) {
  const target = event.target as HTMLInputElement
  const file = target.files?.[0]
  if (!file) return

  const lower = file.name.toLowerCase()
  const okRk = lower.endsWith('.rknn')
  const okGpu = lower.endsWith('.pt') || lower.endsWith('.onnx') || lower.endsWith('.engine')
  if (isRk.value ? !okRk : !okGpu) {
    ElMessage.error(`请选择 ${modelAcceptHint.value}`)
    target.value = ''
    return
  }

  config.modelFile = file.name
  modelLoaded.value = false
  loadTime.value = null
  ElMessage.info(`已选择模型文件：${file.name}`)
  onConfigChange()
  target.value = ''
}

function clearModelFile() {
  config.modelFile = ''
  modelLoaded.value = false
  loadTime.value = null
  ElMessage.info('已清空模型文件')
  onConfigChange()
}

async function handleTestLoad() {
  testingModel.value = true
  const startTime = Date.now()
  try {
    const result = await testLoadModel(config.modelFile || DEFAULT_CONFIG.modelFile)
    if (result.status === 'ok') {
      modelLoaded.value = true
      loadTime.value = (Date.now() - startTime) / 1000
      ElMessage.success('模型加载成功')
      await nextTick()
      renderPreview()
    } else {
      ElMessage.error(result.message || '模型加载失败')
    }
  } catch {
    ElMessage.error('模型加载失败')
  } finally {
    testingModel.value = false
  }
}

async function handleSaveConfig() {
  saving.value = true
  try {
    let defaultNvrId = config.defaultNvrId
    if (nvrList.value.length === 1) {
      defaultNvrId = nvrList.value[0].id
      config.defaultNvrId = defaultNvrId
    }

    const backendConfig = {
      model_file: config.modelFile,
      confidence: config.confidence,
      nms_thresh: config.nmsThresh,
      input_size: config.inputSize,
      fps: config.fps,
      stream_fps: config.streamFps,
      default_nvr_id: defaultNvrId,
      draw_config: {
        box_color: config.drawConfig.boxColor,
        label_name: config.drawConfig.labelName,
        label_text_color: config.drawConfig.labelTextColor,
        label_bg_color: config.drawConfig.labelBgColor,
        box_line_width: config.drawConfig.boxLineWidth
      }
    }
    const qualityPayload = {
      enabled: quality.enabled,
      sample_every_n: quality.sampleEveryN,
      mean_gray_min: quality.meanGrayMin,
      mean_gray_max: quality.meanGrayMax,
      over_expose_ratio_max: quality.overExposeRatioMax,
      under_expose_ratio_max: quality.underExposeRatioMax,
      over_thresh: quality.overThresh,
      under_thresh: quality.underThresh,
      unreadable_ratio: quality.unreadableRatio,
      limited_ratio: quality.limitedRatio
    }
    const stationPayload = {
      stationCode: station.stationCode,
      stationName: station.stationName,
      lineName: station.lineName,
      clockSkewWarnSec: station.clockSkewWarnSec
    }

    const [yoloRes, qualityRes, stationRes] = await Promise.all([
      saveYoloConfig(backendConfig, currentLine.value),
      saveQualityConfig(qualityPayload),
      saveStationConfig(stationPayload)
    ])

    const okYolo = yoloRes.status === 'ok'
    const okQuality = qualityRes.status === 'ok'
    const okStation = stationRes.status === 'ok'
    if (okYolo && okQuality && okStation) {
      ElMessage.success('推理/画质/站点配置已保存（画质下次检测生效）')
    } else if (okYolo || okQuality || okStation) {
      const failed: string[] = []
      if (!okYolo) failed.push('推理')
      if (!okQuality) failed.push('画质')
      if (!okStation) failed.push('站点')
      ElMessage.warning(`${failed.join('/')}保存失败，其余已写入`)
    } else {
      ElMessage.error('配置保存失败')
    }
  } catch {
    ElMessage.error('配置保存失败')
  } finally {
    saving.value = false
  }
}

function applyQualityFromApi(src: any) {
  if (!src || typeof src !== 'object') return
  if (src.enabled !== undefined) quality.enabled = !!src.enabled
  if (src.sample_every_n !== undefined) quality.sampleEveryN = Number(src.sample_every_n)
  if (src.mean_gray_min !== undefined) quality.meanGrayMin = Number(src.mean_gray_min)
  if (src.mean_gray_max !== undefined) quality.meanGrayMax = Number(src.mean_gray_max)
  if (src.over_expose_ratio_max !== undefined) {
    quality.overExposeRatioMax = Number(src.over_expose_ratio_max)
  }
  if (src.under_expose_ratio_max !== undefined) {
    quality.underExposeRatioMax = Number(src.under_expose_ratio_max)
  }
  if (src.over_thresh !== undefined) quality.overThresh = Number(src.over_thresh)
  if (src.under_thresh !== undefined) quality.underThresh = Number(src.under_thresh)
  if (src.unreadable_ratio !== undefined) quality.unreadableRatio = Number(src.unreadable_ratio)
  if (src.limited_ratio !== undefined) quality.limitedRatio = Number(src.limited_ratio)
}

function handleResetDefault() {
  ElMessageBox.confirm(
    '确定要恢复默认配置吗？当前的修改将会丢失（含画质/站点）。',
    '恢复默认确认',
    {
      confirmButtonText: '确定恢复',
      cancelButtonText: '取消',
      type: 'warning'
    }
  ).then(() => {
    Object.assign(config, JSON.parse(JSON.stringify(DEFAULT_CONFIG)))
    Object.assign(quality, JSON.parse(JSON.stringify(qualityDefaults)))
    Object.assign(station, JSON.parse(JSON.stringify(stationDefaults)))
    if (nvrList.value.length === 1) {
      config.defaultNvrId = nvrList.value[0].id
    }
    modelLoaded.value = false
    loadTime.value = null
    renderPreview()
    ElMessage.success('已恢复默认配置（需点「保存配置」才会写回后端）')
  }).catch(() => {})
}

function renderPreview() {
  nextTick(() => {
    const canvas = previewCanvasRef.value
    if (!canvas) return
    const parent = canvas.parentElement
    if (!parent) return

    const width = parent.clientWidth
    const height = parent.clientHeight
    canvas.width = width
    canvas.height = height

    const ctx = canvas.getContext('2d')
    if (!ctx) return
    ctx.clearRect(0, 0, width, height)
    if (!modelLoaded.value && loadTime.value === null) return

    const boxW = width * 0.3
    const boxH = height * 0.22
    const boxX = width * 0.35
    const boxY = height * 0.35

    ctx.strokeStyle = config.drawConfig.boxColor
    ctx.lineWidth = config.drawConfig.boxLineWidth
    ctx.strokeRect(boxX, boxY, boxW, boxH)

    const rawName = config.drawConfig.labelName || '黑烟'
    const displayName = ['black_smoke', 'smoke'].includes(String(rawName).toLowerCase())
      ? '黑烟'
      : rawName
    const labelText = `${displayName}（${config.confidence.toFixed(2)}）`
    ctx.font = '13px Arial'
    const textMetrics = ctx.measureText(labelText)
    const labelPadding = 6
    const labelHeight = 20
    const labelWidth = textMetrics.width + labelPadding * 2

    ctx.fillStyle = config.drawConfig.labelBgColor
    ctx.fillRect(boxX, boxY - labelHeight, labelWidth, labelHeight)
    ctx.fillStyle = config.drawConfig.labelTextColor
    ctx.textBaseline = 'middle'
    ctx.fillText(labelText, boxX + labelPadding, boxY - labelHeight / 2)
  })
}

async function loadNvrList() {
  const res = await getNvrConfigList(currentLine.value)
  nvrList.value = (res.list || []).map((item: any) => ({
    id: item.id,
    ip: item.ip,
    port: item.port,
    channel: item.channel,
    streamType: item.streamType || item.stream_type,
    account: item.account
  }))
  if (nvrList.value.length === 1 && config.defaultNvrId == null) {
    config.defaultNvrId = nvrList.value[0].id
  }
}

async function loadLineYoloConfig() {
  await loadNvrList()
  try {
    const res = await getYoloConfig(currentLine.value)
    if (res && res.data) {
      const saved = res.data
      if (Array.isArray(saved.available_models)) {
        availableModels.value = saved.available_models.map((x: any) => String(x))
      } else {
        availableModels.value = []
      }
      if (saved.model_file) config.modelFile = saved.model_file
      if (saved.confidence !== undefined) config.confidence = saved.confidence
      if (saved.nms_thresh !== undefined) config.nmsThresh = saved.nms_thresh
      if (saved.input_size !== undefined) config.inputSize = saved.input_size
      if (saved.fps !== undefined) config.fps = saved.fps
      if (saved.stream_fps !== undefined) config.streamFps = saved.stream_fps
      if (saved.default_nvr_id !== undefined && saved.default_nvr_id !== null) {
        config.defaultNvrId = saved.default_nvr_id
      } else {
        config.defaultNvrId = null
      }
      if (saved.default_plate_nvr_id !== undefined) {
        // 保留字段兼容
      }
      if (saved.draw_config) {
        Object.assign(config.drawConfig, {
          boxColor: saved.draw_config.box_color || config.drawConfig.boxColor,
          labelName: saved.draw_config.label_name || config.drawConfig.labelName,
          labelTextColor: saved.draw_config.label_text_color || config.drawConfig.labelTextColor,
          labelBgColor: saved.draw_config.label_bg_color || config.drawConfig.labelBgColor,
          boxLineWidth: saved.draw_config.box_line_width || config.drawConfig.boxLineWidth
        })
      }
      // 当前模型不在列表中时补进下拉，避免空白
      if (config.modelFile && !availableModels.value.includes(config.modelFile)) {
        availableModels.value = [config.modelFile, ...availableModels.value]
      }
    }
  } catch {
    // 使用默认
  }

  try {
    const qRes = await getQualityConfig()
    if (qRes?.defaults) applyQualityFromApiTo(qualityDefaults, qRes.defaults)
    if (qRes?.data) applyQualityFromApi(qRes.data)
    else if (qRes?.defaults) applyQualityFromApi(qRes.defaults)
  } catch {
    // 使用 DEFAULT_QUALITY
  }

  try {
    const sRes = await getStationConfig()
    if (sRes?.defaults) applyStationFromApiTo(stationDefaults, sRes.defaults)
    if (sRes?.data) applyStationFromApi(sRes.data)
    else if (sRes?.defaults) applyStationFromApi(sRes.defaults)
  } catch {
    // 使用 DEFAULT_STATION
  }

  if (nvrList.value.length === 1 && config.defaultNvrId == null) {
    config.defaultNvrId = nvrList.value[0].id
  }

  onConfigChange()
  await nextTick()
  renderPreview()
}

onMounted(async () => {
  try {
    await refreshPlatform()
  } catch {
    /* ignore */
  }
  await loadLineYoloConfig()
})

watch(currentLine, async () => {
  await loadLineYoloConfig()
})

function applyQualityFromApiTo(target: QualityConfig, src: any) {
  if (!src || typeof src !== 'object') return
  if (src.enabled !== undefined) target.enabled = !!src.enabled
  if (src.sample_every_n !== undefined) target.sampleEveryN = Number(src.sample_every_n)
  if (src.mean_gray_min !== undefined) target.meanGrayMin = Number(src.mean_gray_min)
  if (src.mean_gray_max !== undefined) target.meanGrayMax = Number(src.mean_gray_max)
  if (src.over_expose_ratio_max !== undefined) {
    target.overExposeRatioMax = Number(src.over_expose_ratio_max)
  }
  if (src.under_expose_ratio_max !== undefined) {
    target.underExposeRatioMax = Number(src.under_expose_ratio_max)
  }
  if (src.over_thresh !== undefined) target.overThresh = Number(src.over_thresh)
  if (src.under_thresh !== undefined) target.underThresh = Number(src.under_thresh)
  if (src.unreadable_ratio !== undefined) target.unreadableRatio = Number(src.unreadable_ratio)
  if (src.limited_ratio !== undefined) target.limitedRatio = Number(src.limited_ratio)
}

function applyStationFromApi(src: any) {
  applyStationFromApiTo(station, src)
}

function applyStationFromApiTo(target: StationConfig, src: any) {
  if (!src || typeof src !== 'object') return
  if (src.stationCode !== undefined) target.stationCode = String(src.stationCode || '')
  if (src.stationName !== undefined) target.stationName = String(src.stationName || '')
  if (src.lineName !== undefined) target.lineName = String(src.lineName || '')
  if (src.clockSkewWarnSec !== undefined) {
    const n = Number(src.clockSkewWarnSec)
    target.clockSkewWarnSec = Number.isFinite(n) ? Math.max(1, Math.round(n)) : 5
  }
}

watch(() => config, () => onConfigChange(), { deep: true })
</script>

<style scoped>
.yolo-config-page {
  padding: 4px;
  height: calc(100vh - 100px);
  overflow: hidden;
  display: flex;
  flex-direction: column;
  font-size: 15px;
  color: #303133;
}

.yolo-config-page :deep(.el-button) {
  font-size: 14px;
}

.yolo-config-page :deep(.el-input__inner),
.yolo-config-page :deep(.el-select .el-select__wrapper),
.yolo-config-page :deep(.el-checkbox__label),
.yolo-config-page :deep(.el-radio__label),
.yolo-config-page :deep(.el-tag),
.yolo-config-page :deep(.el-form-item__label),
.yolo-config-page :deep(.el-slider),
.yolo-config-page :deep(.el-switch__label),
.yolo-config-page :deep(.el-alert__title),
.yolo-config-page :deep(.el-input-number) {
  font-size: 14px;
}

.main-content {
  margin: 0 !important;
  flex: 1;
  overflow: hidden;
  height: 100%;
}

.main-content > .el-col {
  height: 100%;
}

.left-col {
  display: flex;
  flex-direction: column;
  gap: 12px;
  overflow-y: auto;
  overflow-x: hidden;
  padding-right: 4px;
}

.section-card {
  display: flex;
  flex-direction: column;
  min-height: 0;
  flex: 0 0 auto;
}

.stream-card {
  flex: 0 0 auto;
}

.infer-card {
  flex: 0 0 auto;
}

.quality-card {
  flex: 0 0 auto;
}

.station-card {
  flex: 0 0 auto;
}

.section-card :deep(.el-card__body) {
  overflow-y: visible;
  padding: 16px;
}

.infer-card :deep(.el-card__body) {
  flex: none;
}

.preview-card {
  height: 100%;
  display: flex;
  flex-direction: column;
}

.preview-card :deep(.el-card__body) {
  flex: 1;
  overflow-y: auto;
  padding: 16px;
}

.card-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 16px;
  font-weight: 600;
}

.model-file-row {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
}

.model-file-row .el-select {
  flex: 1;
  min-width: 0;
}

.model-file-row .el-input {
  flex: 1;
}

.form-tip {
  font-size: 14px;
  color: #909399;
  line-height: 1.4;
  margin-top: 4px;
}

.slider-wrapper {
  width: 100%;
  padding-right: 12px;
}

.draw-config-row {
  width: 100%;
}

.draw-config-item {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
}

.draw-label {
  font-size: 14px;
  color: #606266;
  white-space: nowrap;
  min-width: 80px;
}

.action-buttons {
  display: flex;
  gap: 10px;
  flex-wrap: wrap;
}

.preview-container {
  position: relative;
  width: 100%;
  height: 220px;
  background: #1a1a2e;
  border-radius: 4px;
  overflow: hidden;
}

.preview-image {
  position: absolute;
  top: 0;
  left: 0;
  width: 100%;
  height: 100%;
}

.preview-canvas {
  position: absolute;
  top: 0;
  left: 0;
  width: 100%;
  height: 100%;
  pointer-events: none;
}

.model-status {
  margin-top: 12px;
}
</style>

