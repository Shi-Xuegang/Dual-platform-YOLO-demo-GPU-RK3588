<template>
  <el-dialog
    :model-value="modelValue"
    title="上报详情"
    width="94vw"
    top="3vh"
    :close-on-click-modal="false"
    class="report-detail-dialog-shared"
    align-center
    destroy-on-close
    @update:model-value="emit('update:modelValue', $event)"
  >
    <div v-if="detail" v-loading="loading" class="detail-dialog">
      <!-- 双路通道切换（仅摄像头多路；视频无此块） -->
      <div v-if="channels.length > 1" class="channel-switch-hero">
        <div class="event-switch-title">
          通道切换
          <span class="event-switch-hint">
            同线双路摄像头共 {{ channels.length }} 路；切换后查看该路事件与证据（推送仍只取林格曼更高一路）
          </span>
        </div>
        <el-radio-group
          v-model="activeChannelReportId"
          size="default"
          class="event-switch-group"
          @change="onSwitchChannel"
        >
          <el-radio-button
            v-for="ch in channels"
            :key="ch.reportId || ch.channelIndex"
            :value="ch.reportId"
          >
            {{ ch.channelLabel || `通道${ch.channelIndex}` }}
            · {{ formatRingelmannLevel(ch.ringelmannLevel) }}级
            <em v-if="ch.isPrimary" class="primary-em">主推</em>
          </el-radio-button>
        </el-radio-group>
      </div>

      <!-- 事件段切换 -->
      <div v-if="siblingEvents.length > 1" class="event-switch-hero">
        <div class="event-switch-title">
          事件段切换
          <span class="event-switch-hint">
            当前通道共 {{ siblingEvents.length }} 段；点击切换下方视频与证据
          </span>
        </div>
        <el-radio-group
          v-model="activeEventId"
          size="default"
          class="event-switch-group"
          @change="onSwitchEvent"
        >
          <el-radio-button
            v-for="ev in siblingEvents"
            :key="ev.id"
            :value="ev.id"
          >
            第{{ ev.eventIndex || '-' }}段 · {{ formatRingelmannLevel(ev.ringelmannLevel) }}级
          </el-radio-button>
        </el-radio-group>
      </div>

      <!-- 摘要信息 -->
      <div class="summary-panel">
        <div class="summary-cell">
          <span class="summary-label">车牌号</span>
          <span class="summary-value">{{ detail.vlpn || detail.reportData?.VLPN || '（空）' }}</span>
        </div>
        <div class="summary-cell">
          <span class="summary-label">检测时间</span>
          <span class="summary-value">{{ detail.detectTime || detail.reportData?.CheckTime || '-' }}</span>
        </div>
        <div class="summary-cell">
          <span class="summary-label">检测方式</span>
          <span class="summary-value">{{ detail.detectMethod === 'video' ? '视频测试' : '摄像头检测' }}</span>
        </div>
        <div v-if="detail.detectMethod === 'camera' && (detail.channelLabel || detail.smokeChannel || channels.length)" class="summary-cell">
          <span class="summary-label">通道</span>
          <span class="summary-value">
            {{ detail.channelLabel || (detail.smokeChannel ? `通道${detail.smokeChannel}` : (channels.length > 1 ? '双路' : '1')) }}
          </span>
        </div>
        <div class="summary-cell">
          <span class="summary-label">林格曼等级</span>
          <el-tag :color="getRingelmannColor(detail.ringelmannLevel)" effect="dark" class="level-tag">
            {{ formatRingelmannLevel(detail.ringelmannLevel) }} 级
          </el-tag>
        </div>
        <div class="summary-cell">
          <span class="summary-label">可判读</span>
          <el-tag :type="getReadabilityTagType(detail.readabilityStatus)" effect="plain">
            {{ detail.readabilityLabel || readabilityText(detail.readabilityStatus) }}
          </el-tag>
        </div>
        <div class="summary-cell">
          <span class="summary-label">复核状态</span>
          <el-tag :type="reviewTagType" effect="light">{{ reviewStatusText }}</el-tag>
        </div>
        <div v-if="detail.eventIndex" class="summary-cell">
          <span class="summary-label">事件序号</span>
          <span class="summary-value">
            第 {{ detail.eventIndex }} / {{ detail.eventCount || siblingEvents.length || 1 }} 段
          </span>
        </div>
        <div v-if="hasEventWindow" class="summary-cell summary-cell-wide">
          <span class="summary-label">事件时段</span>
          <span class="summary-value">
            {{ formatSec(detail.eventStartSec) }} ~ {{ formatSec(detail.eventEndSec) }}
            <em class="peak-em">峰值 {{ formatSec(detail.eventPeakSec) }}</em>
          </span>
        </div>
      </div>

      <el-alert
        v-if="detail.readabilityStatus === 'unreadable'"
        class="mt16"
        type="error"
        :closable="false"
        show-icon
        :title="UNREADABLE_NOTICE"
      />

      <!-- 视频 + 证据帧成组对照 -->
      <div v-if="mediaGroups.length > 0" class="media-section">
        <div class="section-head">
          <div class="section-title">
            检测视频与证据帧
            <span class="section-hint">
              {{ mediaGroups.length }} 组 · 左侧短片 / 右侧证据（非整场原片）
            </span>
          </div>
        </div>

        <div
          v-for="(group, gIdx) in mediaGroups"
          :key="group.id"
          class="media-group"
        >
          <div class="group-bar">
            <span class="group-index">第 {{ gIdx + 1 }} 组</span>
            <span class="group-badge" :class="group.kindClass">{{ group.kindLabel }}</span>
            <span v-if="group.timeLabel" class="group-time">{{ group.timeLabel }}</span>
            <el-tag
              v-if="group.level != null"
              :color="getRingelmannColor(group.level)"
              effect="dark"
              size="small"
              class="level-tag"
            >
              {{ formatRingelmannLevel(group.level) }} 级
            </el-tag>
            <span v-if="group.name" class="group-name">{{ group.name }}</span>
          </div>

          <div class="group-body" :class="{ 'single-col': !group.evidenceUrl }">
            <div class="pane pane-video">
              <div class="pane-label">
                <span class="pane-dot video-dot" />
                检测视频
              </div>
              <div class="pane-media">
                <video
                  v-if="group.videoUrl"
                  :src="group.videoUrl"
                  controls
                  preload="metadata"
                  class="detail-video"
                />
                <div v-else class="pane-empty">无短片</div>
              </div>
            </div>

            <div v-if="group.evidenceUrl" class="pane pane-evidence">
              <div class="pane-label">
                <span class="pane-dot evidence-dot" />
                证据帧
                <span v-if="group.confidence != null" class="pane-meta">
                  置信度 {{ Number(group.confidence).toFixed(2) }}
                </span>
              </div>
              <div class="pane-media">
                <el-image
                  :src="group.evidenceUrl"
                  :preview-src-list="evidencePreviewList"
                  :initial-index="group.evidencePreviewIndex"
                  fit="contain"
                  class="detail-evidence-img"
                  preview-teleported
                />
              </div>
            </div>
          </div>
        </div>
      </div>

      <!-- 多余检测图片 -->
      <div v-if="extraSmokeClips.length > 0" class="mt16">
        <div class="section-title">
          更多检测图片
          <span class="section-hint">
            时间窗抽检 {{ extraSmokeClips.length }} 张（约 0.5s/张，软顶可配）
          </span>
        </div>
        <div class="detail-gallery">
          <el-image
            v-for="(clip, idx) in extraSmokeClips"
            :key="clip.id || `sm-${idx}`"
            :src="clip.imageUrl"
            :preview-src-list="smokePreviewList"
            :initial-index="idx"
            fit="cover"
            class="detail-image"
            preview-teleported
          />
        </div>
      </div>

      <div
        v-if="mediaGroups.length === 0 && extraSmokeClips.length === 0"
        class="mt16 no-image"
      >
        暂无检测媒体（可能结果目录已清理）
      </div>
    </div>

    <template #footer>
      <el-button @click="emit('update:modelValue', false)">关闭</el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { formatRingelmannLevel, getRingelmannColor } from '@/utils/black-smoke/format'
