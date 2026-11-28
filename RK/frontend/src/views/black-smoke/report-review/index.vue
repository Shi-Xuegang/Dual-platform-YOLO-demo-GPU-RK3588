<template>
  <div class="report-review-page">
    <!-- 1. 查询条件区域 -->
    <el-card shadow="hover" class="search-card">
      <el-form :inline="true" :model="searchForm" @submit.prevent>
        <el-form-item label="时间范围">
          <el-date-picker
            v-model="searchForm.dateRange"
            type="daterange"
            range-separator="至"
            start-placeholder="开始日期"
            end-placeholder="结束日期"
            :shortcuts="dateShortcuts"
            value-format="YYYY-MM-DD"
          />
        </el-form-item>
        <el-form-item label="车牌号">
          <el-input v-model="searchForm.vlpn" placeholder="请输入车牌号" clearable />
        </el-form-item>
        <el-form-item label="检测方式">
          <el-select
            v-model="searchForm.detectMethod"
            class="search-select"
            placeholder="全部"
            clearable
            teleported
          >
            <template #label>
              <span class="search-select-label">
                {{
                  searchForm.detectMethod === 'video'
                    ? '视频测试'
                    : searchForm.detectMethod === 'camera'
                      ? '摄像头检测'
                      : '全部'
                }}
              </span>
            </template>
            <el-option label="视频测试" value="video" />
            <el-option label="摄像头检测" value="camera" />
          </el-select>
        </el-form-item>
        <el-form-item label="检测线">
          <el-select
            v-model="searchForm.jcxbh"
            class="search-select"
            placeholder="全部"
            clearable
            teleported
          >
            <el-option label="01" value="01" />
            <el-option label="02" value="02" />
            <el-option label="03" value="03" />
          </el-select>
        </el-form-item>
        <el-form-item label="复核状态">
          <el-select
            v-model="searchForm.reviewStatus"
            class="search-select"
            placeholder="全部"
            clearable
            teleported
          >
            <template #label>
              <span class="search-select-label">
                {{
                  searchForm.reviewStatus === 'pending'
                    ? '待复核'
                    : searchForm.reviewStatus === 'correct'
                      ? '正确'
                      : searchForm.reviewStatus === 'incorrect'
                        ? '错误'
                        : '全部'
                }}
              </span>
            </template>
            <el-option label="待复核" value="pending" />
            <el-option label="正确" value="correct" />
            <el-option label="错误" value="incorrect" />
          </el-select>
        </el-form-item>
        <el-form-item label="车检推送">
          <el-select
            v-model="searchForm.pushStatus"
            class="search-select"
            placeholder="全部"
            clearable
            teleported
          >
            <el-option label="成功" value="success" />
            <el-option label="失败" value="failed" />
          </el-select>
        </el-form-item>
        <el-form-item>
          <el-button type="primary" :icon="Search" @click="handleSearch">查询</el-button>
          <el-button :icon="Refresh" @click="handleReset">重置</el-button>
          <el-button type="warning" plain :loading="retryingPushes" @click="handleRetryFailedPushes">
            重试失败推送
          </el-button>
        </el-form-item>
      </el-form>
    </el-card>

    <!-- 2. 上报记录列表 -->
    <el-card shadow="hover" class="table-card">
      <template #header>
        <div class="card-header">
          <div class="header-left">
            <span>上报记录列表</span>
            <el-tag type="info" size="small">共 {{ pagination.total }} 条</el-tag>
            <el-tag v-if="selectedReportIds.length > 0" type="warning" size="small">
              已选 {{ selectedReportIds.length }} 条
            </el-tag>
          </div>
          <div class="header-actions">
            <el-button size="small" @click="toggleSelectCurrentPage">
              {{ isCurrentPageAllSelected ? '取消全选' : '全选当前页' }}
            </el-button>
            <el-button
              type="danger"
              plain
              size="small"
              :disabled="selectedReportIds.length === 0"
              :loading="batchDeleting"
              @click="handleBatchDeleteReports"
            >
              删除所选
            </el-button>
          </div>
        </div>
      </template>

      <div class="table-scroll">
        <!--
          各数据列用固定 width，避免宽屏把列缝拉大；
          末尾 spacer 吸收剩余宽度，内容整体靠左紧凑，操作列仍贴右。
        -->
        <el-table
          ref="reportTableRef"
          :data="allRecords"
          border
          stripe
          size="default"
          v-loading="loading"
          class="report-table"
          row-key="id"
          table-layout="fixed"
          :row-class-name="reportRowClassName"
          @selection-change="handleReportSelectionChange"
        >
          <el-table-column
            type="selection"
            width="48"
            align="center"
            :selectable="(row: ReportRecord) => !isOpsLocked(row)"
          />
          <el-table-column
            label="序号"
            type="index"
            width="56"
            align="center"
            :index="(i: number) => (pagination.currentPage - 1) * pagination.pageSize + i + 1"
          />
          <el-table-column label="车牌号" min-width="168" show-overflow-tooltip>
            <template #default="{ row }">
              <span :class="['plate-text', { empty: !row.vlpn }]">{{ row.vlpn || '—' }}</span>
            </template>
          </el-table-column>
          <el-table-column label="线" width="52" align="center">
            <template #default="{ row }">
              {{ row.jcxbh || '—' }}
            </template>
          </el-table-column>
          <el-table-column label="通道" width="72" align="center" class-name="tag-cell">
            <template #default="{ row }">
              <span v-if="isOpsLocked(row)" class="muted-cell">—</span>
              <el-tag
                v-else-if="Number(row.channelCount || 0) > 1"
                type="warning"
                effect="plain"
                size="small"
                class="status-tag"
                title="双路摄像头已合并为一行，详情内可切换通道"
              >双路</el-tag>
              <span
                v-else-if="row.detectMethod === 'camera'"
                class="muted-cell"
              >{{ row.channelLabel || row.smokeChannel || '1' }}</span>
              <span v-else class="muted-cell">—</span>
            </template>
          </el-table-column>
          <el-table-column label="开始时间" width="156" show-overflow-tooltip>
            <template #default="{ row }">
              <span :class="{ 'muted-cell': !row.startTime }">{{ row.startTime || '—' }}</span>
            </template>
          </el-table-column>
          <el-table-column label="结束时间" width="156" show-overflow-tooltip>
            <template #default="{ row }">
              <span :class="{ 'muted-cell': !row.endTime }">{{ row.endTime || '—' }}</span>
            </template>
          </el-table-column>
          <el-table-column label="检测时间" width="156" show-overflow-tooltip>
            <template #default="{ row }">
              <span :class="['time-text', { 'muted-cell': !row.detectTime }]">{{ row.detectTime || '—' }}</span>
            </template>
          </el-table-column>
          <el-table-column label="方式" width="84" align="center" class-name="tag-cell">
            <template #default="{ row }">
              <el-tag
                :type="row.detectMethod === 'video' ? 'info' : 'warning'"
                effect="plain"
                size="small"
                class="status-tag"
              >
                {{ row.detectMethod === 'video' ? '视频' : '摄像头' }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="事件" width="64" align="center">
            <template #default="{ row }">
              <span class="muted-cell">
                {{ isOpsLocked(row) ? '—' : `${row.groupSize || row.eventCount || 1} 段` }}
              </span>
            </template>
          </el-table-column>
          <el-table-column label="林格曼" width="84" align="center" class-name="tag-cell">
            <template #default="{ row }">
              <span v-if="isOpsLocked(row)" class="muted-cell">—</span>
              <el-tag
                v-else
                :color="getRingelmannColor(row.ringelmannLevel)"
                effect="dark"
                size="small"
                class="status-tag ringelmann-tag"
              >
                {{ formatRingelmannLevel(row.ringelmannLevel) }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="可判读" width="100" align="center" class-name="tag-cell">
            <template #default="{ row }">
              <span v-if="isOpsLocked(row)" class="muted-cell">—</span>
              <el-tag
                v-else
                :type="getReadabilityTagType(row.readabilityStatus)"
                effect="plain"
                size="small"
                class="status-tag"
              >
                {{ row.readabilityLabel || readabilityText(row.readabilityStatus) }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="车检推送" width="100" align="center" class-name="tag-cell">
            <template #default="{ row }">
              <span v-if="isOpsLocked(row)" class="muted-cell">—</span>
              <el-tag
                v-else-if="row.pushStatus === 'success'"
                type="success"
                effect="light"
                size="small"
                class="status-tag"
              >已推送</el-tag>
              <el-tag
                v-else-if="row.pushStatus === 'failed'"
                type="danger"
                effect="light"
                size="small"
                class="status-tag"
                :title="row.pushMessage || ''"
              >失败</el-tag>
              <span v-else class="muted-cell">{{ row.slbh ? '未推送' : '无受理' }}</span>
            </template>
          </el-table-column>
          <el-table-column label="复核" width="100" align="center" class-name="tag-cell">
            <template #default="{ row }">
              <el-tag
                v-if="isOpsLocked(row)"
                type="info"
                effect="plain"
                size="small"
                class="status-tag"
              >检测中</el-tag>
              <el-tag
                v-else
                :type="getReviewTagType(row.reviewStatus)"
                effect="light"
                size="small"
                class="status-tag"
              >
                {{ getReviewStatusText(row.reviewStatus) }}
              </el-tag>
            </template>
          </el-table-column>
          <!-- 吸收宽屏剩余宽度，避免列与列之间被拉开 -->
          <el-table-column min-width="24" class-name="spacer-col" />
          <el-table-column label="操作" width="168" fixed="right" align="center" class-name="ops-col">
            <template #default="{ row }">
              <div class="ops-row" :class="{ 'ops-locked': isOpsLocked(row) }">
                <el-button
                  type="primary"
                  link
                  size="small"
                  :disabled="isOpsLocked(row)"
                  @click="openDetailDialog(row)"
                >
                  详情
                </el-button>
                <el-button
                  type="warning"
                  link
                  size="small"
                  :disabled="isOpsLocked(row) || row.reviewStatus !== 'pending'"
                  @click="openReviewDialog(row)"
                >
                  复核
                </el-button>
                <el-dropdown
                  trigger="click"
                  :disabled="isOpsLocked(row)"
                  @command="(cmd: string) => handleOpsCommand(cmd, row)"
                >
                  <el-button type="primary" link size="small" :disabled="isOpsLocked(row)">
                    更多<el-icon class="ops-more-icon"><ArrowDown /></el-icon>
                  </el-button>
                  <template #dropdown>
                    <el-dropdown-menu>
                      <el-dropdown-item command="repush" :disabled="!row.slbh">
                        重推车检
                      </el-dropdown-item>
                      <el-dropdown-item command="download">下载任务包</el-dropdown-item>
                      <el-dropdown-item command="trial">查看试验归档</el-dropdown-item>
                      <el-dropdown-item command="delete" divided>
                        <span class="ops-danger">删除</span>
                      </el-dropdown-item>
                    </el-dropdown-menu>
                  </template>
                </el-dropdown>
              </div>
            </template>
          </el-table-column>
        </el-table>
      </div>

      <!-- 分页：以后端分页为准，翻页/改页大小时重新请求 -->
      <div class="pagination-wrapper">
        <el-config-provider :locale="zhCn">
          <el-pagination
            v-model:current-page="pagination.currentPage"
            v-model:page-size="pagination.pageSize"
            :total="pagination.total"
            :page-sizes="[10, 20, 50]"
            layout="total, sizes, prev, pager, next, jumper"
            background
            @current-change="handlePageChange"
            @size-change="handleSizeChange"
          />
        </el-config-provider>
      </div>
    </el-card>

    <!-- 3. 复核样本库（错误 / 正确） -->
    <el-card shadow="hover" class="error-card">
      <template #header>
        <div class="card-header">
          <div class="header-left">
            <span>错误样本库</span>
            <el-radio-group
              v-model="sampleViewMode"
              size="small"
              class="sample-view-switch"
              @change="onSampleViewChange"
            >
              <el-radio-button value="incorrect">已标记错误</el-radio-button>
              <el-radio-button value="correct">标记正确</el-radio-button>
            </el-radio-group>
            <el-tag
              :type="sampleViewMode === 'incorrect' ? 'danger' : 'success'"
              size="small"
              class="header-tag"
            >
              {{ sampleViewMode === 'incorrect' ? '已标记错误' : '标记正确' }}
              {{ errorSamples.length }} 条
            </el-tag>
          </div>
          <div class="header-actions">
            <el-button
              v-if="sampleViewMode === 'incorrect'"
              type="success"
              size="small"
              :disabled="selectedErrorIds.length === 0"
              :loading="errorBatchActing"
              @click="batchMarkErrorCorrect"
            >
              标记正确 ({{ selectedErrorIds.length }})
            </el-button>
            <el-button
              type="danger"
              plain
              size="small"
              :disabled="selectedErrorIds.length === 0"
              :loading="errorBatchActing"
              @click="batchDeleteErrorSamples"
            >
              删除所选 ({{ selectedErrorIds.length }})
            </el-button>
            <el-button
              type="primary"
              :icon="Download"
              size="small"
              :disabled="selectedErrorIds.length === 0"
              @click="batchDownload"
            >
              批量下载 ({{ selectedErrorIds.length }})
            </el-button>
          </div>
        </div>
      </template>

      <!-- 全选操作栏 -->
      <div class="select-bar" v-if="errorSamples.length > 0">
        <el-checkbox
          v-model="isAllSelected"
          :indeterminate="isIndeterminate"
          @change="handleSelectAll"
        >
          全选
        </el-checkbox>
        <span class="select-info">
          已选择 {{ selectedErrorIds.length }} / {{ errorSamples.length }} 项
        </span>
        <el-button
          type="primary"
          link
          size="small"
          :disabled="selectedErrorIds.length === 0"
          @click="clearSelection"
        >
          取消选择
        </el-button>
      </div>

      <!-- 图片画廊 -->
      <div class="error-gallery" v-if="errorSamples.length > 0">
        <div
          v-for="sample in errorSamples"
          :key="sample.id"
          class="error-item"
          :class="{ selected: selectedErrorIds.includes(sample.id) }"
          @click="toggleSelect(sample.id)"
        >
          <div class="checkbox-wrapper" @click.stop>
            <el-checkbox
              :model-value="selectedErrorIds.includes(sample.id)"
              @change="toggleSelect(sample.id)"
              @click.stop
            />
          </div>
          <el-image
            :src="sample.imageUrl"
            :preview-src-list="errorImagePreviewList"
            :initial-index="getImageIndex(sample.id)"
            fit="cover"
            class="error-image"
            preview-teleported
          >
            <template #placeholder>
              <div class="image-placeholder">
                <el-icon :size="32"><Picture /></el-icon>
              </div>
            </template>
            <template #error>
              <div class="image-error">
                <el-icon :size="32"><Picture /></el-icon>
              </div>
            </template>
          </el-image>
          <div class="error-info">
            <div class="info-row">
              <span class="label">车牌：</span>
              <span class="value plate">{{ sample.vlpn }}</span>
            </div>
            <div class="info-row">
              <span class="label">时间：</span>
              <span class="value">{{ sample.detectTime }}</span>
            </div>
            <div class="info-row" v-if="sampleViewMode === 'incorrect'">
              <span class="label">原因：</span>
              <span class="value reason">{{ sample.reason || '—' }}</span>
            </div>
            <div class="info-row" v-else>
              <span class="label">复核：</span>
              <span class="value reason">标记正确</span>
            </div>
            <div class="error-item-actions" @click.stop>
              <el-button
                v-if="sampleViewMode === 'incorrect'"
                type="success"
                link
                size="small"
                @click="markErrorSampleCorrect(sample)"
              >
                标记正确
              </el-button>
              <el-button type="danger" link size="small" @click="deleteErrorSample(sample)">
                删除
              </el-button>
            </div>
          </div>
        </div>
      </div>

      <el-empty
        v-else
        :description="sampleViewMode === 'incorrect' ? '暂无错误样本' : '暂无标记正确的记录'"
      />
    </el-card>

    <!-- 详情弹窗（精简 + 事件段切换，三页共用组件） -->
    <ReportDetailDialog
      v-model="detailDialogVisible"
      :record="currentDetail"
    />

    <!-- 复核弹窗 -->
    <el-dialog
      v-model="reviewDialogVisible"
      title="人工复核"
      width="600px"
      :close-on-click-modal="false"
    >
      <div v-if="currentReview" class="review-dialog">
        <!-- 检测截图 -->
        <div class="review-section">
          <div class="review-label">检测截图</div>
          <div class="review-images">
            <el-image
              v-for="(clip, idx) in reviewImageClips"
              :key="clip.id || `rv-${idx}`"
              :src="clip.imageUrl"
              :preview-src-list="reviewPreviewList"
              :initial-index="idx"
              fit="cover"
              class="review-image"
              preview-teleported
            >
              <template #error>
                <div class="image-error">
                  <el-icon :size="24"><Picture /></el-icon>
                </div>
              </template>
            </el-image>
            <div v-if="reviewImageClips.length === 0" class="no-image">
              <el-icon :size="32" color="#c0c4cc"><Picture /></el-icon>
              <span>暂无检测图片</span>
            </div>
          </div>
        </div>

        <!-- 检测结果 -->
        <div class="review-section">
          <div class="review-label">检测结果</div>
          <el-descriptions :column="2" border size="small">
            <el-descriptions-item label="车牌号">
              {{ currentReview.vlpn }}
            </el-descriptions-item>
            <el-descriptions-item label="开始时间">
              {{ currentReview.startTime || '—' }}
            </el-descriptions-item>
            <el-descriptions-item label="结束时间">
              {{ currentReview.endTime || '—' }}
            </el-descriptions-item>
            <el-descriptions-item label="检测时间">
              {{ currentReview.detectTime || '—' }}
            </el-descriptions-item>
            <el-descriptions-item label="林格曼等级">
              <el-tag :color="getRingelmannColor(currentReview.ringelmannLevel)">
                {{ formatRingelmannLevel(currentReview.ringelmannLevel) }} 级
              </el-tag>
            </el-descriptions-item>
            <el-descriptions-item label="光吸收系数 k">
              {{ currentReview.reportData.Flow_K.toFixed(2) }} m⁻¹
            </el-descriptions-item>
            <el-descriptions-item label="检测方式">
              {{ currentReview.detectMethod === 'video' ? '视频测试' : '摄像头检测' }}
            </el-descriptions-item>
            <el-descriptions-item label="排放判定">
              <el-tag :type="currentReview.reportData.ED === 1 ? 'success' : 'danger'">
                {{ currentReview.reportData.ED === 1 ? '合格' : '不合格' }}
              </el-tag>
            </el-descriptions-item>
          </el-descriptions>
        </div>

        <!-- 复核操作 -->
        <div class="review-section">
          <div class="review-label">复核操作</div>
          <el-form :model="reviewForm" ref="reviewFormRef" :rules="reviewRules" label-width="100px">
            <el-form-item label="复核结果" prop="result">
              <el-radio-group v-model="reviewForm.result">
                <el-radio value="correct">标记正确</el-radio>
                <el-radio value="incorrect">标记错误</el-radio>
              </el-radio-group>
            </el-form-item>
            <el-form-item v-if="reviewForm.result === 'incorrect'" label="错误原因" prop="reason">
              <el-input
                v-model="reviewForm.reason"
                type="textarea"
                :rows="3"
                placeholder="请填写错误原因（必填）"
              />
            </el-form-item>
          </el-form>
        </div>
      </div>

      <template #footer>
        <el-button @click="reviewDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="submittingReview" @click="submitReview">
          提交复核
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { ref, reactive, computed, onMounted, onActivated, onBeforeUnmount } from 'vue'
import { Search, Refresh, Download, Picture, ArrowDown } from '@element-plus/icons-vue'
import { ElMessage, ElMessageBox, type FormInstance, type FormRules } from 'element-plus'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import { getRingelmannColor, formatRingelmannLevel, formatDateTime } from '@/utils/black-smoke/format'
import { readabilityText, getReadabilityTagType } from '@/utils/black-smoke/readability'
import type {
  ReportRecord, DetectMethod, ReviewStatus, SmokeClip, ReportData
} from '@/types/black-smoke/common'
import {
  getReportList, getReportDetail, getReportDetailNormalized, reviewReport,
  deleteReport, deleteReportsBatch, getErrorSamples, downloadErrorSamples,
  exportTrialReport, openTrialArchiveHtml, downloadReportPack,
  normalizeReportRecord, repushExchange, retryFailedPushes
} from '@/api/black-smoke/report-review'
import ReportDetailDialog from '@/components/black-smoke/ReportDetailDialog/index.vue'
import type { TableInstance } from 'element-plus'

// === 类型补充 ===
interface ErrorSampleItem {
  id: number
  imageUrl: string
  vlpn: string
  detectTime: string
  reason: string
}

// === 响应式状态 ===
const loading = ref(false)
const allRecords = ref<ReportRecord[]>([])
const reportTableRef = ref<TableInstance>()
const selectedReportIds = ref<number[]>([])
const batchDeleting = ref(false)
const isCurrentPageAllSelected = computed(() => {
  const rows = allRecords.value
  return rows.length > 0 && rows.every(r => selectedReportIds.value.includes(r.id))
})

// 查询表单
const searchForm = reactive({
  dateRange: [
    (() => {
      const d = new Date(); d.setMonth(d.getMonth() - 1); return d.toISOString().slice(0, 10)
    })(),
    new Date().toISOString().slice(0, 10)
  ] as [string, string],
  vlpn: '',
  detectMethod: '' as '' | DetectMethod,
  jcxbh: '' as '' | '01' | '02' | '03',
  reviewStatus: '' as '' | ReviewStatus,
  pushStatus: '' as '' | 'success' | 'failed'
})

const repushingSlbh = ref('')
const retryingPushes = ref(false)

// 日期快捷选项
const dateShortcuts = [
  {
    text: '最近一周',
    value: () => {
      const end = new Date()
      const start = new Date()
      start.setTime(start.getTime() - 3600 * 1000 * 24 * 7)
      return [start, end]
    }
  },
  {
    text: '最近一个月',
    value: () => {
      const end = new Date()
      const start = new Date()
      start.setMonth(start.getMonth() - 1)
      return [start, end]
    }
  },
  {
    text: '最近三个月',
    value: () => {
      const end = new Date()
      const start = new Date()
      start.setMonth(start.getMonth() - 3)
      return [start, end]
    }
  }
]

// 分页
const pagination = reactive({
  currentPage: 1,
  pageSize: 10,
  total: 0
})

// 复核样本相关（错误 / 正确）
const sampleViewMode = ref<'incorrect' | 'correct'>('incorrect')
const errorSamples = ref<ErrorSampleItem[]>([])
const selectedErrorIds = ref<number[]>([])
/** 错误样本库批量操作（标记正确 / 删除） */
const errorBatchActing = ref(false)
const isAllSelected = computed({
  get: () => errorSamples.value.length > 0 && selectedErrorIds.value.length === errorSamples.value.length,
  set: (val: boolean) => {
    selectedErrorIds.value = val ? errorSamples.value.map(s => s.id) : []
  }
})
const isIndeterminate = computed(() =>
  selectedErrorIds.value.length > 0 && selectedErrorIds.value.length < errorSamples.value.length
)

// === 详情弹窗 ===
const detailDialogVisible = ref(false)
const currentDetail = ref<ReportRecord & {
  smokeClips?: SmokeClip[]
  evidenceClips?: SmokeClip[]
  videoUrl?: string
  clipUrl?: string
  reviewReason?: string
} | null>(null)

// === 复核弹窗 ===
const reviewDialogVisible = ref(false)
const currentReview = ref<ReportRecord & { smokeClips?: SmokeClip[]; evidenceClips?: SmokeClip[] } | null>(null)
const reviewFormRef = ref<FormInstance>()
const submittingReview = ref(false)

const reviewForm = reactive({
  result: 'correct' as 'correct' | 'incorrect',
  reason: ''
})

const reviewRules: FormRules = {
  reason: [{
    required: true,
    message: '请填写错误原因',
    trigger: 'blur'
  }]
}

const reviewImageClips = computed(() => {
  const ev = (currentReview.value as any)?.evidenceClips || []
  const sm = currentReview.value?.smokeClips || []
  const merged = [...ev, ...sm].filter((c: any) => c?.imageUrl)
  return merged.slice(0, 8)
})

// 复核图片预览列表
const reviewPreviewList = computed(() => {
  return reviewImageClips.value.map((c: any) => c.imageUrl).filter(Boolean)
})

// === 计算属性 ===
/** 错误样本图片预览列表 */
const errorImagePreviewList = computed(() =>
  errorSamples.value.map(s => s.imageUrl)
)

// === 方法 ===
/** 获取复核状态标签类型 */
function getReviewTagType(status: ReviewStatus): 'info' | 'success' | 'danger' {
  const map: Record<ReviewStatus, 'info' | 'success' | 'danger'> = {
    pending: 'info',
    correct: 'success',
    incorrect: 'danger'
  }
  return map[status]
}

/** 获取复核状态文本 */
function getReviewStatusText(status: ReviewStatus): string {
  const map: Record<ReviewStatus, string> = {
    pending: '待复核',
    correct: '正确',
    incorrect: '错误'
  }
  return map[status]
}

/** 未收到结束信号 / 进行中会话：操作仅展示不可点 */
function isOpsLocked(row: ReportRecord | any): boolean {
  if (!row) return true
  if (row.opsLocked || row.sessionPending) return true
  // 有受理号但尚无结束时间 → 视为未收到 JC020
  if (row.slbh && !String(row.endTime || '').trim()) {
    const fx = String(row.fxzt || '')
    if (!fx || fx === '0' || fx === '1' || fx === '2') return true
  }
  return false
}

function reportRowClassName({ row }: { row: ReportRecord }) {
  return isOpsLocked(row) ? 'row-session-pending' : ''
}

let pendingPollTimer: ReturnType<typeof setInterval> | null = null

function stopPendingPoll() {
  if (pendingPollTimer) {
    clearInterval(pendingPollTimer)
    pendingPollTimer = null
  }
}

function syncPendingPoll() {
  const hasPending = allRecords.value.some(r => isOpsLocked(r))
  if (hasPending && !pendingPollTimer) {
    // 进行中后台静默刷新；间隔拉长，减轻列表压力
    pendingPollTimer = setInterval(() => {
      void loadReportList({ silent: true })
    }, 30000)
  } else if (!hasPending) {
    stopPendingPoll()
  }
}

function clearReportSelection() {
  selectedReportIds.value = []
  reportTableRef.value?.clearSelection()
}

function handleReportSelectionChange(rows: ReportRecord[]) {
  selectedReportIds.value = rows.map(r => r.id)
}

function toggleSelectCurrentPage() {
  const table = reportTableRef.value
  if (!table) return
  if (isCurrentPageAllSelected.value) {
    allRecords.value.forEach(row => table.toggleRowSelection(row, false))
  } else {
    allRecords.value.forEach(row => table.toggleRowSelection(row, true))
  }
}

/** 加载上报记录列表；silent 时不打断表格 loading（进行中轮询用） */
async function loadReportList(opts?: { silent?: boolean }) {
  const silent = !!opts?.silent
  if (!silent) loading.value = true
  try {
    const params = {
      page: pagination.currentPage,
      page_size: pagination.pageSize,
      date_start: searchForm.dateRange?.[0] || '',
      date_end: searchForm.dateRange?.[1] || '',
      vlpn: searchForm.vlpn || '',
      detect_method: searchForm.detectMethod || '',
      review_status: searchForm.reviewStatus || '',
      push_status: searchForm.pushStatus || '',
      jcxbh: searchForm.jcxbh || ''
    }
    const res = await getReportList(params)
    if (res.status === 'ok' && res.data) {
      allRecords.value = (res.data.records || []).map(normalizeReportRecord)
      pagination.total = res.data.total || 0
      if (!silent) clearReportSelection()
      syncPendingPoll()
    }
  } catch (e) {
    if (!silent) ElMessage.error('加载上报记录失败')
  } finally {
    if (!silent) loading.value = false
  }
}

/** 合并行删除时展开同 task 事件 + 同受理双路全部 id */
function expandDeleteIds(ids: number[]): number[] {
  const idSet = new Set<number>()
  for (const id of ids) {
    idSet.add(id)
    const row = allRecords.value.find(r => r.id === id) as ReportRecord | undefined
    const siblings = row?.siblingIds
    if (Array.isArray(siblings)) {
      siblings.forEach(sid => {
        if (sid != null) idSet.add(Number(sid))
      })
    }
    const allCh = row?.allChannelSiblingIds
    if (Array.isArray(allCh)) {
      allCh.forEach(sid => {
        if (sid != null) idSet.add(Number(sid))
      })
    }
    const channels = row?.channels
    if (Array.isArray(channels)) {
      channels.forEach(ch => {
        ;(ch.siblingIds || []).forEach(sid => {
          if (sid != null) idSet.add(Number(sid))
        })
        if (ch.reportId != null) idSet.add(Number(ch.reportId))
      })
    }
  }
  return Array.from(idSet)
}

/** 批量删除上报台账（仅移除列表记录，不删 outputs 磁盘文件） */
async function handleBatchDeleteReports() {
  if (selectedReportIds.value.length === 0) return
  const ids = expandDeleteIds(selectedReportIds.value)
  const count = ids.length
  try {
    await ElMessageBox.confirm(
      `确认删除选中的 ${count} 条上报记录（含同任务多事件段）？\n（仅从列表移除，检测结果文件仍保留在磁盘）`,
      '批量删除确认',
      {
        type: 'warning',
        confirmButtonText: '删除所选',
        cancelButtonText: '取消',
        confirmButtonClass: 'el-button--danger'
      }
    )
  } catch {
    return
  }
  batchDeleting.value = true
  try {
    const res = await deleteReportsBatch(ids)
    if (res?.status === 'ok') {
      const deleted = res?.data?.deleted ?? count
      ElMessage.success(`已删除 ${deleted} 条`)
      await loadReportList()
      await loadErrorSamples()
    } else {
      ElMessage.error(res?.message || '批量删除失败')
    }
  } catch (e: any) {
    ElMessage.error(e?.message || '批量删除失败')
  } finally {
    batchDeleting.value = false
  }
}

/** 加载复核样本库（按当前视图：错误 / 正确） */
async function loadErrorSamples() {
  try {
    const res = await getErrorSamples(sampleViewMode.value)
    if (res.status === 'ok' && res.data) {
      errorSamples.value = res.data.map((r: any) => ({
        id: r.id,
        imageUrl: r.smokeClips?.[0]?.imageUrl || '',
        vlpn: r.vlpn || '',
        detectTime: r.detectTime || '',
        reason: r.reviewReason || ''
      }))
    } else {
      errorSamples.value = []
    }
  } catch (e) {
    errorSamples.value = []
    ElMessage.error(
      sampleViewMode.value === 'incorrect' ? '加载错误样本失败' : '加载标记正确样本失败'
    )
  }
}

/** 切换「已标记错误 / 标记正确」视图 */
async function onSampleViewChange() {
  selectedErrorIds.value = []
  await loadErrorSamples()
}

/** 翻页 */
async function handlePageChange(page: number) {
  pagination.currentPage = page
  await loadReportList()
}

/** 改每页条数：回到第 1 页并重新拉数 */
async function handleSizeChange(size: number) {
  pagination.pageSize = size
  pagination.currentPage = 1
  await loadReportList()
}

/** 查询 */
async function handleSearch() {
  pagination.currentPage = 1
  await loadReportList()
  ElMessage.success(`查询完成，共 ${pagination.total} 条记录`)
}

/** 重置 */
async function handleReset() {
  searchForm.vlpn = ''
  searchForm.detectMethod = ''
  searchForm.jcxbh = ''
  searchForm.reviewStatus = ''
  searchForm.pushStatus = ''
  const d = new Date()
  const oneMonthAgo = new Date()
  oneMonthAgo.setMonth(oneMonthAgo.getMonth() - 1)
  searchForm.dateRange = [
    oneMonthAgo.toISOString().slice(0, 10),
    d.toISOString().slice(0, 10)
  ]
  pagination.currentPage = 1
  await loadReportList()
  ElMessage.info('已重置查询条件')
}

/** 操作列「更多」菜单 */
function handleOpsCommand(cmd: string, row: ReportRecord) {
  if (isOpsLocked(row)) {
    ElMessage.info('检测尚未结束，操作暂不可用')
    return
  }
  if (cmd === 'repush') {
    void handleRepush(row)
    return
  }
  if (cmd === 'download') {
    void handleDownloadPack(row)
    return
  }
  if (cmd === 'trial') {
    void handleExportTrial(row)
    return
  }
  if (cmd === 'delete') {
    void handleDeleteReport(row)
  }
}

/** 单条重推 A4/A5 */
async function handleRepush(row: ReportRecord) {
  const slbh = String(row.slbh || '').trim()
  if (!slbh) {
    ElMessage.warning('无受理号，无法推送车检（需 JC010 开检流水）')
    return
  }
  repushingSlbh.value = slbh
  try {
    const res = await repushExchange(slbh)
    if (res.status === 'ok' || res.data?.ok) {
      ElMessage.success(res.data?.message || '已推送')
    } else {
      ElMessage.warning(res.data?.message || res.message || '推送未完成')
    }
    await loadReportList()
  } catch (e) {
    ElMessage.error('重推失败')
  } finally {
    repushingSlbh.value = ''
  }
}

/** 扫描失败受理后台重推 */
async function handleRetryFailedPushes() {
  retryingPushes.value = true
  try {
    const res = await retryFailedPushes(20)
    if (res.status === 'ok') {
      const q = res.data?.queued?.length || 0
      const s = res.data?.skipped?.length || 0
      ElMessage.success(`已排队重推 ${q} 条，跳过 ${s} 条`)
      await loadReportList()
    } else {
      ElMessage.error(res.message || '重试失败')
    }
  } catch (e) {
    ElMessage.error('重试失败')
  } finally {
    retryingPushes.value = false
  }
}

/** 打开详情弹窗 */
async function openDetailDialog(row: ReportRecord) {
  if (isOpsLocked(row)) {
    ElMessage.info('检测尚未结束，收到结束信号并出结果后再查看')
    return
  }
  try {
    const res = await getReportDetailNormalized(row.id)
    if (res.status === 'ok' && res.data) {
      currentDetail.value = res.data
      detailDialogVisible.value = true
    } else {
      ElMessage.error('获取详情失败')
    }
  } catch (e) {
    ElMessage.error('获取详情失败')
  }
}

/** 下载任务包（同 task 全部事件） */
async function handleDownloadPack(row: ReportRecord) {
  try {
    const blob = await downloadReportPack(row.id)
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    const plate = (row.vlpn || '无车牌').replace(/[\\/:*?"<>|\s]+/g, '_')
    const dt = (row.detectTime || '').replace(/[-:\s]/g, '').slice(0, 14)
    a.download = `${(row.detectTime || '').slice(0, 10) || 'pack'}_${plate}_${(dt || Date.now().toString()).slice(-6)}.zip`
    document.body.appendChild(a)
    a.click()
    document.body.removeChild(a)
    URL.revokeObjectURL(url)
    ElMessage.success('任务包已开始下载')
  } catch (e: any) {
    ElMessage.error(e?.message || '下载任务包失败')
  }
}

/** 打开复核弹窗 */
async function openReviewDialog(row: ReportRecord) {
  if (isOpsLocked(row)) {
    ElMessage.info('检测尚未结束，收到结束信号并出结果后再复核')
    return
  }
  try {
    const res = await getReportDetail(row.id)
    if (res.status === 'ok' && res.data) {
      currentReview.value = res.data
      reviewForm.result = 'correct'
      reviewForm.reason = ''
      reviewDialogVisible.value = true
    } else {
      ElMessage.error('获取详情失败')
    }
  } catch (e) {
    ElMessage.error('获取详情失败')
  }
}

/** 删除上报台账（仅移除列表记录，不删 outputs 磁盘文件） */
async function handleDeleteReport(row: ReportRecord) {
  try {
    await ElMessageBox.confirm(
      `确认删除该上报记录？\n车牌：${row.vlpn || '无'} / 时间：${row.detectTime || '-'}\n（仅从列表移除，检测结果文件仍保留在磁盘）`,
      '删除确认',
      {
        type: 'warning',
        confirmButtonText: '删除',
        cancelButtonText: '取消',
        confirmButtonClass: 'el-button--danger',
      }
    )
  } catch {
    return
  }

  try {
    const ids = expandDeleteIds([row.id])
    const res = ids.length > 1
      ? await deleteReportsBatch(ids)
      : await deleteReport(row.id)
    if (res?.status === 'ok') {
      ElMessage.success(ids.length > 1 ? `已删除同任务 ${ids.length} 条事件台账` : '已从列表删除')
      if (detailDialogVisible.value && currentDetail.value?.id === row.id) {
        detailDialogVisible.value = false
      }
      await loadReportList()
      await loadErrorSamples()
    } else {
      ElMessage.error(res?.message || '删除失败')
    }
  } catch (e: any) {
    ElMessage.error(e?.message || '删除失败')
  }
}

/** 查看试验归档：浏览器打开 HTML（可再下 JSON），无需解压 ZIP */
async function handleExportTrial(row: ReportRecord) {
  try {
    openTrialArchiveHtml(row.id)
    // 同时落一份 JSON 到本机下载，便于拷贝/记事本查看
    const blob = await exportTrialReport(row.id)
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `trial_report_${row.id}.json`
    document.body.appendChild(a)
    a.click()
    a.remove()
    URL.revokeObjectURL(url)
    ElMessage.success('已打开归档页，并下载 JSON（可用记事本打开）')
  } catch (e: any) {
    ElMessage.error(e?.message || '导出失败')
  }
}

/** 提交复核 */
async function submitReview() {
  if (!reviewFormRef.value || !currentReview.value) return

  try {
    await reviewFormRef.value.validate()
  } catch {
    return
  }

  submittingReview.value = true

  try {
    const res = await reviewReport(
      currentReview.value.id,
      reviewForm.result,
      reviewForm.result === 'incorrect' ? reviewForm.reason : ''
    )
    if (res.status === 'ok') {
      // 更新本地记录
      const target = allRecords.value.find(r => r.id === currentReview.value!.id)
      if (target) {
        target.reviewStatus = reviewForm.result
        if (reviewForm.result === 'incorrect') {
          target.reviewReason = reviewForm.reason
        } else {
          target.reviewReason = ''
        }
      }
      // 若刚复核的状态与当前样本视图一致，切换到对应视图并刷新
      if (reviewForm.result === 'correct' || reviewForm.result === 'incorrect') {
        sampleViewMode.value = reviewForm.result
      }
      selectedErrorIds.value = []
      // 先关弹窗停转圈，样本库刷新失败不影响复核结果
      reviewDialogVisible.value = false
      if (reviewForm.result === 'correct') {
        ElMessage.success('复核成功：标记为正确，已加入「标记正确」列表')
      } else {
        ElMessage.warning('复核完成：已标记为错误，该样本已加入错误样本库')
      }
      void loadErrorSamples()
    } else {
      ElMessage.error(res.message || '复核失败')
    }
  } catch (e: any) {
    ElMessage.error(e?.message || '复核失败')
  } finally {
    submittingReview.value = false
  }
}

/** 切换错误样本选择 */
function toggleSelect(id: number) {
  const idx = selectedErrorIds.value.indexOf(id)
  if (idx > -1) {
    selectedErrorIds.value.splice(idx, 1)
  } else {
    selectedErrorIds.value.push(id)
  }
}

/** 全选/取消全选 */
function handleSelectAll(val: boolean) {
  selectedErrorIds.value = val ? errorSamples.value.map(s => s.id) : []
}

/** 清空选择 */
function clearSelection() {
  selectedErrorIds.value = []
}

/** 获取图片索引 */
function getImageIndex(id: number): number {
  return errorSamples.value.findIndex(s => s.id === id)
}

/** 单条：错误 → 标记正确（退出错误样本库，上报列表复核状态同步为正确） */
async function markErrorSampleCorrect(sample: ErrorSampleItem) {
  try {
    await ElMessageBox.confirm(
      `将「${sample.vlpn || '无车牌'}」改回「标记正确」？\n该条将从错误样本库移除，上报列表复核状态变为正确。`,
      '回退复核',
      { type: 'info', confirmButtonText: '标记正确', cancelButtonText: '取消' }
    )
  } catch {
    return
  }
  try {
    const res = await reviewReport(sample.id, 'correct')
    if (res?.status === 'ok') {
      ElMessage.success('已标记为正确')
      selectedErrorIds.value = selectedErrorIds.value.filter((id) => id !== sample.id)
      await loadErrorSamples()
      await loadReportList()
    } else {
      ElMessage.error(res?.message || '操作失败')
    }
  } catch (e: any) {
    ElMessage.error(e?.message || '操作失败')
  }
}

/** 批量：错误 → 标记正确 */
async function batchMarkErrorCorrect() {
  if (sampleViewMode.value !== 'incorrect') return
  const ids = [...selectedErrorIds.value]
  if (!ids.length) {
    ElMessage.warning('请先勾选错误样本')
    return
  }
  try {
    await ElMessageBox.confirm(
      `将已选 ${ids.length} 条改回「标记正确」？\n将从错误样本库移除，上报列表复核状态变为正确。`,
      '批量回退复核',
      { type: 'info', confirmButtonText: '标记正确', cancelButtonText: '取消' }
    )
  } catch {
    return
  }
  errorBatchActing.value = true
  try {
    let ok = 0
    for (const id of ids) {
      const res = await reviewReport(id, 'correct')
      if (res?.status === 'ok') ok += 1
    }
    ElMessage.success(`已标记正确 ${ok} 条`)
    clearSelection()
    await loadErrorSamples()
    await loadReportList()
  } catch (e: any) {
    ElMessage.error(e?.message || '批量标记失败')
  } finally {
    errorBatchActing.value = false
  }
}

/** 单条删除样本（仅去台账，不删磁盘） */
async function deleteErrorSample(sample: ErrorSampleItem) {
  try {
    await ElMessageBox.confirm(
      `确认删除该上报记录？\n车牌：${sample.vlpn || '无'} / 时间：${sample.detectTime || '-'}\n（仅从列表移除，检测结果文件仍保留在磁盘）`,
      '删除确认',
      {
        type: 'warning',
        confirmButtonText: '删除',
        cancelButtonText: '取消',
        confirmButtonClass: 'el-button--danger',
      }
    )
  } catch {
    return
  }
  try {
    const res = await deleteReport(sample.id)
    if (res?.status === 'ok') {
      ElMessage.success('已从列表删除')
      selectedErrorIds.value = selectedErrorIds.value.filter((id) => id !== sample.id)
      await loadErrorSamples()
      await loadReportList()
    } else {
      ElMessage.error(res?.message || '删除失败')
    }
  } catch (e: any) {
    ElMessage.error(e?.message || '删除失败')
  }
}

/** 批量删除样本（仅去台账，不删磁盘；与上报列表删除口径一致） */
async function batchDeleteErrorSamples() {
  if (selectedErrorIds.value.length === 0) return
  const count = selectedErrorIds.value.length
  const label = sampleViewMode.value === 'incorrect' ? '错误样本' : '标记正确样本'
  try {
    await ElMessageBox.confirm(
      `确认删除选中的 ${count} 条${label}？\n（仅从列表/样本库移除，检测结果文件仍保留在磁盘）`,
      '批量删除确认',
      {
        type: 'warning',
        confirmButtonText: '删除所选',
        cancelButtonText: '取消',
        confirmButtonClass: 'el-button--danger'
      }
    )
  } catch {
    return
  }
  errorBatchActing.value = true
  try {
    const res = await deleteReportsBatch(selectedErrorIds.value)
    if (res?.status === 'ok') {
      const deleted = res?.data?.deleted ?? count
      ElMessage.success(`已删除 ${deleted} 条${label}`)
      selectedErrorIds.value = []
      await loadReportList()
      await loadErrorSamples()
    } else {
      ElMessage.error(res?.message || '批量删除失败')
    }
  } catch (e: any) {
    ElMessage.error(e?.message || '批量删除失败')
  } finally {
    errorBatchActing.value = false
  }
}

/** 批量下载 */
async function batchDownload() {
  if (selectedErrorIds.value.length === 0) return
  const label = sampleViewMode.value === 'incorrect' ? '错误样本' : '标记正确样本'
  const zipPrefix = sampleViewMode.value === 'incorrect' ? 'error_samples' : 'correct_samples'

  try {
    await ElMessageBox.confirm(
      `确定要批量下载选中的 ${selectedErrorIds.value.length} 条${label}吗？`,
      '批量下载确认',
      { confirmButtonText: '确定下载', cancelButtonText: '取消', type: 'warning' }
    )

    const blob = await downloadErrorSamples(selectedErrorIds.value, sampleViewMode.value)
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `${zipPrefix}_${Date.now()}.zip`
    a.click()
    URL.revokeObjectURL(url)
    ElMessage.success(`已下载 ${selectedErrorIds.value.length} 条${label}`)
  } catch (e) {
    if (e !== 'cancel') {
      ElMessage.error('下载失败')
    }
  }
}

// === 生命周期 ===
onMounted(() => {
  loadReportList()
  loadErrorSamples()
})

// keep-alive 切回本页时重新拉列表，避免检测完成后仍显示旧数据
onActivated(() => {
  loadReportList()
  loadErrorSamples()
})

onBeforeUnmount(() => {
  stopPendingPoll()
})
</script>

<style scoped>
.report-review-page {
  padding: 4px 8px 12px;
  font-size: 15px;
  color: #303133;
}

.report-review-page :deep(.el-button) {
  font-size: 14px;
}

.report-review-page :deep(.el-input__inner),
.report-review-page :deep(.el-select .el-select__wrapper),
.report-review-page :deep(.el-checkbox__label),
.report-review-page :deep(.el-radio__label),
.report-review-page :deep(.el-tag),
.report-review-page :deep(.el-form-item__label),
.report-review-page :deep(.el-table),
.report-review-page :deep(.el-table th),
.report-review-page :deep(.el-table td),
.report-review-page :deep(.el-pagination),
.report-review-page :deep(.el-descriptions__label),
.report-review-page :deep(.el-descriptions__content),
.report-review-page :deep(.el-dialog__title),
.report-review-page :deep(.el-alert__title) {
  font-size: 14px;
}

.search-card,
.table-card,
.error-card {
  margin-bottom: 12px;
}

.search-card :deep(.el-form) {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 0;
}

/* 筛选下拉：固定宽度 + #label 显示选中文案（禁止藏文字） */
.search-card :deep(.search-select) {
  width: 140px;
  min-width: 120px;
}

.table-scroll {
  width: 100%;
  overflow-x: auto;
  border-radius: 8px;
}

.table-card :deep(.el-card__header) {
  padding: 12px 16px;
  border-bottom: 1px solid #eef0f3;
}

.table-card :deep(.el-card__body) {
  padding: 12px 16px 16px;
}

.report-table {
  --el-table-border-color: #eef0f3;
  --el-table-header-bg-color: #f7f8fa;
  border-radius: 8px;
  overflow: hidden;
}

.report-table :deep(.el-table__header th) {
  color: #606266;
  font-weight: 600;
  background: #f7f8fa !important;
}

.report-table :deep(.el-table__row td) {
  padding: 10px 0;
}

/* 状态列禁止省略号截断（列宽过窄时会出现「可判读..」「待复核..」） */
.report-table :deep(.tag-cell .cell) {
  overflow: visible;
  text-overflow: clip;
  padding-left: 6px;
  padding-right: 6px;
}

.report-table :deep(.status-tag.el-tag) {
  max-width: none;
  height: 24px;
  padding: 0 9px;
  margin: 0;
  border-radius: 999px;
  font-size: 13px;
  font-weight: 500;
  line-height: 22px;
  white-space: nowrap;
  overflow: visible;
  text-overflow: clip;
  vertical-align: middle;
}

.report-table :deep(.ringelmann-tag.el-tag) {
  min-width: 40px;
  justify-content: center;
  border: none;
  color: #fff;
}

.time-text {
  font-variant-numeric: tabular-nums;
  letter-spacing: 0.01em;
}

.search-card :deep(.search-select .el-select__wrapper) {
  width: 100%;
  min-height: 32px;
}

.search-select-label {
  display: inline-block;
  max-width: 110px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: #303133;
  font-size: 14px;
  vertical-align: middle;
}

.muted-cell {
  color: #909399;
  font-size: 13px;
}

.card-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  font-size: 16px;
  font-weight: 600;
}

.header-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
}

.header-left {
  display: flex;
  align-items: center;
  gap: 8px;
}

.header-tag {
  font-weight: normal;
}

.sample-view-switch {
  margin-left: 4px;
}

.pagination-wrapper {
  display: flex;
  justify-content: flex-end;
  margin-top: 16px;
}

/* 分列固定宽度：信息靠左紧凑；spacer 吃掉宽屏空白 */
.report-table :deep(.spacer-col .cell) {
  padding: 0;
  border-right: none;
}

.report-table :deep(th.spacer-col) {
  border-right: none;
}

.plate-text {
  display: inline-block;
  max-width: 100%;
  font-weight: 600;
  color: #1f2d3d;
  letter-spacing: 0.02em;
  white-space: nowrap;
}

.plate-text.empty {
  color: #c0c4cc;
  font-weight: 500;
}

.ops-row {
  display: inline-flex;
  flex-wrap: nowrap;
  align-items: center;
  justify-content: center;
  gap: 0 2px;
  max-width: 100%;
}

.ops-row.ops-locked {
  opacity: 0.55;
}

.report-table :deep(.row-session-pending) {
  --el-table-tr-bg-color: #fafafa;
}

.ops-more-icon {
  margin-left: 2px;
  vertical-align: middle;
}

.ops-danger {
  color: #f56c6c;
}

.report-table :deep(.ops-col .cell) {
  padding-left: 4px;
  padding-right: 4px;
}

/* === 错误样本库 === */
.select-bar {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 12px;
  padding: 8px 12px;
  background: #f5f7fa;
  border-radius: 4px;
}

.select-info {
  font-size: 14px;
  color: #606266;
}

.error-gallery {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(240px, 1fr));
  gap: 12px;
}

.error-item {
  position: relative;
  border: 2px solid #e4e7ed;
  border-radius: 6px;
  overflow: hidden;
  cursor: pointer;
  transition: border-color 0.2s, box-shadow 0.2s;
  background: #fff;
}

.error-item:hover {
  border-color: #409eff;
  box-shadow: 0 2px 12px rgba(64, 158, 255, 0.15);
}

.error-item.selected {
  border-color: #409eff;
  box-shadow: 0 2px 12px rgba(64, 158, 255, 0.25);
}

.checkbox-wrapper {
  position: absolute;
  top: 6px;
  left: 6px;
  z-index: 10;
  background: rgba(255, 255, 255, 0.9);
  border-radius: 3px;
  padding: 1px 4px;
}

.error-image {
  width: 100%;
  height: 160px;
  display: block;
}

.image-placeholder,
.image-error {
  width: 100%;
  height: 100%;
  display: flex;
  align-items: center;
  justify-content: center;
  background: #f5f7fa;
  color: #c0c4cc;
}

.error-item-actions {
  display: flex;
  align-items: center;
  gap: 4px;
  margin-top: 6px;
}

.error-info {
  padding: 8px 10px;
  font-size: 14px;
}

.info-row {
  display: flex;
  margin-bottom: 3px;
  line-height: 1.5;
}

.info-row:last-child {
  margin-bottom: 0;
}

.info-row .label {
  color: #909399;
  flex-shrink: 0;
  width: 36px;
}

.info-row .value {
  color: #303133;
  word-break: break-all;
}

.info-row .value.plate {
  font-weight: 600;
  color: #303133;
}

.info-row .value.reason {
  color: #f56c6c;
}

/* === 详情弹窗 === */
.detail-dialog {
  max-height: 70vh;
  overflow-y: auto;
  font-size: 14px;
  color: #303133;
}

.mt16 {
  margin-top: 16px;
}

.hash-text {
  font-family: Consolas, Monaco, monospace;
  font-size: 13px;
  word-break: break-all;
}

.hash-list {
  max-height: 120px;
  overflow-y: auto;
}

.hash-line {
  font-family: Consolas, Monaco, monospace;
  font-size: 13px;
  line-height: 1.5;
  color: #606266;
}

.section-title {
  font-size: 16px;
  font-weight: 600;
  color: #303133;
  margin-bottom: 8px;
  padding-left: 8px;
  border-left: 3px solid #409eff;
}

.detail-desc :deep(.el-descriptions__title) {
  font-size: 16px;
}

.detail-desc :deep(.el-descriptions__label),
.detail-desc :deep(.el-descriptions__content) {
  font-size: 14px;
}

.detail-gallery {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(140px, 1fr));
  gap: 8px;
}

.detail-gallery-evidence {
  grid-template-columns: 1fr;
}

.detail-image {
  width: 100%;
  height: 100px;
  border-radius: 4px;
  display: block;
}

.detail-image-evidence {
  height: 360px;
  background: #f5f7fa;
  border: 1px solid #ebeef5;
}

.detail-video {
  width: 100%;
  max-height: 360px;
  border-radius: 4px;
  background: #000;
}

.detail-dialog .no-image {
  font-size: 14px;
  color: #909399;
}

/* === 复核弹窗 === */
.review-dialog {
  max-height: 65vh;
  overflow-y: auto;
}

.review-section {
  margin-bottom: 16px;
}

.review-label {
  font-size: 15px;
  font-weight: 600;
  color: #303133;
  margin-bottom: 8px;
  padding-left: 8px;
  border-left: 3px solid #e6a23c;
}

.review-images {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 8px;
}

.review-image {
  width: 100%;
  height: 140px;
  border-radius: 4px;
  display: block;
  background: #f5f7fa;
}

.no-image {
  grid-column: span 2;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: 30px 0;
  background: #f5f7fa;
  border-radius: 4px;
  color: #909399;
  font-size: 14px;
  gap: 6px;
}
</style>