import {
  UNREADABLE_NOTICE,
  readabilityText,
  getReadabilityTagType
} from '@/utils/black-smoke/readability'
import { getReportDetailNormalized } from '@/api/black-smoke/report-review'

type MediaGroup = {
  id: string
  videoUrl: string
  evidenceUrl: string
  evidencePreviewIndex: number
  kindLabel: string
  kindClass: string
  timeLabel: string
  level: number | null
  name: string
  confidence: number | null
}

const props = defineProps<{
  modelValue: boolean
  /** 初始详情（打开时）；切换事件段后会重新拉取 */
  record?: any | null
}>()

const emit = defineEmits<{
  (e: 'update:modelValue', v: boolean): void
}>()

const loading = ref(false)
const detail = ref<any | null>(null)
const activeEventId = ref<number | null>(null)
const activeChannelReportId = ref<number | null>(null)
/** 打开弹窗时缓存同受理各通道，切换通道后仍可切换回来 */
const channelsCache = ref<any[]>([])

const channels = computed(() => {
  const fromDetail = detail.value?.channels
  if (Array.isArray(fromDetail) && fromDetail.length > 1) return fromDetail
  if (channelsCache.value.length > 1) return channelsCache.value
  if (Array.isArray(fromDetail) && fromDetail.length) return fromDetail
  const fromProp = props.record?.channels
  return Array.isArray(fromProp) ? fromProp : []
})

const siblingEvents = computed(() => {
  const list = detail.value?.siblingEvents || props.record?.siblingEvents || []
  return Array.isArray(list) ? list : []
})

const hasEventWindow = computed(() => {
  const d = detail.value
  if (!d) return false
  return d.eventStartSec != null || d.eventEndSec != null || d.eventPeakSec != null
})

const evidenceClips = computed(() => detail.value?.evidenceClips || [])
const smokeClips = computed(() => detail.value?.smokeClips || [])
const videoClips = computed(() => {
  const d = detail.value
  if (!d) return []
  const clips = Array.isArray(d.eventClips) ? d.eventClips.filter((c: any) => c?.url) : []
  if (clips.length) return clips
  if (d.clipUrl) return [{ id: 'clip_primary', url: d.clipUrl, name: '黑烟典型片段' }]
  return []
})

/** 短片与证据帧按序左右配对；证据不足时用检测图片补右侧 */
const mediaGroups = computed((): MediaGroup[] => {
  const videos = videoClips.value
  const evidences = evidenceClips.value
  const smokes = smokeClips.value
  const d = detail.value
  const groups: MediaGroup[] = []

  const n = videos.length > 0 ? videos.length : Math.min(evidences.length, 3)
  for (let i = 0; i < n; i++) {
    const v = videos[i]
    let ev = evidences[i]
    let evidencePreviewIndex = i
    if (!ev?.imageUrl && smokes[i]?.imageUrl) {
      ev = smokes[i]
      evidencePreviewIndex = evidences.length + i
    }
    const isPeak = i === 0
    const start = Number(d?.eventStartSec)
    const end = Number(d?.eventEndSec)
    const peak = Number(d?.eventPeakSec)
    let timeLabel = ''
    if (Number.isFinite(start) && Number.isFinite(end) && videos.length <= 1) {
      timeLabel = `${start.toFixed(1)}秒 ~ ${end.toFixed(1)}秒`
      if (Number.isFinite(peak)) timeLabel += ` · 峰值 ${peak.toFixed(1)}s`
    } else if (v?.name) {
      timeLabel = String(v.name).replace(/\.[^.]+$/, '')
    }
    const levelRaw = Number(ev?.ringelmannLevel ?? d?.ringelmannLevel)
    groups.push({
      id: String(v?.id || ev?.id || `g-${i}`),
      videoUrl: v?.url || '',
      evidenceUrl: ev?.imageUrl || '',
      evidencePreviewIndex: Math.max(0, evidencePreviewIndex),
      kindLabel: isPeak ? '峰值片段' : '证据片段',
      kindClass: isPeak ? 'kind-peak' : 'kind-evidence',
      timeLabel,
      level: Number.isFinite(levelRaw) ? levelRaw : null,
      name: v?.name || '',
      confidence:
        ev?.confidence != null && Number.isFinite(Number(ev.confidence))
          ? Number(ev.confidence)
          : null
    })
  }
  return groups
})

const evidencePreviewList = computed(() => [
  ...evidenceClips.value.map((c: any) => c.imageUrl).filter(Boolean),
  ...smokeClips.value.map((c: any) => c.imageUrl).filter(Boolean)
])

const smokePreviewList = computed(() =>
  smokeClips.value.map((c: any) => c.imageUrl).filter(Boolean)
)

/** 未被右侧证据占用的检测图片（避免与成组对照重复） */
const extraSmokeClips = computed(() => {
  const usedAsEvidence = Math.max(
    0,
    mediaGroups.value.length - evidenceClips.value.length
  )
  return smokeClips.value.slice(usedAsEvidence)
})

const reviewStatusText = computed(() => {
  const s = detail.value?.reviewStatus
  if (s === 'correct') return '正确'
  if (s === 'incorrect') return '错误'
  return '待复核'
})
const reviewTagType = computed(() => {
  const s = detail.value?.reviewStatus
  if (s === 'correct') return 'success'
  if (s === 'incorrect') return 'danger'
  return 'info'
})

function formatSec(v: any) {
  const n = Number(v)
  if (!Number.isFinite(n)) return '-'
  return `${n.toFixed(1)}s`
}

function syncActiveChannel(reportId: number, chs: any[]) {
  const list = chs.length ? chs : channelsCache.value
  const hit = list.find(
    (c: any) =>
      Number(c?.reportId) === reportId ||
      (Array.isArray(c?.siblingIds) && c.siblingIds.map(Number).includes(reportId))
  )
  if (hit?.reportId != null) {
    activeChannelReportId.value = Number(hit.reportId)
  } else if (!activeChannelReportId.value) {
    activeChannelReportId.value = reportId
  }
}

async function loadDetail(id: number) {
  loading.value = true
  try {
    const res = await getReportDetailNormalized(id)
    if (res?.status === 'ok' && res.data) {
      detail.value = res.data
      activeEventId.value = Number(res.data.id)
      const chs = Array.isArray(res.data.channels) ? res.data.channels : []
      if (chs.length > 1) {
        channelsCache.value = chs
      }
      syncActiveChannel(Number(res.data.id), chs.length > 1 ? chs : channelsCache.value)
    } else {
      ElMessage.error(res?.message || '获取详情失败')
    }
  } catch (e: any) {
    ElMessage.error(e?.message || '获取详情失败')
  } finally {
    loading.value = false
  }
}

async function onSwitchEvent(id: number | string) {
  const rid = Number(id)
  if (!rid || rid === detail.value?.id) return
  await loadDetail(rid)
}

async function onSwitchChannel(id: number | string) {
  const rid = Number(id)
  if (!rid) return
  if (rid === activeChannelReportId.value && rid === detail.value?.id) return
  activeChannelReportId.value = rid
  await loadDetail(rid)
}

watch(
  () => [props.modelValue, props.record] as const,
  async ([visible, record]) => {
    if (!visible) {
      channelsCache.value = []
      return
    }
    if (record?.id != null) {
      detail.value = record
      activeEventId.value = Number(record.id)
      activeChannelReportId.value = Number(record.id)
      const chs = Array.isArray(record.channels) ? record.channels : []
      channelsCache.value = chs.length > 1 ? chs : []
      await loadDetail(Number(record.id))
    }
  },
  { immediate: true }
)
</script>

<style scoped>
.detail-dialog {
  max-height: calc(92vh - 120px);
  overflow-y: auto;
  padding: 0 4px 8px 0;
}

.channel-switch-hero,
.event-switch-hero {
  margin-bottom: 14px;
  padding: 12px 16px;
  border: 1px solid #b3d8ff;
  border-radius: 10px;
  background: linear-gradient(180deg, #f0f7ff 0%, #e8f3ff 100%);
}
.channel-switch-hero {
  border-color: #f5dab1;
  background: linear-gradient(180deg, #fff8f0 0%, #fff3e6 100%);
}
.primary-em {
  margin-left: 4px;
  font-style: normal;
  font-size: 12px;
  color: #e6a23c;
}
.event-switch-title {
  font-size: 15px;
  font-weight: 700;
  color: #303133;
  margin-bottom: 10px;
}
.event-switch-hint {
  margin-left: 8px;
  font-size: 12px;
  font-weight: 400;
  color: #606266;
}
.event-switch-group :deep(.el-radio-button__inner) {
  min-width: 110px;
  font-size: 14px;
  padding: 10px 14px;
}

.summary-panel {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 1px;
  background: #e4e7ed;
  border: 1px solid #e4e7ed;
  border-radius: 10px;
  overflow: hidden;
}
.summary-cell {
  display: flex;
  align-items: center;
  gap: 10px;
  min-height: 44px;
  padding: 10px 14px;
  background: #fff;
}
.summary-cell-wide {
  grid-column: span 2;
}
.summary-label {
  flex: 0 0 auto;
  min-width: 72px;
  font-size: 12px;
  color: #909399;
  background: #f5f7fa;
  border-radius: 4px;
  padding: 3px 8px;
}
.summary-value {
  font-size: 14px;
  color: #303133;
  font-weight: 500;
  word-break: break-all;
}
.peak-em {
  margin-left: 6px;
  font-style: normal;
  color: #e6a23c;
  font-weight: 600;
}
.level-tag {
  border: none;
  color: #fff !important;
}

.mt16 {
  margin-top: 16px;
}

.media-section {
  margin-top: 18px;
}
.section-head {
  margin-bottom: 12px;
}
.section-title {
  font-size: 15px;
  font-weight: 700;
  color: #303133;
}
.section-hint {
  margin-left: 8px;
  font-size: 12px;
  font-weight: 400;
  color: #909399;
}

.media-group {
  margin-bottom: 14px;
  border: 1px solid #e4e7ed;
  border-radius: 12px;
  overflow: hidden;
  background: #fff;
  box-shadow: 0 1px 2px rgba(0, 0, 0, 0.04);
}
.group-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  padding: 10px 14px;
  background: linear-gradient(90deg, #f7f8fa 0%, #fafbfc 100%);
  border-bottom: 1px solid #ebeef5;
}
.group-index {
  font-size: 14px;
  font-weight: 700;
  color: #303133;
}
.group-badge {
  font-size: 12px;
  padding: 2px 10px;
  border-radius: 999px;
  line-height: 1.6;
}
.kind-peak {
  background: #fdf6ec;
  color: #e6a23c;
  border: 1px solid #f5dab1;
}
.kind-evidence {
  background: #f4f4f5;
  color: #606266;
  border: 1px solid #dcdfe6;
}
.group-time {
  font-size: 13px;
  color: #606266;
  font-variant-numeric: tabular-nums;
}
.group-name {
  margin-left: auto;
  font-size: 12px;
  color: #909399;
  max-width: 40%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.group-body {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 0;
  min-height: 280px;
}
.group-body.single-col {
  grid-template-columns: 1fr;
}
.pane {
  display: flex;
  flex-direction: column;
  min-width: 0;
  background: #0f1115;
}
.pane-evidence {
  border-left: 1px solid #2a2e36;
  background: #12151c;
}
.pane-label {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 12px;
  font-size: 12px;
  font-weight: 600;
  color: #d0d4dc;
  background: rgba(255, 255, 255, 0.04);
  border-bottom: 1px solid rgba(255, 255, 255, 0.06);
}
.pane-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
}
.video-dot {
  background: #409eff;
  box-shadow: 0 0 0 3px rgba(64, 158, 255, 0.25);
}
.evidence-dot {
  background: #f56c6c;
  box-shadow: 0 0 0 3px rgba(245, 108, 108, 0.22);
}
.pane-meta {
  margin-left: auto;
  font-weight: 400;
  color: #909399;
}
.pane-media {
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 260px;
  max-height: 42vh;
  padding: 8px;
}
.detail-video {
  width: 100%;
  height: 100%;
  max-height: 40vh;
  background: #000;
  border-radius: 6px;
  object-fit: contain;
}
.detail-evidence-img {
  width: 100%;
  height: 100%;
  max-height: 40vh;
  border-radius: 6px;
  background: #000;
}
.detail-evidence-img :deep(.el-image__inner) {
  max-height: 40vh;
  object-fit: contain;
}
.pane-empty {
  color: #6b7280;
  font-size: 13px;
}

.detail-gallery {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(140px, 1fr));
  gap: 10px;
}
.detail-image {
  width: 100%;
  height: 110px;
  border-radius: 6px;
  border: 1px solid #ebeef5;
}
.no-image {
  color: #909399;
  font-size: 13px;
  text-align: center;
  padding: 32px 0;
}

@media (max-width: 1100px) {
  .summary-panel {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .summary-cell-wide {
    grid-column: span 2;
  }
  .group-body {
    grid-template-columns: 1fr;
  }
  .pane-evidence {
    border-left: none;
    border-top: 1px solid #2a2e36;
  }
}
</style>

<style>
/* 弹窗尽量大：覆盖 Element Plus 默认宽度约束 */
.report-detail-dialog-shared.el-dialog {
  width: min(1480px, 94vw) !important;
  max-width: 94vw;
  margin-top: 3vh !important;
}
.report-detail-dialog-shared .el-dialog__body {
  padding: 12px 20px 8px;
}
.report-detail-dialog-shared .el-dialog__header {
  padding: 16px 20px 10px;
}
</style>
