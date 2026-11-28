<template>
  <div class="video-test-page">
    <!-- 顶部：操作按钮区 -->
    <el-card shadow="hover" class="action-card">
      <div class="action-buttons">
        <div class="action-row">
          <el-upload
            :show-file-list="false"
            :http-request="handleUpload"
            accept="video/*"
            :disabled="uploading || detecting"
          >
            <el-button type="primary" :icon="Upload" :loading="uploading">
              {{ uploading ? '上传中...' : '上传视频' }}
            </el-button>
          </el-upload>

          <el-button
            type="primary"
            plain
            :icon="FolderChecked"
            :disabled="uploading || detecting"
            :loading="serverPickLoading"
            @click="openServerPickDialog"
          >
            从服务器选择
          </el-button>

          <el-button
            type="danger"
            plain
            :icon="RefreshLeft"
            :loading="resetting"
            @click="resetAll"
          >
            {{ resetting ? '重置中...' : '重置' }}
          </el-button>

          <el-button
            type="success"
            :icon="VideoPlay"
            :disabled="!canStartDetect"
            :loading="startingDetect || uploading"
            :title="startDetectHint"
            @click="startDetect"
          >
            {{ detecting ? '检测中...' : uploading ? '上传中...' : '开始检测' }}
          </el-button>
          <span v-if="uploadHintText" class="upload-hint">{{ uploadHintText }}</span>

          <el-button
            v-if="detecting"
            :type="detectPaused ? 'success' : 'warning'"
            :icon="detectPaused ? VideoPlay : VideoPause"
            :loading="pausingDetect"
            @click="togglePauseDetect"
          >
            {{ detectPaused ? '继续检测' : '暂停检测' }}
          </el-button>

          <el-button
            v-if="detectCompleted && ringelmannLevel > 0"
            type="warning"
            :icon="Upload"
            :disabled="!detectCompleted"
            @click="openReportDialog"
          >
            上报
          </el-button>

          <div class="auto-report-switch">
            <span class="switch-label">{{ autoReport ? '自动上报' : '人工上报' }}</span>
            <el-switch
              v-model="autoReport"
              :disabled="detecting"
              active-text="自动"
              inactive-text="人工"
            />
          </div>

          <el-button
            type="info"
            :icon="Document"
            @click="openReportHistoryDialog"
          >
            上报记录
          </el-button>
        </div>

        <div class="plate-info-row">
          <span class="plate-label">车牌号：</span>
          <el-input
            v-model="plateNumber"
            placeholder="请输入车牌号"
            style="width: 200px"
            size="default"
            @change="savePlateInfo"
          />
          <span class="plate-label">车牌颜色：</span>
          <el-select
            v-model="plateColor"
            placeholder="车牌颜色"
            style="width: 160px"
            size="default"
          >
            <el-option label="视频检测" value="视频检测" />
            <el-option label="蓝色" value="蓝" />
            <el-option label="黄色" value="黄" />
            <el-option label="绿色" value="绿" />
            <el-option label="白色" value="白" />
            <el-option label="黑色" value="黑" />
          </el-select>
          <el-button type="info" :icon="FolderChecked" @click="handleSavePlate">保存车牌</el-button>
        </div>
      </div>

      <div class="report-status-bar" v-if="reportStatus !== 'pending'">
        <el-alert
          :title="reportStatusText"
          :type="reportAlertType"
          :closable="false"
          show-icon
        />
      </div>
    </el-card>

    <!-- 3 行网格布局 -->
    <div class="grid-layout">
      <!-- 第 1 行：最新黑烟检测结果 | 视频测试+典型片段（无标题行） -->
      <div class="grid-row grid-row-1">
        <el-card shadow="hover" class="grid-card latest-result-card">
          <template #header>
            <div class="card-header">
              <span>最新黑烟检测结果</span>
              <el-tag
                v-if="latestDetectedImage"
                type="danger"
                size="small"
              >
                置信度 {{ (latestDetectedImage.confidence * 100).toFixed(1) }}%
              </el-tag>
              <el-tag v-else type="info" size="small">暂无</el-tag>
            </div>
          </template>

          <div class="latest-result-wrap">
            <div class="latest-result-media">
              <div v-show="latestDetectedImage" class="latest-result-stage">
                <el-image
                  v-for="(src, i) in latestImageSlots"
                  :key="src || `slot-${i}`"
                  :src="src"
                  fit="contain"
                  class="latest-result-image"
                  :class="{ 'is-active': i === activeSlot }"
                  :style="{ opacity: latestImageOpacity[i] }"
                  @click="onLatestImageClick(src)"
                >
                  <template #error>
                    <div class="evidence-placeholder">
                      <el-icon :size="28"><Picture /></el-icon>
                      <span>加载中...</span>
                    </div>
                  </template>
                </el-image>
              </div>
              <div v-show="!latestDetectedImage" class="latest-result-empty">
                <el-icon :size="40" color="#c0c4cc"><Picture /></el-icon>
                <p>开始检测后自动显示最新黑烟结果</p>
              </div>
            </div>
            <div v-show="latestDetectedImage" class="latest-result-info">
              <span>时间：{{ latestDetectedImage?.timestamp || '' }}</span>
            </div>
          </div>
        </el-card>

        <el-card shadow="hover" class="grid-card video-card" :body-style="{ padding: '0' }">
          <el-tabs v-model="mergedTab" class="video-tabs">
            <!-- 视频测试标签页 -->
            <el-tab-pane label="视频测试" name="video">
              <div class="video-container" ref="videoContainerRef">
                <video
                  ref="videoRef"
                  class="video-player"
                  :src="videoUrl"
                  controls
                  @loadedmetadata="onVideoLoaded"
                  @play="onVideoPlay"
                  @pause="onVideoPause"
                />
                <canvas
                  v-if="detecting"
                  ref="canvasRef"
                  class="detection-overlay"
                />
                <div v-if="!videoUrl" class="video-placeholder">
                  <el-icon :size="40"><VideoPlay /></el-icon>
                  <p>请上传视频文件</p>
                </div>
                <div class="video-status-tags">
                  <el-tag v-if="videoUploaded" size="small" type="success">视频已加载</el-tag>
                  <el-tag v-if="backendAvailable && !usingMock" type="success" size="small" effect="plain">后端已连接</el-tag>
                  <el-tag v-else-if="usingMock" type="warning" size="small" effect="plain">模拟数据模式</el-tag>
                </div>
              </div>
            </el-tab-pane>

            <!-- 黑烟典型片段标签页 -->
            <el-tab-pane label="黑烟典型片段" name="clip">
              <div v-if="smokeVideoGenerating" class="video-clip-loading">
                <el-icon :size="32" class="is-loading"><Loading /></el-icon>
                <p>正在生成黑烟检测结果片段...</p>
              </div>

              <div v-else-if="smokeVideoUrl && !smokeVideoError" class="video-clip-container">
                <video
                  ref="smokeVideoRef"
                  class="video-clip-player"
                  :src="smokeVideoUrl"
                  controls
                  preload="metadata"
                  @error="onSmokeVideoError"
                  @loadeddata="onSmokeVideoLoaded"
                />
                <div class="video-clip-meta">
                  <span>最高等级时段：{{ smokeClipStart.toFixed(1) }}s - {{ smokeClipEnd.toFixed(1) }}s</span>
                  <span>时长：{{ smokeClipDuration.toFixed(1) }}s</span>
                </div>
              </div>

              <div v-else-if="smokeVideoUrl && smokeVideoError" class="video-clip-container video-clip-fallback">
                <el-icon :size="40" color="#909399"><VideoPlay /></el-icon>
                <p class="video-clip-name">{{ videoFileName }}黑烟典型片段</p>
                <div class="video-clip-meta">
                  <span>最高等级时段：{{ smokeClipStart.toFixed(1) }}s - {{ smokeClipEnd.toFixed(1) }}s</span>
                  <span>时长：{{ smokeClipDuration.toFixed(1) }}s</span>
                </div>
                <p class="video-clip-tip">视频编解码器浏览器不兼容，请直接访问服务器查看</p>
              </div>

              <div v-else class="video-clip-empty">
                <el-icon :size="36" color="#c0c4cc"><VideoPlay /></el-icon>
                <p>结束检测后自动生成</p>
              </div>
            </el-tab-pane>
          </el-tabs>
        </el-card>
      </div>
      <!-- 第 2 行：黑烟检测结果合并卡片 | 林格曼等级判定证据 -->
      <div class="grid-row grid-row-2">
        <el-card shadow="hover" class="grid-card merged-detect-card">
          <template #header>
            <div class="card-header">
              <span>黑烟检测结果</span>
              <el-tag size="small" type="info">
                共 {{ detectionList.length }} 条（最新在上；同 {{ MIN_CLIP_INTERVAL_SEC }}s 窗保留最高级）
              </el-tag>
            </div>
          </template>

          <div ref="mergedContainerRef" class="merged-scroll" @scroll="onMergedScroll">
            <div
              v-for="(item, index) in detectionList"
              :key="item.index"
              class="merged-row"
              :class="{ 'highlight-row': selectedIndex === index }"
              @click="selectDetection(index)"
            >
              <el-image
                :src="item.imageUrl"
                fit="contain"
                class="merged-thumb"
                :preview-src-list="[item.imageUrl]"
                :teleported="true"
                @click.stop
              >
                <template #error>
                  <div class="merged-thumb-placeholder">
                    <el-icon :size="20"><Picture /></el-icon>
                  </div>
                </template>
              </el-image>
              <span class="merged-time">{{ item.time }}</span>
              <el-tag type="info" class="merged-confidence">
                {{ item.confidence.toFixed(2) }}
              </el-tag>
              <el-tag
                :color="getRingelmannColor(item.level)"
                class="merged-level"
              >
                {{ item.levelLabel }}
              </el-tag>
              <div class="merged-right" @click.stop>
                <el-input
                  v-model="item.plate"
                  placeholder="未识别"
                  class="merged-plate"
                />
                <el-select
                  v-model="item.plateColor"
                  placeholder="颜色"
                  class="merged-plate-color"
                >
                  <el-option label="视频检测" value="视频检测" />
                  <el-option label="蓝" value="蓝" />
                  <el-option label="黄" value="黄" />
                  <el-option label="绿" value="绿" />
                  <el-option label="白" value="白" />
                  <el-option label="黑" value="黑" />
                </el-select>
                <el-checkbox v-model="item.includeReport">上报</el-checkbox>
              </div>
            </div>
          </div>
        </el-card>

        <el-card shadow="hover" class="grid-card evidence-card" v-if="evidenceClip">
          <template #header>
            <div class="card-header">
              <span>林格曼等级判定证据</span>
              <el-tag
                :color="getRingelmannColor(ringelmannLevel || evidenceClip.ringelmannLevel)"
                size="small"
              >
                判定为 {{ formatRingelmannLevel(ringelmannLevel || evidenceClip.ringelmannLevel) }} 级
              </el-tag>
            </div>
          </template>

          <el-image
            :src="evidenceClip.imageUrl || getEvidencePlaceholder(evidenceClip)"
            fit="contain"
            class="evidence-image"
            @click="onEvidenceImageClick"
          >
            <template #error>
              <div class="evidence-placeholder">
                <el-icon :size="24"><Picture /></el-icon>
                <span>证据帧加载失败</span>
              </div>
            </template>
          </el-image>
          <el-descriptions :column="2" border class="evidence-meta">
            <el-descriptions-item label="林格曼等级">
              <el-tag :color="getRingelmannColor(ringelmannLevel || evidenceClip.ringelmannLevel)">
                {{ formatRingelmannLevel(ringelmannLevel || evidenceClip.ringelmannLevel) }} 级
              </el-tag>
            </el-descriptions-item>
            <el-descriptions-item label="检测置信度">
              {{ evidenceClip.confidence.toFixed(2) }}
            </el-descriptions-item>
          </el-descriptions>
        </el-card>

        <!-- 无证据时占位 -->
        <el-card shadow="hover" class="grid-card evidence-card" v-else>
          <template #header>
            <div class="card-header">
              <span>林格曼等级判定证据</span>
              <el-tag type="info">待检测</el-tag>
            </div>
          </template>
          <div class="evidence-empty">
            <el-icon :size="48" color="#c0c4cc"><Picture /></el-icon>
            <p>检测完成后自动显示</p>
          </div>
        </el-card>
      </div>

      <!-- 第 3 行：检测结果统计（通栏） -->
      <div class="grid-row grid-row-3">
        <el-card shadow="hover" class="grid-card result-card result-card-full">
          <template #header>
            <div class="card-header">
              <span>检测结果</span>
              <el-tag
                v-if="detecting"
                size="small"
                type="warning"
                effect="light"
              >
                <span class="live-dot"></span>
                检测中
              </el-tag>
            </div>
          </template>

          <el-descriptions :column="3" border size="small">
            <el-descriptions-item label="检测状态">
              <el-tag :type="statusTagType" size="small">{{ statusText }}</el-tag>
            </el-descriptions-item>
            <el-descriptions-item label="检测帧数">{{ totalFrames }}</el-descriptions-item>
            <el-descriptions-item label="检出黑烟帧">{{ smokeFrames }}</el-descriptions-item>
            <el-descriptions-item label="视频帧率">{{ formatFps(videoFps) }}</el-descriptions-item>
            <el-descriptions-item label="推理帧率">{{ formatFps(detectFps) }}</el-descriptions-item>
            <el-descriptions-item label="推理速度">{{ formatFps(fps) }}</el-descriptions-item>
            <el-descriptions-item label="林格曼等级">
              <el-tag
                v-if="ringelmannLevel > 0"
                :color="getRingelmannColor(ringelmannLevel)"
                size="small"
              >
                {{ formatRingelmannLevel(ringelmannLevel) }} 级
              </el-tag>
              <span v-else>-</span>
            </el-descriptions-item>
            <el-descriptions-item label="可判读">
              <el-tag
                v-if="readabilityStatus"
                :type="getReadabilityTagType(readabilityStatus)"
                size="small"
                effect="plain"
              >
                {{ readabilityLabel || readabilityText(readabilityStatus) }}
              </el-tag>
              <span v-else>-</span>
            </el-descriptions-item>
            <el-descriptions-item
              v-if="detectStartTime"
              label="检测时长"
            >
              {{ formatDuration(detectionDuration) }}
            </el-descriptions-item>
            <el-descriptions-item
              v-if="detecting || detectCompleted"
              label="检测进度"
              :span="3"
            >
              <el-progress
                :percentage="Math.round(detectionProgress * 100)"
                :status="detectCompleted ? 'success' : ''"
                :stroke-width="14"
              />
            </el-descriptions-item>
          </el-descriptions>
          <el-alert
            v-if="readabilityStatus === 'unreadable'"
            class="mt12"
            type="error"
            :closable="false"
            show-icon
            :title="UNREADABLE_NOTICE"
          />
          <el-alert
            v-else-if="readabilityStatus === 'limited'"
            class="mt12"
            type="warning"
            :closable="false"
            show-icon
            title="画面质量受限，识别结果仅供参考，建议结合人工判读。"
          />
        </el-card>
      </div>
    </div>

    <!-- 上报确认弹窗 -->
    <el-dialog v-model="reportDialogVisible" title="上报确认" width="700px" align-center class="report-dialog">
      <el-form :model="reportForm" label-width="140px" size="small">
        <el-divider content-position="left">上报内容清单</el-divider>
        <el-form-item label="图片数量">{{ smokeClips.length }} 张</el-form-item>
        <el-form-item label="视频信息">
          {{ videoFileName }} ({{ videoDuration }}秒)
        </el-form-item>

        <el-divider content-position="left">JSON 表单预览</el-divider>
        <el-form-item label="受理编码">
          <el-input v-model="reportForm.InspectionNum" placeholder="受理编码" />
        </el-form-item>
        <el-form-item label="检测站编码">
          <el-input v-model="reportForm.StationCode" placeholder="检测站编码" />
        </el-form-item>
        <el-row :gutter="10">
          <el-col :span="12">
            <el-form-item label="车牌号码">
              <el-input v-model="reportForm.VLPN" placeholder="车牌号码" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="车牌颜色">
              <el-select v-model="reportForm.VLPNColor" placeholder="车牌颜色">
                <el-option label="视频检测" value="视频检测" />
                <el-option label="蓝色" value="01" />
                <el-option label="黄色" value="02" />
                <el-option label="黑色" value="03" />
                <el-option label="白色" value="04" />
                <el-option label="绿色" value="05" />
              </el-select>
            </el-form-item>
          </el-col>
        </el-row>
        <el-form-item label="车架号(VIN)">
          <el-input v-model="reportForm.VIN" placeholder="车架号" />
        </el-form-item>
        <el-row :gutter="10">
          <el-col :span="8">
            <el-form-item label="排放结果1">
              <el-input-number v-model="reportForm.ER1" :precision="2" :controls="false" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="排放结果2">
              <el-input-number v-model="reportForm.ER2" :precision="2" :controls="false" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="排放结果3">
              <el-input-number v-model="reportForm.ER3" :precision="2" :controls="false" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="10">
          <el-col :span="8">
            <el-form-item label="平均结果">
              <el-input-number v-model="reportForm.ERA" :precision="2" :controls="false" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="排放限值">
              <el-input-number v-model="reportForm.EL" :precision="2" :controls="false" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="排放判定">
              <el-select v-model="reportForm.ED">
                <el-option label="合格" :value="1" />
                <el-option label="不合格" :value="0" />
              </el-select>
            </el-form-item>
          </el-col>
        </el-row>
        <el-form-item label="林格曼等级">
          <el-tag :color="getRingelmannColor(ringelmannLevel)">
            {{ formatRingelmannLevel(ringelmannLevel) }} 级
          </el-tag>
        </el-form-item>
      </el-form>

      <template #footer>
        <el-button @click="reportDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="reportStatus === 'uploading'" @click="submitReport">
          确认上报
        </el-button>
      </template>
    </el-dialog>

    <!-- 上报记录弹窗 -->
    <el-dialog v-model="reportHistoryDialogVisible" title="上报记录" width="860px" align-center class="report-history-dialog">
      <el-table :data="reportHistoryList" v-loading="reportHistoryLoading" stripe empty-text="暂无上报记录">
        <el-table-column prop="detectTime" label="上报时间" width="180" />
        <el-table-column label="林格曼等级" width="120" align="center">
          <template #default="{ row }">
            <el-tag :color="getRingelmannColor(row.ringelmannLevel)" effect="dark">
              {{ formatRingelmannLevel(row.ringelmannLevel) }} 级
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="100" align="center">
          <template #default="{ row }">
            <el-tag :type="row.reportStatus === 'success' || row.status === '成功' ? 'success' : 'danger'" effect="light">
              {{ row.status || (row.reportStatus === 'success' ? '成功' : '失败') }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="详情" min-width="220">
          <template #default="{ row }">
            {{ (row.reportData?.VLPN || row.vlpn || '无车牌') }}
            -
            {{ row.reportData?.InspectionNum || '无编号' }}
          </template>
        </el-table-column>
        <el-table-column label="操作" width="100" fixed="right">
          <template #default="{ row }">
            <el-button type="primary" link size="small" @click="viewReportDetail(row)">
              查看详情
            </el-button>
          </template>
        </el-table-column>
      </el-table>
      <template #footer>
        <el-button @click="reportHistoryDialogVisible = false">关闭</el-button>
        <el-button type="primary" @click="fetchReportHistory">刷新</el-button>
      </template>
    </el-dialog>

    <!-- 从服务器选择视频 -->
    <el-dialog
      v-model="serverPickVisible"
      title="从服务器选择视频"
      width="780px"
      align-center
      destroy-on-close
    >
      <el-alert
        :type="serverUsbHint ? 'warning' : 'info'"
        :closable="false"
        show-icon
        class="server-pick-tip"
        :title="serverUsbHint || 'U 盘请插在 GPU 服务器上，点「刷新」会自动挂载并列出「U盘·卷名」。也可把视频拷到服务器 inbox/。'"
      />
      <div class="server-pick-toolbar">
        <span>盘符：</span>
        <el-select
          v-model="serverPickRoot"
          style="width: 280px"
          @change="onServerRootChange"
        >
          <el-option
            v-for="r in serverPickRoots"
            :key="r.id"
            :label="r.label"
            :value="r.id"
          />
        </el-select>
        <el-button :loading="serverPickLoading" @click="loadServerVideoList">刷新</el-button>
        <el-button
          type="warning"
          plain
          :loading="serverRemountLoading"
          @click="fixUsbCharset"
        >
          修复中文名
        </el-button>
      </div>
      <div class="server-pick-crumb">
        <el-button link type="primary" @click="enterServerPath('')">根目录</el-button>
        <template v-for="(seg, idx) in serverPathSegments" :key="idx">
          <span class="crumb-sep">/</span>
          <el-button link type="primary" @click="enterServerPath(serverPathSegments.slice(0, idx + 1).join('/'))">
            {{ seg }}
          </el-button>
        </template>
        <el-button
          v-if="serverPickPath"
          link
          @click="enterServerPath(serverPickParentPath)"
        >
          上级
        </el-button>
      </div>
      <el-table
        :data="serverPickEntries"
        v-loading="serverPickLoading"
        height="360"
        stripe
        highlight-current-row
        empty-text="该目录下暂无文件夹或视频"
        @row-click="onServerPickRow"
      >
        <el-table-column label="名称" min-width="280" show-overflow-tooltip>
          <template #default="{ row }">
            <span v-if="row.kind === 'dir'" class="entry-dir">📁 {{ row.name }}</span>
            <span v-else>🎬 {{ row.name }}</span>
          </template>
        </el-table-column>
        <el-table-column label="大小(MB)" width="100" align="right">
          <template #default="{ row }">
            {{ row.kind === 'dir' ? '—' : row.sizeMb }}
          </template>
        </el-table-column>
        <el-table-column prop="mtime" label="修改时间" width="170" />
        <el-table-column label="操作" width="100" fixed="right">
          <template #default="{ row }">
            <el-button
              v-if="row.kind === 'dir'"
              type="primary"
              link
              size="small"
              @click.stop="enterServerPath(row.path)"
            >
              打开
            </el-button>
            <el-button
              v-else
              type="primary"
              link
              size="small"
              @click.stop="confirmServerPick(row)"
            >
              选择
            </el-button>
          </template>
        </el-table-column>
      </el-table>
      <template #footer>
        <el-button @click="serverPickVisible = false">取消</el-button>
      </template>
    </el-dialog>

    <!-- 上报详情弹窗（与上报复核页共用） -->
    <ReportDetailDialog
      v-model="reportDetailDialogVisible"
      :record="currentReportDetail"
    />

    <!-- 全局唯一图片预览查看器 -->
    <el-image-viewer
      v-if="previewVisible"
      :url-list="previewList"
      :initial-index="0"
      :hide-on-click-modal="true"
      @close="previewVisible = false"
    />

  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted, onActivated, onDeactivated, nextTick, watch } from 'vue'
import {
  Upload, VideoPlay, VideoPause, Picture, Loading, Document, FolderChecked, RefreshLeft
} from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import {
  uploadVideo, startDetect as apiStartDetect,
  stopDetect as apiStopDetect, pauseDetect as apiPauseDetect,
  resumeDetect as apiResumeDetect, getDetectStatus, getDetectResult,
  getSmokeFrames, getEvidenceFrames, submitReport as apiSubmitReport,
  mockApi, isBackendAvailable, getClipVideoUrl,
  savePlateInfo as apiSavePlateInfo,
  extractPlateFromVideo,
  listServerVideoRoots, listServerVideos, selectServerVideo, remountUsbUtf8,
  type ServerPickEntry
} from '@/api/black-smoke/video-test'
import { getReportHistory, getReportDetailNormalized } from '@/api/black-smoke/report-review'
import { getRuntimeFeatures } from '@/api/black-smoke/system-config'
import { useDetectLine } from '@/composables/useDetectLine'
import ReportDetailDialog from '@/components/black-smoke/ReportDetailDialog/index.vue'

const { currentLine } = useDetectLine()
import { detectionWebSocket } from '@/utils/black-smoke/websocket'
import {
  getRingelmannTagType, getRingelmannColor, formatRingelmannLevel,
  formatDuration, formatDateTime, formatTimeOnly, getPlateColorText, toVlpnColorCode, fromVlpnColorCode
} from '@/utils/black-smoke/format'
import {
  UNREADABLE_NOTICE, readabilityText, getReadabilityTagType, applyReadabilityFromPayload
} from '@/utils/black-smoke/readability'
import type { SmokeClip, ReportData } from '@/types/black-smoke/common'

// === 视频相关 ===
const plateRecognitionEnabled = ref(false)
const videoRef = ref<HTMLVideoElement>()
const videoContainerRef = ref<HTMLDivElement>()
const canvasRef = ref<HTMLCanvasElement>()
const mergedContainerRef = ref<HTMLDivElement>()
const videoUrl = ref('')
const videoFileName = ref('')
const videoDuration = ref(0)
const videoPlaying = ref(false)
const videoUploaded = ref(false)
const videoFile = ref<File | null>(null)
/** 远程上传进行中（本地预览已出但服务器尚未落盘时为 true） */
const uploading = ref(false)
/** 上传进度 0～100；配合 uploadPhase 显示「传字节 / 服务器处理」 */
const uploadProgress = ref(0)
const uploadPhase = ref<'idle' | 'sending' | 'processing' | 'done'>('idle')
/** 单飞上传：避免「提前点开始检测」再开第二个 task，导致 OCR/上报车牌错位 */
let uploadInFlight: (Promise<string> & { abort?: () => void }) | null = null
let uploadGeneration = 0
/** 识牌单飞 + 重置作废：generation 变化后丢弃迟到结果并关闭提示 */
let ocrGeneration = 0
let ocrInFlightTid = ''
let ocrTip: { close: () => void } | null = null
let ocrAbort: AbortController | null = null

function invalidateInFlightWork(reason = 'reset') {
  uploadGeneration += 1
  ocrGeneration += 1
  ocrInFlightTid = ''
  // 真正中断网络层：上传 XHR + OCR fetch，避免后台继续跑完再触发后续
  try {
    uploadInFlight?.abort?.()
  } catch {
    /* ignore */
  }
  uploadInFlight = null
  if (ocrAbort) {
    try {
      ocrAbort.abort()
    } catch {
      /* ignore */
    }
    ocrAbort = null
  }
  if (ocrTip) {
    try {
      ocrTip.close()
    } catch {
      /* ignore */
    }
    ocrTip = null
  }
  uploading.value = false
  uploadPhase.value = 'idle'
  uploadProgress.value = 0
  console.info(`[视频测试] 已打断上传/识牌及后续链路 (${reason})`)
}

/**
 * 本机已选文件，或服务器选片已拿到 taskId，且未在上传/检测中，即可开始检测。
 */
const canStartDetect = computed(
  () =>
    (!!videoFile.value || (!!videoUploaded.value && !!taskId.value)) &&
    !!videoUrl.value &&
    !detecting.value &&
    !uploading.value &&
    !resetting.value
)

/** 服务器选片 */
const serverPickVisible = ref(false)
const serverPickLoading = ref(false)
const serverPickRoots = ref<{ id: string; label: string }[]>([])
const serverPickRoot = ref('inbox')
/** 当前在根目录下的相对子路径，如 videos/2024 */
const serverPickPath = ref('')
const serverPickEntries = ref<ServerPickEntry[]>([])
const serverUsbHint = ref('')
const serverRemountLoading = ref(false)
/** 面包屑路径段 */
const serverPathSegments = computed(() =>
  serverPickPath.value ? serverPickPath.value.split('/').filter(Boolean) : []
)
const serverPickParentPath = computed(() => {
  const parts = serverPathSegments.value
  return parts.length ? parts.slice(0, -1).join('/') : ''
})

const uploadHintText = computed(() => {
  if (uploading.value) {
    if (uploadPhase.value === 'processing') {
      return `正在上传到服务器… ${uploadProgress.value}%（服务器处理中）`
    }
    return `正在上传到服务器… ${uploadProgress.value}%`
  }
  if (videoUrl.value && !videoUploaded.value) {
    return '仅本地预览，尚未上传成功；点「开始检测」将自动重试上传'
  }
  if (videoUploaded.value && taskId.value) return ''
  return ''
})

const startDetectHint = computed(() => {
  if (canStartDetect.value) return '开始检测'
  if (!videoFile.value && !(videoUploaded.value && taskId.value)) {
    return '请先上传视频，或从服务器选择'
  }
  if (uploading.value) return '请等待上传完成'
  if (detecting.value) return '检测进行中'
  return '暂不可开始检测'
})

// === 合并标签页 ===
const mergedTab = ref<'video' | 'clip'>('video')
const selectedIndex = ref(-1)
const lastSelectIndex = ref(-1)
const autoScroll = ref(true)

// === 黑烟典型视频片段 ===
const smokeVideoRef = ref<HTMLVideoElement>()
const smokeVideoUrl = ref('')
const smokeVideoGenerating = ref(false)
const smokeClipStart = ref(0)
const smokeClipEnd = ref(0)
const smokeClipDuration = ref(0)

// === 检测相关 ===
const detecting = ref(false)
const startingDetect = ref(false)
const detectPaused = ref(false)
const pausingDetect = ref(false)
const detectCompleted = ref(false)
const backendTaskStatus = ref('') // starting / running / paused / completed / error
const modelLoading = ref(false)
const detectionProgress = ref(0)
const detectStartTime = ref<Date | null>(null)
const detectEndTime = ref<Date | null>(null)
const detectionDuration = ref(0)
const totalFrames = ref(0)
const smokeFrames = ref(0)
/** 推理速度：实测推理吞吐（帧/秒） */
const fps = ref(0)
/** 视频源帧率 */
const videoFps = ref(0)
/** YOLO 配置目标推理帧率 */
const detectFps = ref(0)
const videoNaturalFps = ref(25)
const ringelmannLevel = ref(0)

function formatFps(v: number | string | null | undefined): string {
  const n = Number(v)
  if (!Number.isFinite(n) || n <= 0) return '-'
  return `${n % 1 === 0 ? n.toFixed(0) : n.toFixed(1)} FPS`
}

function applyFpsFields(src: any) {
  if (!src || typeof src !== 'object') return
  const vf = src.video_fps ?? src.videoFps
  const inf = src.infer_fps ?? src.inferFps
  const det = src.detect_fps ?? src.detectFps
  if (vf != null && Number(vf) > 0) {
    videoFps.value = Number(vf)
    videoNaturalFps.value = Number(vf)
  }
  if (det != null && Number(det) > 0) {
    detectFps.value = Number(det)
  }
  // 推理速度优先用实测 infer_fps；没有实测时暂用配置目标值
  if (inf != null && Number(inf) > 0) {
    fps.value = Number(inf)
  } else if (det != null && Number(det) > 0 && fps.value <= 0) {
    fps.value = Number(det)
  }
}
const readabilityStatus = ref('')
const readabilityLabel = ref('')
const smokeClips = ref<SmokeClip[]>([])
const evidenceClipsData = ref<SmokeClip[]>([])
const latestDetectedImage = ref<{ url: string; confidence: number; timestamp: string } | null>(null)
const latestImageSlots = ref<string[]>(['', ''])
const latestImageOpacity = ref<number[]>([0, 0])
const activeSlot = ref(0)
let latestImageSwitchId = 0

// === 全局唯一图片预览 ===
const previewVisible = ref(false)
const previewList = ref<string[]>([])

function onLatestImageClick(src: string) {
  if (!src) return
  previewList.value = [src]
  previewVisible.value = true
}

function onEvidenceImageClick() {
  const url = evidenceClip.value?.imageUrl
  if (!url) return
  previewList.value = [url]
  previewVisible.value = true
}

const taskId = ref('')
const videoPlaybackRate = ref(1.0)

// === 实时检测框（640x640坐标） ===
const latestBoxes = ref<{ boxes: number[][]; scores: number[]; frameIdx: number }>({
  boxes: [], scores: [], frameIdx: -1
})
const resultVideoUrl = ref('')
const smokeVideoError = ref(false)
const currentVideoSrc = computed(() => {
  if (detectCompleted.value && resultVideoUrl.value) {
    return resultVideoUrl.value
  }
  return videoUrl.value
})

// === 后端状态 ===
const backendAvailable = ref(false)
const usingMock = ref(false)
const wsConnected = ref(false)

// === 上报相关 ===
const reportDialogVisible = ref(false)
const reportStatus = ref<'pending' | 'uploading' | 'success' | 'failed'>('pending')
const reportForm = ref<ReportData>(createDefaultReport())

// === 上报记录相关 ===
const reportHistoryDialogVisible = ref(false)
const reportDetailDialogVisible = ref(false)
const reportHistoryList = ref<any[]>([])
const reportHistoryLoading = ref(false)
const currentReportDetail = ref<any>(null)

// === 自动/人工上报开关 ===
const autoReport = ref(false)

// === 车牌信息 ===
const mode = 'video' as const
const plateNumber = ref('')
const plateColor = ref('视频检测')
/** 上报/程序回填车牌时跳过 input@change 自动保存，避免误弹「保存失败」 */
let suppressPlateAutoSave = false

async function handleSavePlate(opts: { silent?: boolean } = {}) {
  if (!plateNumber.value.trim()) {
    if (!opts.silent) ElMessage.warning('请输入车牌号')
    return
  }
  // 必须带当前 taskId，禁止把本次车牌同步到其它历史视频任务
  const res = await apiSavePlateInfo(
    mode,
    plateNumber.value.trim(),
    plateColor.value,
    taskId.value || undefined,
  )
  if (res.code === 0) {
    if (!opts.silent) ElMessage.success('车牌信息已保存')
    detectionList.value.forEach(item => {
      item.plate = plateNumber.value.trim()
      item.plateColor = plateColor.value
    })
  } else if (!opts.silent) {
    ElMessage.error(res.msg || '保存失败')
  }
}

async function loadPlateInfo() {
  // 视频测试进入页面：车牌号默认空，颜色默认「视频检测」
  // 不再从 plate_video.json 回填历史车牌/颜色
  suppressPlateAutoSave = true
  plateNumber.value = ''
  plateColor.value = '视频检测'
  detectionList.value.forEach(item => {
    item.plateColor = plateColor.value
  })
  await nextTick()
  suppressPlateAutoSave = false
}

function savePlateInfo() {
  if (suppressPlateAutoSave) return
  if (plateNumber.value.trim()) {
    handleSavePlate()
  }
}

// === 定时器 ===
let detectTimer: ReturnType<typeof setInterval> | null = null
let durationTimer: ReturnType<typeof setInterval> | null = null
let canvasAnimId: number | null = null
const RESULT_CARD_RENDER_DELAY_MS = 800
let resultCardRenderTimer: number | null = null

/** 最新在顶部：自动滚回列表顶部 */
function scrollMergedToLatest() {
  if (!autoScroll.value) return
  nextTick(() => {
    requestAnimationFrame(() => {
      const container = mergedContainerRef.value
      if (container && autoScroll.value) {
        container.scrollTop = 0
      }
    })
  })
}

function clearResultCardRenderTimer() {
  if (resultCardRenderTimer === null) return
  window.clearTimeout(resultCardRenderTimer)
  resultCardRenderTimer = null
}

function scheduleResultCardRender() {
  if (resultCardRenderTimer !== null) return

  resultCardRenderTimer = window.setTimeout(() => {
    resultCardRenderTimer = null
    syncDetectionList()

    if (smokeClips.value.length > 0) {
      selectedIndex.value = 0
    }
    scrollMergedToLatest()
  }, RESULT_CARD_RENDER_DELAY_MS)
}

// === 自动滚动到最新黑烟帧并联动 ===
watch(() => smokeClips.value.length, (clipCount) => {
  if (clipCount === 0) {
    clearResultCardRenderTimer()
    syncDetectionList()
    selectedIndex.value = 0
    return
  }

  // smokeClips 已按时间倒序：下标 0 为最新
  const latestClip = smokeClips.value[0]
  if (latestClip?.imageUrl) {
    replaceLatestResult(latestClip)
  }

  // 卡片按800ms批量提交，避免每个检测帧都触发整表重绘。
  scheduleResultCardRender()
}, { flush: 'post' })

/** 合并容器滚动：靠近顶部则继续跟最新；用户上滑浏览历史时暂停自动跳转 */
function onMergedScroll() {
  const el = mergedContainerRef.value
  if (!el) return
  autoScroll.value = el.scrollTop < 20
}

// === 计算属性 ===
const statusText = computed(() => {
  if (detecting.value) {
    if (modelLoading.value || backendTaskStatus.value === 'starting') return '加载模型中'
    if (detectPaused.value || backendTaskStatus.value === 'paused') return '已暂停'
    if (backendTaskStatus.value === 'running') return '检测中'
    return '检测中'
  }
  if (detectCompleted.value) return '已完成'
  if (backendTaskStatus.value === 'error') return '检测失败'
  return '待检测'
})

const statusTagType = computed<'info' | 'warning' | 'success' | 'danger'>(() => {
  if (detecting.value) return 'warning'
  if (detectCompleted.value) return 'success'
  return 'info'
})

const reportStatusText = computed(() => {
  const map: Record<string, string> = {
    uploading: '上报中...',
    success: `上报成功 ${formatDateTime(new Date())}`,
    failed: '上报失败，请重试'
  }
  return map[reportStatus.value] || ''
})

const reportAlertType = computed<'info' | 'success' | 'warning' | 'error'>(() => {
  const map: Record<string, 'info' | 'success' | 'warning' | 'error'> = {
    uploading: 'info',
    success: 'success',
    failed: 'error'
  }
  return map[reportStatus.value] || 'info'
})

const previewImageList = computed(() => {
  return smokeClips.value
    .filter(c => c.imageUrl)
    .map(c => c.imageUrl)
})

/** 检测结果详情列表 - 从 smokeClips 派生，支持联动 */
interface DetectionItem {
  index: number
  time: string
  confidence: number
  level: number
  levelLabel: string
  plate: string
  plateColor: string
  includeReport: boolean
  imageUrl: string
}

const detectionList = ref<DetectionItem[]>([])

/**
 * 列表展示抽稀间隔（秒）：推理帧率很高时，0.5s 内会刷出大量近重复帧。
 * 方案：按时间窗合并，窗内只保留林格曼最高（同级比置信度），取消条数上限；展示最新在上。
 * 推理仍按配置帧率跑，只影响页面列表，不降检测能力。
 */
const MIN_CLIP_INTERVAL_SEC = 0.5

function clipRank(clip: SmokeClip): number {
  // 等级优先，其次置信度
  return Number(clip.ringelmannLevel || 0) * 1000 + Number(clip.confidence || 0)
}

/** 时间窗抽稀 + 最新在前；无条数上限 */
function thinSmokeClipsForDisplay(
  clips: SmokeClip[],
  minIntervalSec = MIN_CLIP_INTERVAL_SEC
): SmokeClip[] {
  if (!clips.length) return []
  if (minIntervalSec <= 0) {
    return [...clips].sort(
      (a, b) => Number(b.timestamp || 0) - Number(a.timestamp || 0)
    )
  }
  const ordered = [...clips].sort(
    (a, b) => Number(a.timestamp || 0) - Number(b.timestamp || 0)
  )
  const kept: SmokeClip[] = []
  let windowStart = Number(ordered[0].timestamp || 0)
  let best = ordered[0]
  for (let i = 1; i < ordered.length; i++) {
    const clip = ordered[i]
    const ts = Number(clip.timestamp || 0)
    if (ts - windowStart < minIntervalSec) {
      if (clipRank(clip) > clipRank(best)) best = clip
    } else {
      kept.push(best)
      windowStart = ts
      best = clip
    }
  }
  kept.push(best)
  // 最新检测在顶部
  return kept.sort((a, b) => Number(b.timestamp || 0) - Number(a.timestamp || 0))
}

/** 写入检测片段（时间窗抽稀、最新在上），再同步列表 */
function commitSmokeClips(next: SmokeClip[]) {
  smokeClips.value = thinSmokeClipsForDisplay(next, MIN_CLIP_INTERVAL_SEC)
  syncDetectionList()
}

function pushSmokeClip(clip: SmokeClip) {
  const exists = smokeClips.value.some(
    c => c.id === clip.id || (c.imageUrl && clip.imageUrl && c.imageUrl === clip.imageUrl)
  )
  if (exists) return
  commitSmokeClips([...smokeClips.value, clip])
}

/** 同步 smokeClips 到 detectionList（保留用户编辑的 plate/plateColor/includeReport） */
function syncDetectionList() {
  const existingMap = new Map(
    detectionList.value.map(item => [item.imageUrl || `idx_${item.index}`, item])
  )
  const currentPlate = plateNumber.value || '未识别'
  const currentPlateColor = plateColor.value || '视频检测'
  detectionList.value = smokeClips.value.map((clip, index) => {
    const existing = existingMap.get(clip.imageUrl) || existingMap.get(`idx_${index}`)
    return {
      index,
      time: `${Number(clip.timestamp || 0).toFixed(1)}s`,
      confidence: clip.confidence,
      level: clip.ringelmannLevel || 0,
      levelLabel: `${formatRingelmannLevel(clip.ringelmannLevel || 0)}级`,
      plate: existing?.plate || currentPlate,
      plateColor: existing?.plateColor || currentPlateColor,
      includeReport: existing?.includeReport ?? true,
      imageUrl: clip.imageUrl
    }
  })
}

function pickHighestEvidence(clips: SmokeClip[]): SmokeClip | null {
  if (clips.length === 0) return null
  // 修复：等级按数值降序，同级时保留时间最早的一帧。
  return [...clips].sort((a, b) => {
    const levelDiff = Number(b.ringelmannLevel || 0) - Number(a.ringelmannLevel || 0)
    if (levelDiff !== 0) return levelDiff
    return Number(a.timestamp || 0) - Number(b.timestamp || 0)
  })[0]
}

function setHighestEvidence(clips: SmokeClip[]) {
  const highest = pickHighestEvidence(clips)
  evidenceClipsData.value = highest ? [highest] : []
}

/** 证据帧：后端数据优先，且始终只展示最高等级的一帧 */
const evidenceClip = computed(() => {
  // 修复：普通结果帧只有红框，禁止作为林格曼证据帧回退显示。
  return pickHighestEvidence(evidenceClipsData.value)
})

async function loadRuntimeFeatures() {
  try {
    const res = await getRuntimeFeatures()
    plateRecognitionEnabled.value = !!(res?.data?.plateRecognitionEnabled)
  } catch {
    plateRecognitionEnabled.value = false
  }
  return plateRecognitionEnabled.value
}

// === 生命周期 ===
onMounted(async () => {
  backendAvailable.value = await isBackendAvailable()
  if (!backendAvailable.value) {
    usingMock.value = false
    ElMessage.warning('后端未连接，请先启动服务后再演示（已禁用模拟数据）')
  }
  await loadRuntimeFeatures()
  // 加载已保存的车牌信息
  loadPlateInfo()
})

// keep-alive 激活时：重新读功能开关；若正在检测则重连 WebSocket
onActivated(async () => {
  await loadRuntimeFeatures()
  if (detecting.value && taskId.value) {
    detectionWebSocket.connect(taskId.value)
    detectionWebSocket.on('progress', handleWsProgress)
    detectionWebSocket.on('frame_detected', handleWsFrame)
    detectionWebSocket.on('evidence_frame', handleWsEvidenceFrame)
    detectionWebSocket.on('completed', handleWsCompleted)
    detectionWebSocket.on('error', handleWsError)
    wsConnected.value = true
    if (!detectTimer) {
      detectTimer = setInterval(pollVideoDetectStatus, 1000)
    }
  }
})

// keep-alive 停用时：清理定时器和WebSocket（保留状态数据）
onDeactivated(() => {
  detectionWebSocket.disconnect()
  wsConnected.value = false
  if (detectTimer) {
    clearInterval(detectTimer)
    detectTimer = null
  }
  if (canvasAnimId) {
    cancelAnimationFrame(canvasAnimId)
    canvasAnimId = null
  }
})

onUnmounted(() => {
  detectionWebSocket.disconnect()
  if (detectTimer) clearInterval(detectTimer)
  if (canvasAnimId) cancelAnimationFrame(canvasAnimId)
  clearResultCardRenderTimer()
  clearLatestResult()
  if (videoUrl.value) URL.revokeObjectURL(videoUrl.value)
  if (smokeVideoUrl.value) URL.revokeObjectURL(smokeVideoUrl.value)
})

// === 方法 ===
function createDefaultReport(): ReportData {
  const now = new Date()
  return {
    InspectionNum: `INS_${now.getTime()}`,
    StationCode: '44060501',
    VLPN: '',
    VLPNColor: '视频检测',
    VIN: '',
    CheckTime: formatDateTime(now),
    DetectStartTime: formatDateTime(now),
    DetectEndTime: formatDateTime(now),
    LPSItem: 1,
    ER1: 0,
    ER2: 0,
    ER3: 0,
    ERA: 0,
    EL: 1.0,
    ED: 1,
    RingelmannLevel: 0,
    Flow_K: 0
  }
}

const resetting = ref(false)

async function resetAll() {
  if (resetting.value) return
  resetting.value = true

  try {
    // 先作废进行中的上传/识牌，再停检测；迟到回调一律丢弃
    const stopTid = taskId.value
    invalidateInFlightWork('reset')

    if (stopTid && backendAvailable.value && !usingMock.value) {
      await apiStopDetect(stopTid, false).catch(() => null)
    }
    detectionWebSocket.disconnect()
    wsConnected.value = false

    if (detectTimer) {
      clearInterval(detectTimer)
      detectTimer = null
    }
    if (durationTimer) {
      clearInterval(durationTimer)
      durationTimer = null
    }
    if (canvasAnimId) {
      cancelAnimationFrame(canvasAnimId)
      canvasAnimId = null
    }

    detecting.value = false
    startingDetect.value = false
    detectPaused.value = false
    pausingDetect.value = false
    detectCompleted.value = false
    detectionProgress.value = 0
    backendTaskStatus.value = ''
    modelLoading.value = false
    detectStartTime.value = null
    detectEndTime.value = null
    detectionDuration.value = 0
    smokeFrames.value = 0
    totalFrames.value = 0
    fps.value = 0
    videoFps.value = 0
    detectFps.value = 0
    videoNaturalFps.value = 25
    resultVideoUrl.value = ''
    latestBoxes.value = { boxes: [], scores: [], frameIdx: -1 }
    smokeClips.value = []
    evidenceClipsData.value = []
    detectionList.value = []
    selectedIndex.value = -1
    mergedTab.value = 'video'
    reportStatus.value = 'pending'
    ringelmannLevel.value = 0
    readabilityStatus.value = ''
    readabilityLabel.value = ''
    smokeClipStart.value = 0
    smokeClipEnd.value = 0
    smokeClipDuration.value = 0
    smokeVideoError.value = false
    smokeVideoGenerating.value = false
    clearLatestResult()
    videoUploaded.value = false
    taskId.value = ''
    plateNumber.value = ''
    plateColor.value = '视频检测'
    videoFile.value = null
    videoFileName.value = ''
    videoDuration.value = 0
    videoPlaybackRate.value = 1

    if (smokeVideoUrl.value) {
      URL.revokeObjectURL(smokeVideoUrl.value)
      smokeVideoUrl.value = ''
    }
    if (resultVideoUrl.value) {
      URL.revokeObjectURL(resultVideoUrl.value)
      resultVideoUrl.value = ''
    }
    if (videoUrl.value) {
      URL.revokeObjectURL(videoUrl.value)
      videoUrl.value = ''
    }
    if (videoRef.value) {
      videoRef.value.pause()
      videoRef.value.removeAttribute('src')
      videoRef.value.load()
    }

    ElMessage.success('已重置：上传/识牌/检测均已打断')
  } catch (e) {
    console.error('重置失败:', e)
    ElMessage.error(e instanceof Error ? e.message : '重置失败')
  } finally {
    resetting.value = false
  }
}

async function handleUpload(options: any) {
  const file = options.file as File
  videoFile.value = file
  videoFileName.value = file.name
  // 新选片：作废并中断上一轮上传/OCR，再开本轮
  try {
    uploadInFlight?.abort?.()
  } catch {
    /* ignore */
  }
  if (ocrAbort) {
    try {
      ocrAbort.abort()
    } catch {
      /* ignore */
    }
    ocrAbort = null
  }
  ocrInFlightTid = ''
  ocrGeneration += 1
  const gen = ++uploadGeneration

  // 清理所有旧的定时器和动画
  if (detectTimer) {
    clearInterval(detectTimer)
    detectTimer = null
  }
  if (durationTimer) {
    clearInterval(durationTimer)
    durationTimer = null
  }
  if (canvasAnimId) {
    cancelAnimationFrame(canvasAnimId)
    canvasAnimId = null
  }

  // 清理旧的检测状态
  detecting.value = false
  startingDetect.value = false
  detectPaused.value = false
  pausingDetect.value = false
  detectCompleted.value = false
  detectionProgress.value = 0
  detectStartTime.value = null
  detectEndTime.value = null
  detectionDuration.value = 0
  smokeFrames.value = 0
  resultVideoUrl.value = ''
  latestBoxes.value = { boxes: [], scores: [], frameIdx: -1 }
  smokeClips.value = []
  evidenceClipsData.value = []
  reportStatus.value = 'pending'
  ringelmannLevel.value = 0
  readabilityStatus.value = ''
  readabilityLabel.value = ''
  smokeClipStart.value = 0
  smokeClipEnd.value = 0
  smokeClipDuration.value = 0
  smokeVideoError.value = false
  smokeVideoGenerating.value = false
  totalFrames.value = 0
  clearLatestResult()
  videoUploaded.value = false
  taskId.value = ''
  wsConnected.value = false
  // 新视频清空车牌号，颜色回到默认「视频检测」
  plateNumber.value = ''
  plateColor.value = '视频检测'

  // 清理旧的黑烟典型片段视频
  if (smokeVideoUrl.value) {
    URL.revokeObjectURL(smokeVideoUrl.value)
    smokeVideoUrl.value = ''
  }

  if (resultVideoUrl.value) {
    URL.revokeObjectURL(resultVideoUrl.value)
    resultVideoUrl.value = ''
  }

  if (videoUrl.value) {
    URL.revokeObjectURL(videoUrl.value)
  }
  // 本地预览立刻可用；此时远程尚未落盘，「开始检测」仍保持禁用
  videoUrl.value = URL.createObjectURL(file)

  // 断开旧的WebSocket连接
  if (wsConnected.value) {
    detectionWebSocket.disconnect()
    wsConnected.value = false
  }

  // 重置video元素
  if (videoRef.value) {
    videoRef.value.pause()
    videoRef.value.currentTime = 0
  }

  if (!backendAvailable.value || usingMock.value) {
    ElMessage.error('后端未连接，无法上传视频（演示需真实后端）')
    videoUploaded.value = false
    return
  }

  uploading.value = true
  uploadProgress.value = 0
  uploadPhase.value = 'sending'
  try {
    // 若上一轮上传未结束，先等它结束再开新上传，避免双 task 竞态
    if (uploadInFlight) {
      try {
        await uploadInFlight
      } catch {
        /* 旧上传失败可忽略，继续传新文件 */
      }
    }
    if (gen !== uploadGeneration) return

    uploadInFlight = handleRealUpload(gen)
    const tid = await uploadInFlight
    if (gen !== uploadGeneration || !tid) return

    videoUploaded.value = true
    uploadProgress.value = 100
    uploadPhase.value = 'done'
    ElMessage.success('视频上传成功')
    if (!plateNumber.value.trim()) {
      void runVideoPlateOcr(tid)
    }
  } catch (e) {
    if (gen === uploadGeneration) {
      videoUploaded.value = false
      taskId.value = ''
      uploadPhase.value = 'idle'
      ElMessage.error(e instanceof Error ? e.message : '视频上传失败')
    }
  } finally {
    if (gen === uploadGeneration) {
      uploading.value = false
      uploadInFlight = null
    }
  }
}

function handleRealUpload(gen?: number): Promise<string> & { abort: () => void } {
  if (!videoFile.value) {
    const empty = Promise.resolve('') as Promise<string> & { abort: () => void }
    empty.abort = () => {}
    return empty
  }
  const upload = uploadVideo(videoFile.value, (info) => {
    if (gen != null && gen !== uploadGeneration) return
    uploadProgress.value = info.percent
    uploadPhase.value = info.phase === 'done' ? 'done' : info.phase
  })
  const wrapped = upload.then((result) => {
    if (gen != null && gen !== uploadGeneration) {
      return ''
    }
    taskId.value = result.taskId
    applyFpsFields(result)
    if (result.fps != null && Number(result.fps) > 0 && videoFps.value <= 0) {
      videoFps.value = Number(result.fps)
      videoNaturalFps.value = Number(result.fps)
    }
    return result.taskId
  }) as Promise<string> & { abort: () => void }
  wrapped.abort = () => upload.abort()
  return wrapped
}

async function openServerPickDialog() {
  if (!backendAvailable.value || usingMock.value) {
    ElMessage.error('后端未连接，无法浏览服务器目录')
    return
  }
  serverPickVisible.value = true
  serverPickPath.value = ''
  serverPickLoading.value = true
  try {
    const res = await listServerVideoRoots()
    serverPickRoots.value = res.roots || []
    serverUsbHint.value = res.usbHint || ''
    const usbRoot = serverPickRoots.value.find(r => r.id.startsWith('usb_'))
    if (usbRoot) {
      serverPickRoot.value = usbRoot.id
      serverUsbHint.value = ''
    } else if (!serverPickRoots.value.some(r => r.id === serverPickRoot.value)) {
      serverPickRoot.value = serverPickRoots.value[0]?.id || 'inbox'
    }
    await loadServerVideoList(false)
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '打开服务器目录失败')
  } finally {
    serverPickLoading.value = false
  }
}

function onServerRootChange() {
  serverPickPath.value = ''
  loadServerVideoList(false)
}

/** 进入相对路径（空串=根目录）；模板面包屑/打开文件夹共用 */
function enterServerPath(path: string) {
  serverPickPath.value = path || ''
  loadServerVideoList(false)
}

async function loadServerVideoList(refreshRoots = true) {
  serverPickLoading.value = true
  try {
    if (refreshRoots) {
      const res = await listServerVideoRoots()
      serverPickRoots.value = res.roots || []
      serverUsbHint.value = res.usbHint || ''
      const usbRoot = serverPickRoots.value.find(r => String(r.id).startsWith('usb_'))
      if (usbRoot && !String(serverPickRoot.value).startsWith('usb_')) {
        serverPickRoot.value = usbRoot.id
        serverPickPath.value = ''
      }
      if (usbRoot) serverUsbHint.value = ''
    }
    if (!serverPickRoot.value) {
      serverPickRoot.value = serverPickRoots.value[0]?.id || 'inbox'
    }
    const data = await listServerVideos(serverPickRoot.value, serverPickPath.value)
    serverPickPath.value = data.path || ''
    serverPickEntries.value = data.entries || [
      ...(data.folders || []),
      ...(data.files || [])
    ]
    if (data.charsetHint) {
      serverUsbHint.value = data.charsetHint
    }
  } catch (e) {
    serverPickEntries.value = []
    ElMessage.error(e instanceof Error ? e.message : '列出服务器视频失败')
  } finally {
    serverPickLoading.value = false
  }
}

async function fixUsbCharset() {
  serverRemountLoading.value = true
  try {
    const res = await remountUsbUtf8()
    if (res.ok) {
      ElMessage.success(res.message || '已按 UTF-8 重新挂载')
      serverUsbHint.value = ''
      await loadServerVideoList(true)
    } else {
      serverUsbHint.value = res.message || '自动修复失败，请在服务器执行 bash conf/remount_usb_utf8.sh'
      ElMessage.warning(res.message || '自动修复失败，请看上方提示')
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '修复中文名失败')
  } finally {
    serverRemountLoading.value = false
  }
}

function onServerPickRow(row: ServerPickEntry) {
  if (row.kind === 'dir') {
    enterServerPath(row.path || row.name)
  } else {
    confirmServerPick(row)
  }
}

async function confirmServerPick(row: ServerPickEntry | { name: string; path?: string; root?: string }) {
  const root = row.root || serverPickRoot.value
  const rel = (row as ServerPickEntry).path || row.name
  if (!root || !rel) return
  serverPickLoading.value = true
  try {
    // 清理本机 blob 预览
    if (videoUrl.value && videoUrl.value.startsWith('blob:')) {
      URL.revokeObjectURL(videoUrl.value)
    }
    videoFile.value = null
    const result = await selectServerVideo(root, rel)
    taskId.value = result.taskId
    videoFileName.value = result.videoName
    videoDuration.value = result.duration || 0
    applyFpsFields(result)
    if (result.fps != null && Number(result.fps) > 0) {
      videoFps.value = Number(result.fps)
      videoNaturalFps.value = Number(result.fps)
    }
    videoUrl.value = result.previewUrl || `/api/video/source/${result.taskId}`
    videoUploaded.value = true
    uploadProgress.value = 100
    uploadPhase.value = 'done'
    serverPickVisible.value = false
    ElMessage.success(`已选择服务器视频：${result.videoName}`)
    if (!plateNumber.value.trim()) {
      void runVideoPlateOcr(result.taskId)
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '服务器选片失败')
  } finally {
    serverPickLoading.value = false
  }
}

async function runVideoPlateOcr(tid: string) {
  // 系统配置可能在其它页刚改过：每次识牌前重新读开关，避免 keep-alive 缓存旧值
  await loadRuntimeFeatures()
  if (!plateRecognitionEnabled.value) {
    console.info('[视频识牌] 系统配置未开启车牌识别，跳过')
    return
  }
  if (!tid || !backendAvailable.value || usingMock.value) return
  // 用户已手填则不覆盖
  if (plateNumber.value.trim()) return
  // 同 task 识牌已在进行：不重复开，避免叠提示 / 抢 CPU
  if (ocrInFlightTid === tid) {
    console.info('[视频识牌] 同任务识牌进行中，跳过重复请求', tid)
    return
  }

  const gen = ocrGeneration
  ocrInFlightTid = tid
  if (ocrAbort) {
    try {
      ocrAbort.abort()
    } catch {
      /* ignore */
    }
  }
  const ac = new AbortController()
  ocrAbort = ac
  if (ocrTip) {
    try {
      ocrTip.close()
    } catch {
      /* ignore */
    }
    ocrTip = null
  }
  const tip = ElMessage({
    message: '正在抽帧识别车牌…',
    type: 'info',
    duration: 0,
    showClose: true
  })
  ocrTip = tip
  try {
    const ocr = await extractPlateFromVideo(tid, ac.signal)
    // 重置 / 换视频 / 代数变化：丢弃迟到结果
    if (gen !== ocrGeneration || taskId.value !== tid) return
    if (ocr.plate && !plateNumber.value.trim()) {
      plateNumber.value = ocr.plate
      // 视频测试默认颜色为「视频检测」，不覆盖用户已选手动颜色
      if (!plateColor.value || plateColor.value === '视频检测') {
        plateColor.value = ocr.plateColor || '视频检测'
      }
      detectionList.value.forEach(item => {
        if (!item.plate || item.plate === '未识别') {
          item.plate = ocr.plate
          if (!item.plateColor || item.plateColor === '视频检测') {
            item.plateColor = plateColor.value
          }
        }
      })
      if (ocr.plate === '无车牌' || ocr.reason === 'not_found') {
        ElMessage.info('抽帧次数已用尽仍无车牌，已标记为「无车牌」（可手动修改）')
      } else {
        ElMessage.success(`已识别车牌：${ocr.plate}（确认 ${ocr.hits || 2} 次）`)
      }
    } else if (!plateNumber.value.trim()) {
      if (ocr.reason === 'no_ocr_backend') {
        ElMessage.warning('服务器未安装车牌 OCR 引擎，请按运维速查离线安装 RapidOCR，或手动输入车牌号')
      } else if (ocr.reason) {
        ElMessage.warning(`车牌识别未成功：${ocr.reason}（可手动输入）`)
      } else {
        plateNumber.value = '无车牌'
        ElMessage.info('未识别到车牌，已标记为「无车牌」（可手动修改）')
      }
    }
  } catch (e) {
    const aborted =
      (e instanceof DOMException && e.name === 'AbortError') ||
      (e instanceof Error && /abort|取消/i.test(e.message))
    if (aborted || gen !== ocrGeneration) return
    console.warn('[视频识牌] 失败:', e)
    ElMessage.warning('车牌抽帧识别失败，可手动输入车牌号')
  } finally {
    if (ocrTip === tip) {
      tip.close()
      ocrTip = null
    }
    if (ocrAbort === ac) ocrAbort = null
    if (ocrInFlightTid === tid) ocrInFlightTid = ''
  }
}

function onVideoLoaded() {
  if (videoRef.value) {
    videoDuration.value = Math.floor(videoRef.value.duration)
    const video = videoRef.value
    // 浏览器拿不到真实视频帧率；若上传接口已返回则保留，否则默认 25
    if (videoFps.value <= 0) {
      videoNaturalFps.value = 25
      videoFps.value = 25
    }
    console.log(
      `[视频] 已加载: ${video.videoWidth}x${video.videoHeight}, ${videoDuration.value}s, ` +
      `videoFps=${videoFps.value}`
    )
  }
}

function onVideoPlay() {
  videoPlaying.value = true
}

function onVideoPause() {
  videoPlaying.value = false
}

function togglePlay() {
  if (!videoRef.value) return
  if (videoPlaying.value) {
    videoRef.value.pause()
  } else {
    videoRef.value.play()
  }
}

function onSmokeVideoError() {
  smokeVideoError.value = true
}

function onSmokeVideoLoaded() {
  smokeVideoError.value = false
}

// === 开始检测 ===
async function startDetect() {
  if (!videoFile.value && !videoUrl.value && !taskId.value) {
    ElMessage.warning('请先上传视频，或从服务器选择视频')
    return
  }

  // 远程上传进行中：等当前上传结束，避免并行再开第二个 task
  if (uploading.value || uploadInFlight) {
    ElMessage.info('视频正在上传到服务器，请稍候…')
    try {
      await uploadInFlight
    } catch {
      ElMessage.warning('视频上传失败，请重新选择文件后再试')
      return
    }
  }
  // 仅有本地预览、服务器未落盘：自动补传一次再开检（服务器选片已有 taskId，跳过）
  if (!videoUploaded.value || !taskId.value) {
    if (!videoFile.value) {
      ElMessage.warning('请先上传视频，或从服务器选择视频')
      return
    }
    uploading.value = true
    uploadProgress.value = 0
    uploadPhase.value = 'sending'
    try {
      const gen = uploadGeneration
      uploadInFlight = handleRealUpload(gen)
      const tid = await uploadInFlight
      if (!tid) throw new Error('上传未返回任务号')
      videoUploaded.value = true
      uploadProgress.value = 100
      uploadPhase.value = 'done'
      ElMessage.success('视频上传成功')
    } catch (e) {
      videoUploaded.value = false
      taskId.value = ''
      uploadPhase.value = 'idle'
      ElMessage.error(e instanceof Error ? e.message : '视频上传失败，无法开始检测')
      return
    } finally {
      uploading.value = false
      uploadInFlight = null
    }
  }

  // 清理旧的检测状态
  detecting.value = true
  detectPaused.value = false
  detectCompleted.value = false
  detectionProgress.value = 0
  backendTaskStatus.value = 'starting'
  modelLoading.value = true
  detectStartTime.value = new Date()
  detectEndTime.value = null
  detectionDuration.value = 0
  totalFrames.value = 0
  smokeFrames.value = 0
  fps.value = 0
  detectFps.value = 0
  smokeClips.value = []
  evidenceClipsData.value = []
  reportStatus.value = 'pending'
  resultVideoUrl.value = ''
  smokeVideoError.value = false
  latestBoxes.value = { boxes: [], scores: [], frameIdx: -1 }
  ringelmannLevel.value = 0
  readabilityStatus.value = ''
  readabilityLabel.value = ''
  clearLatestResult()
  smokeVideoGenerating.value = false

  if (smokeVideoUrl.value) {
    URL.revokeObjectURL(smokeVideoUrl.value)
    smokeVideoUrl.value = ''
  }

  // 从视频开头开始检测（start_frame = 0）
  // 后端读取 yolo_config 中的 fps 和 confidence 配置
  const startTime = 0

  // 读取 YOLO 配置中的检测帧率（推理帧率目标）
  let configDetectFps = 10
  try {
    const configResp = await fetch(`/api/config/yolo?line=${encodeURIComponent(currentLine.value)}`)
    if (configResp.ok) {
      const configData = await configResp.json()
      if (configData.data?.fps) {
        configDetectFps = configData.data.fps
      }
    }
  } catch {}

  // 开始时先展示配置目标；检测中由 WS/轮询更新实测推理速度
  detectFps.value = configDetectFps
  fps.value = configDetectFps
  if (videoFps.value <= 0 && videoNaturalFps.value > 0) {
    videoFps.value = videoNaturalFps.value
  }

  // 保留检测期间的播放倍率，但开始检测时不再自动播放。
  const naturalFps = videoNaturalFps.value || videoFps.value || 25
  const rate = Math.min(1.0, configDetectFps / naturalFps)
  videoPlaybackRate.value = rate

  if (videoRef.value) {
    videoRef.value.pause()
    videoRef.value.currentTime = 0
    videoRef.value.playbackRate = rate
  }

  await nextTick()

  // 启动Canvas叠加绘制（状态文字，无检测框）
  startCanvasDraw()

  if (backendAvailable.value && !usingMock.value) {
    startingDetect.value = true
    try {
      await apiStartDetect(taskId.value, startTime, currentLine.value)
      detectionWebSocket.disconnect()
      detectionWebSocket.connect(taskId.value)
      detectionWebSocket.on('progress', handleWsProgress)
      detectionWebSocket.on('frame_detected', handleWsFrame)
      // 修复：首次启动时必须监听完整证据帧，不能只在 keep-alive 恢复时监听。
      detectionWebSocket.on('evidence_frame', handleWsEvidenceFrame)
      detectionWebSocket.on('completed', handleWsCompleted)
      detectionWebSocket.on('error', handleWsError)
      wsConnected.value = true

      // 轮询兜底：视频检测历史上未推送 progress，轮询保证进度条与片段能更新
      if (detectTimer) {
        clearInterval(detectTimer)
        detectTimer = null
      }
      detectTimer = setInterval(pollVideoDetectStatus, 1000)

      // 启动计时（真秒：每 1s +1）
      durationTimer = setInterval(() => {
        detectionDuration.value++
      }, 1000)

      // 开检时再触发一次（内部会重读开关）；同 task 已在识牌则跳过
      if (!plateNumber.value.trim()) {
        void runVideoPlateOcr(taskId.value)
      }
    } catch (e) {
      console.error('启动检测失败:', e)
      ElMessage.error(e instanceof Error ? e.message : '启动检测失败')
      detecting.value = false
    } finally {
      startingDetect.value = false
    }
  } else {
    ElMessage.error('后端未连接，无法开始检测')
    detecting.value = false
    startingDetect.value = false
  }
}

// === 停止检测 ===
async function stopDetect() {
  detectionWebSocket.disconnect()
  wsConnected.value = false

  if (detectTimer) {
    clearInterval(detectTimer)
    detectTimer = null
  }
  if (durationTimer) {
    clearInterval(durationTimer)
    durationTimer = null
  }
  if (canvasAnimId) {
    cancelAnimationFrame(canvasAnimId)
    canvasAnimId = null
  }

  detecting.value = false
  detectPaused.value = false
  detectEndTime.value = new Date()

  // 恢复视频正常播放速度
  if (videoRef.value) {
    videoRef.value.playbackRate = 1.0
    videoPlaybackRate.value = 1.0
  }

  if (backendAvailable.value && !usingMock.value) {
    await apiStopDetect(taskId.value)
    // 等待一下再获取结果，确保后端处理完成
    await new Promise(r => setTimeout(r, 500))
    await fetchAndDisplayResult()
  } else {
    ElMessage.warning('后端未连接，已停止本地播放状态')
  }
}

/** 暂停 / 继续检测 */
async function togglePauseDetect() {
  if (!taskId.value || !detecting.value) return
  if (backendAvailable.value === false || usingMock.value) {
    ElMessage.warning('后端未连接，无法暂停')
    return
  }
  pausingDetect.value = true
  try {
    if (detectPaused.value) {
      await apiResumeDetect(taskId.value)
      detectPaused.value = false
      backendTaskStatus.value = 'running'
      if (!durationTimer) {
        durationTimer = setInterval(() => {
          detectionDuration.value++
        }, 1000)
      }
      ElMessage.success('已继续检测')
    } else {
      await apiPauseDetect(taskId.value)
      detectPaused.value = true
      backendTaskStatus.value = 'paused'
      if (durationTimer) {
        clearInterval(durationTimer)
        durationTimer = null
      }
      ElMessage.success('已暂停检测')
    }
  } catch (e) {
    console.error('暂停/继续失败:', e)
    ElMessage.error(e instanceof Error ? e.message : '操作失败')
  } finally {
    pausingDetect.value = false
  }
}

async function fetchAndDisplayResult() {
  if (!taskId.value) return
  try {
    const resultResp = await getDetectResult(taskId.value)
    if (resultResp.status === 'ok') {
      detectCompleted.value = true

      // 更新检测结果（保留已通过WS更新的totalFrames）
      smokeFrames.value = resultResp.smokeFrames ?? smokeFrames.value
      applyFpsFields(resultResp)
      ringelmannLevel.value = resultResp.ringelmannLevel ?? ringelmannLevel.value
      const rb = applyReadabilityFromPayload(resultResp)
      if (rb.status) {
        readabilityStatus.value = rb.status
        readabilityLabel.value = rb.label
      }
      if (resultResp.reportId) {
        ;(reportForm.value as any).reportId = resultResp.reportId
      }
      if (resultResp.plate && !plateNumber.value.trim()) {
        plateNumber.value = resultResp.plate
      }

      // 从检测统计中获取总帧数
      if (resultResp.detectionStats && resultResp.detectionStats.total_frames) {
        totalFrames.value = resultResp.detectionStats.total_frames
      }

      // 设置640x640结果视频（仅设置URL，不自动播放）
      if (resultResp.resultVideoUrl) {
        resultVideoUrl.value = getBackendUrl(resultResp.resultVideoUrl)
      }

      // 设置黑烟典型片段（检测帧合成）
      if (resultResp.clipVideoUrl || resultResp.evidenceClipUrl || resultResp.evidence_clip_url) {
        smokeVideoUrl.value = getBackendUrl(
          resultResp.clipVideoUrl || resultResp.evidenceClipUrl || resultResp.evidence_clip_url
        )
      }

      // 更新clip时间信息
      if (resultResp.clipStartSec !== undefined) {
        smokeClipStart.value = resultResp.clipStartSec
      }
      if (resultResp.clipEndSec !== undefined) {
        smokeClipEnd.value = resultResp.clipEndSec
      }
      if (resultResp.clipDurationSec !== undefined) {
        smokeClipDuration.value = resultResp.clipDurationSec
      }
      if (resultResp.videoName) {
        videoFileName.value = resultResp.videoName
      }

      // 设置证据帧（只在下方"林格曼等级判定证据"区域显示）
      if (resultResp.evidenceFrames && resultResp.evidenceFrames.length > 0) {
        setHighestEvidence(resultResp.evidenceFrames.map((f: any) => ({
          id: f.id || `evidence_${Math.random().toString(36).slice(2, 8)}`,
          imageUrl: getBackendImageUrl(f.url),
          timestamp: f.frame_idx ? f.frame_idx / 25 : 0,
          confidence: f.confidence || 0,
          ringelmannLevel: f.ringelmann_level || 0
        })))
      }

      updateReportForm()
      if (readabilityStatus.value === 'unreadable') {
        ElMessage.error(UNREADABLE_NOTICE)
      } else {
        ElMessage.success(
          `检测完成，林格曼等级：${formatRingelmannLevel(ringelmannLevel.value)} 级` +
          (readabilityLabel.value ? `，${readabilityLabel.value}` : '')
        )
      }

      if (autoReport.value) {
        await submitReport()
      }
    }
  } catch (e) {
    console.error('获取检测结果失败:', e)
    ElMessage.warning('获取检测结果失败')
  }
}

// === WebSocket 处理函数 ===
async function pollVideoDetectStatus() {
  if (!taskId.value || !detecting.value) return
  try {
    const st = await getDetectStatus(taskId.value)
    if (!st) return

    if (st.status) backendTaskStatus.value = st.status
    modelLoading.value = !!st.model_loading || st.status === 'starting'
    detectPaused.value = st.status === 'paused' || !!st.paused

    if (typeof st.progress === 'number') {
      detectionProgress.value = Math.min(1.0, Math.max(0, st.progress / 100))
    }
    if (st.current_frame != null) totalFrames.value = st.current_frame
    else if (st.total_frames != null && st.progress > 0) {
      // keep previous
    }
    if (st.smoke_frames != null) smokeFrames.value = st.smoke_frames
    applyFpsFields(st)
    if (!st.video_fps && !st.infer_fps && st.fps) fps.value = st.fps

    if (st.smoke_clips && st.smoke_clips.length > 0) {
      const existingIds = new Set(smokeClips.value.map((c: SmokeClip) => c.id))
      const merged = [...smokeClips.value]
      st.smoke_clips.forEach((clip: any) => {
        if (existingIds.has(clip.id)) return
        existingIds.add(clip.id)
        merged.push({
          id: clip.id,
          imageUrl: getBackendUrl(clip.frame_url || ''),
          timestamp: clip.timestamp || 0,
          confidence: clip.confidence || 0,
          ringelmannLevel: clip.ringelmann_level || 0
        })
      })
      commitSmokeClips(merged)
    }

    if (st.evidence_frames && st.evidence_frames.length > 0) {
      setHighestEvidence(st.evidence_frames.map((frame: any) => ({
        id: `evidence_${frame.frame_idx ?? Math.random().toString(36).slice(2, 8)}`,
        imageUrl: getBackendUrl(frame.url || ''),
        timestamp: frame.timestamp || (frame.frame_idx ? frame.frame_idx / 25 : 0),
        confidence: frame.confidence || 0,
        ringelmannLevel: frame.ringelmann_level || 0
      })))
    }

    if (typeof st.max_ringelmann_level === 'number' && st.max_ringelmann_level > ringelmannLevel.value) {
      ringelmannLevel.value = st.max_ringelmann_level
    }

    if (st.status === 'error') {
      detecting.value = false
      detectPaused.value = false
      if (detectTimer) {
        clearInterval(detectTimer)
        detectTimer = null
      }
      ElMessage.error(st.error_message || '视频检测失败')
    } else if (st.status === 'completed' || (st.is_running === false && st.progress >= 100)) {
      if (detectTimer) {
        clearInterval(detectTimer)
        detectTimer = null
      }
      if (!detectCompleted.value) {
        await handleWsCompleted({
          ringelmann_level: st.max_ringelmann_level || ringelmannLevel.value,
          smoke_frames: st.smoke_frames,
          total_frames: st.total_frames || st.current_frame,
          readability: st.readability,
          readability_status: st.readability?.readabilityStatus,
          readability_label: st.readability?.readabilityLabel,
        })
      }
    }
  } catch {
    // ignore poll errors
  }
}

function handleWsError(data: any) {
  detecting.value = false
  detectPaused.value = false
  backendTaskStatus.value = 'error'
  modelLoading.value = false
  if (detectTimer) {
    clearInterval(detectTimer)
    detectTimer = null
  }
  if (durationTimer) {
    clearInterval(durationTimer)
    durationTimer = null
  }
  ElMessage.error(data?.message || '视频检测失败')
}

function handleWsProgress(data: any) {
  if (data?.phase === 'paused') {
    detectPaused.value = true
    backendTaskStatus.value = 'paused'
  } else if (data?.phase === 'running') {
    detectPaused.value = false
    if (backendTaskStatus.value === 'paused' || backendTaskStatus.value === 'starting') {
      backendTaskStatus.value = 'running'
    }
  }
  const current = data.frame || data.current_frame || 0
  const total = data.total_frames || data.total || 0
  totalFrames.value = current
  smokeFrames.value = data.smoke_frames || smokeFrames.value
  applyFpsFields(data)
  if (!data.video_fps && !data.infer_fps && data.fps) fps.value = data.fps

  // 优先使用后端百分比，避免 OpenCV 总帧数不准导致卡在 ~91%
  if (typeof data.progress === 'number' && !Number.isNaN(data.progress)) {
    detectionProgress.value = Math.min(1.0, Math.max(0, data.progress / 100))
  } else if (total > 0) {
    detectionProgress.value = Math.min(1.0, current / total)
  }
}

function handleWsFrame(data: any) {
  // 兼容后端旧字段(targets/image_filename)与新字段(boxes/image_url)
  const frameIdx = data.frame_idx || 0
  const imageUrl = data.image_url
    || (data.image_filename ? `/api/detection/result-image/${taskId.value}/${data.image_filename}` : '')
  let boxes = data.boxes || []
  let scores = data.scores || []
  if ((!boxes.length || !scores.length) && Array.isArray(data.targets)) {
    boxes = data.targets.map((t: any) => [
      t?.bbox?.x1 ?? 0, t?.bbox?.y1 ?? 0, t?.bbox?.x2 ?? 0, t?.bbox?.y2 ?? 0
    ])
    scores = data.targets.map((t: any) => Number(t?.confidence || 0))
  }
  const confidence = scores.length > 0
    ? Math.max(...scores)
    : (data.confidence || 0)
  const frameLevel = data.ringelmann_level
    || Math.max(0, ...(Array.isArray(data.targets)
      ? data.targets.map((t: any) => Number(t?.ringelmann_level || 0))
      : [0]))

  // 更新最新检测框（用于Canvas实时绘制）
  if (boxes.length > 0) {
    latestBoxes.value = { boxes, scores, frameIdx }
  }

  // 实时加入黑烟检测结果（抽检最多 10 条典型帧）
  if (imageUrl && confidence > 0) {
    pushSmokeClip({
      id: `clip_${frameIdx}`,
      imageUrl: getBackendUrl(imageUrl),
      timestamp: frameIdx / Math.max(1, videoFps.value || videoNaturalFps.value || 25),
      confidence: confidence,
      ringelmannLevel: frameLevel
    })

    // 实时更新最高林格曼等级
    if (frameLevel > ringelmannLevel.value) {
      ringelmannLevel.value = frameLevel
    }
  }
}

function handleWsEvidenceFrame(data: any) {
  // 接收后端实时推送的证据帧
  const frameIdx = data.frame_idx || 0
  const url = data.url || ''
  const level = data.ringelmann_level || 0
  const confidence = data.confidence || 0

  if (url && level > 0) {
    const evidenceUrl = getBackendUrl(url)
    const candidate: SmokeClip = {
      id: `evidence_${String(frameIdx).padStart(6, '0')}_${Date.now()}`,
      imageUrl: evidenceUrl,
      timestamp: data.timestamp || frameIdx / 25,
      confidence,
      ringelmannLevel: level
    }
    setHighestEvidence([...evidenceClipsData.value, candidate])
    // 实时更新最高林格曼等级
    if (level > ringelmannLevel.value) {
      ringelmannLevel.value = level
    }
  }
}

async function handleWsCompleted(data: any) {
  detecting.value = false
  detectPaused.value = false
  detectCompleted.value = true
  backendTaskStatus.value = 'completed'
  modelLoading.value = false
  detectionProgress.value = 1.0
  detectEndTime.value = new Date()
  if (durationTimer) {
    clearInterval(durationTimer)
    durationTimer = null
  }
  if (detectTimer) {
    clearInterval(detectTimer)
    detectTimer = null
  }
  applyFpsFields(data)
  const level = data.ringelmann_level || 0
  if (level > ringelmannLevel.value) {
    ringelmannLevel.value = level
  }
  const rb = applyReadabilityFromPayload(data)
  if (rb.status) {
    readabilityStatus.value = rb.status
    readabilityLabel.value = rb.label
  }

  // 更新clip时间信息
  if (data.clip_start_sec !== undefined) {
    smokeClipStart.value = data.clip_start_sec
  }
  if (data.clip_end_sec !== undefined) {
    smokeClipEnd.value = data.clip_end_sec
  }
  if (data.clip_duration_sec !== undefined) {
    smokeClipDuration.value = data.clip_duration_sec
  }
  // WS 完成包里若已带典型片段 URL，先挂上（避免 result 接口偶发空字段）
  const wsClip =
    data.clip_video_url || data.clipVideoUrl || data.evidence_clip_url || ''
  if (wsClip && !smokeVideoUrl.value) {
    smokeVideoUrl.value = getBackendUrl(wsClip)
  }

  // 停止Canvas绘制
  if (canvasAnimId) {
    cancelAnimationFrame(canvasAnimId)
    canvasAnimId = null
  }
  if (detectTimer) {
    clearInterval(detectTimer)
    detectTimer = null
  }

  // 恢复视频正常播放速度
  if (videoRef.value) {
    videoRef.value.playbackRate = 1.0
    videoPlaybackRate.value = 1.0
    // 检测完成后将视频重置到开头，避免停在末尾黑屏
    videoRef.value.currentTime = 0
  }

  // 获取完整检测结果（包含result video URL）
  await fetchAndDisplayResult()
  // 页面已有车牌时回写「当前」任务/台账，避免 OCR 略晚于自动建报导致车牌空
  if (plateNumber.value.trim() && taskId.value) {
    try {
      await apiSavePlateInfo(
        mode,
        plateNumber.value.trim(),
        plateColor.value || '视频检测',
        taskId.value,
      )
    } catch (e) {
      console.warn('[车牌回写] 检测完成同步失败:', e)
    }
  }
  // 检测完成后自动刷新上报记录（延时1秒确保后端数据就绪）
  await new Promise(r => setTimeout(r, 1000))
  fetchReportHistory()
}

function getBackendImageUrl(path: string): string {
  if (!path) return ''
  if (path.startsWith('http')) return path
  return path
}

function getBackendUrl(path: string): string {
  if (!path) return ''
  if (path.startsWith('http')) return path
  return path
}

// === 处理真实后端结果 ===
async function processRealResult(result: any) {
  ringelmannLevel.value = result.ringelmannLevel || result.ringelmann_level || 0
  detectCompleted.value = true

  if (result.smokeFrames && result.smokeFrames.length > 0) {
    smokeClips.value = result.smokeFrames.map((f: any) => ({
      id: f.id,
      imageUrl: getBackendImageUrl(f.url),
      timestamp: f.timestamp || 0,
      confidence: f.confidence || 0,
      ringelmannLevel: f.ringelmann_level || 0
    }))
  }

  if (result.evidence_frames && result.evidence_frames.length > 0) {
    setHighestEvidence(result.evidence_frames.map((f: any) => ({
      id: `evidence_${f.id}`,
      imageUrl: getBackendImageUrl(f.url),
      timestamp: 0,
      confidence: f.confidence,
      ringelmannLevel: f.ringelmann_level
    })))
  }

  if (result.clipUrl || result.clip_video_url) {
    smokeVideoUrl.value = getBackendUrl(result.clipUrl || result.clip_video_url)
  }

  updateReportForm()

  ElMessage.success(`检测完成，林格曼等级：${formatRingelmannLevel(ringelmannLevel.value)} 级`)

  if (autoReport.value) {
    await submitReport()
  }
}

function generateEvidenceFromBackend(evidenceFrames: any[]) {
  if (!evidenceFrames || evidenceFrames.length === 0) return
  const merged = [...smokeClips.value]
  evidenceFrames.forEach((f) => {
    merged.push({
      id: `evidence_${f.id || Date.now()}`,
      imageUrl: f.url || '',
      timestamp: f.timestamp || 0,
      confidence: f.confidence || 0.9,
      ringelmannLevel: f.ringelmann_level || ringelmannLevel.value
    })
  })
  commitSmokeClips(merged)
}

// === Mock 模式：开始检测 ===
async function mockStartDetect() {
  startingDetect.value = true
  try {
    await apiStartDetect(`video_${Date.now()}`)
    detectTimer = setInterval(mockPollDetectResult, 1000)
  } finally {
    startingDetect.value = false
  }
}

// === Mock 模式：轮询检测结果 ===
async function mockPollDetectResult() {
  const result = await getDetectResult(taskId.value)
  totalFrames.value = result.totalFrames || (totalFrames.value + Math.floor(Math.random() * 25))
  smokeFrames.value += result.smokeFrames || (Math.random() > 0.7 ? 1 : 0)
  applyFpsFields(result)
  if (fps.value <= 0) {
    fps.value = result.fps || (20 + Math.floor(Math.random() * 15))
  }
  if (detectFps.value <= 0) {
    detectFps.value = fps.value
  }
  if (videoFps.value <= 0) {
    videoFps.value = videoNaturalFps.value || 25
  }

  if (result.smokeFrames && result.smokeFrames > 0) {
    pushSmokeClip({
      id: `clip_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`,
      imageUrl: '',
      timestamp: totalFrames.value / 25,
      confidence: result.confidence || (0.7 + Math.random() * 0.25),
      ringelmannLevel: Math.floor(Math.random() * 3) + 2
    })
  }
}

// === Mock 模式：停止检测 ===
async function mockStopDetect() {
  const result = await apiStopDetect(taskId.value)
  ringelmannLevel.value = result.ringelmannLevel
  detectCompleted.value = true

  if (smokeClips.value.length === 0) {
    const defaults: SmokeClip[] = []
    for (let i = 0; i < 3; i++) {
      defaults.push({
        id: `default_clip_${Date.now()}_${i}`,
        imageUrl: '',
        timestamp: i * 0.5,
        confidence: 0.95 - i * 0.1,
        ringelmannLevel: ringelmannLevel.value || 2
      })
    }
    commitSmokeClips(defaults)
  }

  updateReportForm()

  ElMessage.success(`检测完成，林格曼等级: ${ringelmannLevel.value} 级`)

  if (autoReport.value) {
    await submitReport()
  }

  await generateSmokeVideoClip()
}

// === 更新上报表单 ===
function updateReportForm() {
  reportForm.value.RingelmannLevel = ringelmannLevel.value
  reportForm.value.VLPN = plateNumber.value.trim() || reportForm.value.VLPN || '无车牌'
  reportForm.value.ER1 = +(Math.random() * 1.5 + 0.5).toFixed(2)
  reportForm.value.ER2 = +(Math.random() * 1.5 + 0.5).toFixed(2)
  reportForm.value.ER3 = +(Math.random() * 1.5 + 0.5).toFixed(2)
  reportForm.value.ERA = +((reportForm.value.ER1 + reportForm.value.ER2 + reportForm.value.ER3) / 3).toFixed(2)
  reportForm.value.ED = reportForm.value.ERA <= reportForm.value.EL ? 1 : 0
  reportForm.value.DetectEndTime = formatDateTime(new Date())
}

function startCanvasDraw() {
  if (canvasAnimId) {
    cancelAnimationFrame(canvasAnimId)
    canvasAnimId = null
  }

  const draw = () => {
    const canvas = canvasRef.value
    if (!canvas) {
      canvasAnimId = null
      return
    }

    const video = videoRef.value
    const container = videoContainerRef.value
    if (!video || !container) {
      canvasAnimId = requestAnimationFrame(draw)
      return
    }

    const dpr = window.devicePixelRatio || 1
    const displayWidth = container.clientWidth
    const displayHeight = container.clientHeight

    if (canvas.width !== displayWidth * dpr || canvas.height !== displayHeight * dpr) {
      canvas.width = displayWidth * dpr
      canvas.height = displayHeight * dpr
      canvas.style.width = displayWidth + 'px'
      canvas.style.height = displayHeight + 'px'
    }

    const ctx = canvas.getContext('2d')
    if (!ctx) {
      canvasAnimId = requestAnimationFrame(draw)
      return
    }

    ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
    ctx.clearRect(0, 0, displayWidth, displayHeight)

    // 绘制状态文字（仅显示状态信息，不绘制检测框）
    const padding = 12
    const lineHeight = 20
    let y = padding + lineHeight

    ctx.font = 'bold 14px "Microsoft YaHei", sans-serif'
    ctx.textBaseline = 'top'

    // 状态
    const status = detecting.value ? '进行中' : (detectCompleted.value ? '已完成' : '待检测')
    ctx.fillStyle = detecting.value ? '#67C23A' : (detectCompleted.value ? '#409EFF' : '#909399')
    ctx.fillText(`检测状态: ${status}`, padding, y)
    y += lineHeight

    // 已处理帧数
    ctx.fillStyle = '#E6A23C'
    ctx.font = '13px "Microsoft YaHei", sans-serif'
    ctx.fillText(`已处理: ${totalFrames.value} 帧`, padding, y)
    y += lineHeight

    // 检出黑烟帧
    ctx.fillStyle = '#F56C6C'
    ctx.fillText(`检出黑烟: ${smokeFrames.value} 帧`, padding, y)
    y += lineHeight

    // 视频帧率 / 推理帧率 / 推理速度
    ctx.fillStyle = '#409EFF'
    ctx.fillText(`视频帧率: ${formatFps(videoFps.value)}`, padding, y)
    y += lineHeight
    ctx.fillText(`推理帧率: ${formatFps(detectFps.value)}`, padding, y)
    y += lineHeight
    ctx.fillText(`推理速度: ${formatFps(fps.value)}`, padding, y)
    y += lineHeight

    if (detecting.value) {
      canvasAnimId = requestAnimationFrame(draw)
    } else {
      canvasAnimId = null
    }
  }

  nextTick(() => {
    draw()
  })
}

async function generateSmokeVideoClip() {
  if (!videoUrl.value) return

  smokeVideoGenerating.value = true

  const video = videoRef.value
  const duration = video?.duration || videoDuration.value
  if (!duration || duration <= 0) {
    smokeVideoGenerating.value = false
    return
  }

  const startTime = duration * 0.3
  const clipLength = Math.min(5, duration * 0.1)
  smokeClipStart.value = startTime
  smokeClipEnd.value = Math.min(startTime + clipLength, duration)
  smokeClipDuration.value = smokeClipEnd.value - smokeClipStart.value

  const tempVideo = document.createElement('video')
  tempVideo.src = videoUrl.value
  tempVideo.muted = true
  tempVideo.playsInline = true

  await new Promise<void>((resolve) => {
    tempVideo.onloadedmetadata = () => resolve()
    tempVideo.onerror = () => resolve()
  })

  const canvas = document.createElement('canvas')
  canvas.width = video?.videoWidth || 640
  canvas.height = video?.videoHeight || 480
  const ctx = canvas.getContext('2d')
  if (!ctx) {
    smokeVideoGenerating.value = false
    smokeVideoUrl.value = videoUrl.value
    return
  }

  const stream = canvas.captureStream?.(30)
  if (!stream) {
    smokeVideoGenerating.value = false
    smokeVideoUrl.value = videoUrl.value
    return
  }

  const mimeTypes = ['video/webm;codecs=vp9', 'video/webm;codecs=vp8', 'video/webm']
  let mimeType = ''
  for (const mt of mimeTypes) {
    if (MediaRecorder.isTypeSupported(mt)) {
      mimeType = mt
      break
    }
  }

  if (!mimeType) {
    smokeVideoGenerating.value = false
    smokeVideoUrl.value = videoUrl.value
    return
  }

  try {
    await new Promise<void>((resolve) => {
      tempVideo.currentTime = startTime
      tempVideo.onseeked = () => {
        const mediaRecorder = new MediaRecorder(stream, { mimeType })
        const chunks: Blob[] = []

        mediaRecorder.ondataavailable = (e) => {
          if (e.data.size > 0) chunks.push(e.data)
        }

        mediaRecorder.onstop = () => {
          const blob = new Blob(chunks, { type: mimeType })
          smokeVideoUrl.value = URL.createObjectURL(blob)
          smokeVideoGenerating.value = false
          resolve()
        }

        mediaRecorder.start()
        tempVideo.play()

        const drawFrame = () => {
          if (tempVideo.ended || tempVideo.currentTime >= smokeClipEnd.value) {
            mediaRecorder.stop()
            tempVideo.pause()
            return
          }
          ctx.drawImage(tempVideo, 0, 0, canvas.width, canvas.height)
          requestAnimationFrame(drawFrame)
        }
        drawFrame()
      }
      tempVideo.onerror = () => {
        smokeVideoGenerating.value = false
        smokeVideoUrl.value = videoUrl.value
        resolve()
      }
    })
  } catch {
    smokeVideoGenerating.value = false
    smokeVideoUrl.value = videoUrl.value
  }
}

/** 把页面识别/手填的车牌号与颜色同步进上报表单（视频测试默认「视频检测」） */
function syncPlateToReportForm() {
  const fromList = detectionList.value.find(
    (i) => (i.plate || '').trim() && i.plate !== '未识别'
  )
  const plate = (plateNumber.value || '').trim() || (fromList?.plate || '').trim()
  if (plate) {
    reportForm.value.VLPN = plate
  }
  const color =
    (plateColor.value || '').trim() ||
    (fromList?.plateColor || '').trim() ||
    '视频检测'
  reportForm.value.VLPNColor = toVlpnColorCode(color)
}

function openReportDialog() {
  syncPlateToReportForm()
  reportDialogVisible.value = true
}

async function submitReport() {
  reportStatus.value = 'uploading'
  // 先固定弹窗里已填的车牌，避免 updateReportForm/sync 用空 plateNumber 冲掉
  const confirmedPlate = (reportForm.value.VLPN || '').trim()
  const confirmedColor = (reportForm.value.VLPNColor || '').trim()
  reportDialogVisible.value = false
  // 回填顶部车牌栏时禁止 @change 再调 /api/plate/save（上报已写回列表）
  suppressPlateAutoSave = true
  try {
    if (confirmedPlate) {
      plateNumber.value = confirmedPlate
      reportForm.value.VLPN = confirmedPlate
    }
    if (confirmedColor) {
      plateColor.value = fromVlpnColorCode(confirmedColor)
      reportForm.value.VLPNColor = confirmedColor
    }
    const payload = {
      ...reportForm.value,
      taskId: taskId.value,
      reportId: (reportForm.value as any).reportId || undefined,
      VLPN: confirmedPlate || plateNumber.value.trim() || '无车牌',
      VLPNColor: confirmedColor || toVlpnColorCode(plateColor.value),
    }
    const result = await apiSubmitReport(payload)
    reportStatus.value = result.status as 'success' | 'failed' | 'pending' | 'uploading'
    if (result.status === 'success') {
      if (result.reportId) {
        ;(reportForm.value as any).reportId = result.reportId
      }
      detectionList.value.forEach(item => {
        if (confirmedPlate) item.plate = confirmedPlate
        if (confirmedColor) item.plateColor = fromVlpnColorCode(confirmedColor)
      })
      // 静默同步 plate_video.json；失败不弹窗（列表已由上报接口写回）
      if (confirmedPlate) {
        await handleSavePlate({ silent: true })
      }
      ElMessage.success('上报成功，车牌已写回记录列表')
      if (reportHistoryDialogVisible.value) {
        fetchReportHistory()
      }
    } else {
      ElMessage.error(result.message || '上报失败')
    }
  } finally {
    await nextTick()
    suppressPlateAutoSave = false
  }
}

/** 打开上报记录弹窗 */
function openReportHistoryDialog() {
  reportHistoryDialogVisible.value = true
  fetchReportHistory()
}

/** 获取上报历史 */
async function fetchReportHistory() {
  reportHistoryLoading.value = true
  try {
    const result = await getReportHistory()
    if (result.status === 'ok') {
      reportHistoryList.value = result.data || []
    }
  } catch (error) {
    console.error('获取上报历史失败:', error)
    ElMessage.error('获取上报记录失败')
  } finally {
    reportHistoryLoading.value = false
  }
}

/** 查看上报详情：按 id 拉完整记录，避免列表字段不全 */
async function viewReportDetail(row: any) {
  const rid = Number(row?.id)
  if (!rid) {
    currentReportDetail.value = row
    reportDetailDialogVisible.value = true
    return
  }
  try {
    const res = await getReportDetailNormalized(rid)
    if (res?.status === 'ok' && res.data) {
      currentReportDetail.value = res.data
      reportDetailDialogVisible.value = true
      return
    }
    ElMessage.error(res?.message || '获取上报详情失败')
  } catch (e) {
    console.error('获取上报详情失败:', e)
    currentReportDetail.value = row
    reportDetailDialogVisible.value = true
  }
}

/** 双槽位 opacity 淡入：src 切换发生在不可见的槽位，解码完成后淡入。 */
function clearLatestResult() {
  latestImageSwitchId++
  latestImageSlots.value = ['', '']
  latestImageOpacity.value = [0, 0]
  activeSlot.value = 0
  latestDetectedImage.value = null
}

async function replaceLatestResult(clip: SmokeClip) {
  if (!clip.imageUrl) return
  if (latestImageSlots.value[activeSlot.value] === clip.imageUrl) return

  const switchId = ++latestImageSwitchId
  const inactive = activeSlot.value === 0 ? 1 : 0

  // 在非活跃槽位设新 src，活跃槽还在显示老图，肉眼无感
  latestImageSlots.value[inactive] = clip.imageUrl

  // 等真正解码完
  const img = new Image()
  img.decoding = 'async'
  img.src = clip.imageUrl
  try {
    await img.decode()
  } catch {
    // decode 失败也继续，el-image 的 error slot 会处理
  }

  // 竞态保护：较旧图片后完成解码时不切换
  if (switchId !== latestImageSwitchId) return

  // 淡入非活跃槽位，淡出活跃槽位
  const newOpacity = [0, 0]
  newOpacity[inactive] = 1
  latestImageOpacity.value = newOpacity
  activeSlot.value = inactive

  latestDetectedImage.value = {
    url: clip.imageUrl,
    confidence: clip.confidence,
    timestamp: `${clip.timestamp.toFixed(1)}s`
  }
}

/** 等级标签着色：整数等级 1绿, 2黄, 3橙, 4+红 */
function getLevelTagType(level: number): string {
  const lv = Math.round(level)
  if (lv <= 1) return 'success'
  if (lv === 2) return 'warning'
  if (lv === 3) return 'warning'
  return 'danger'
}

/** 联动：点击合并列表行 → 替换最新黑烟结果 + 高亮 + 滚动到对应行 */
async function selectDetection(index: number) {
  if (index < 0 || index >= smokeClips.value.length) return
  selectedIndex.value = index
  lastSelectIndex.value = index

  // 点击联动时暂停自动滚动
  const wasAutoScroll = autoScroll.value
  autoScroll.value = false

  const clip = smokeClips.value[index]
  if (!clip) return

  // 1. 替换最新黑烟结果（预加载无闪烁）
  await replaceLatestResult(clip)

  // 竞态条件保护
  if (lastSelectIndex.value !== index) return

  // 2. 滚动到对应行
  nextTick(() => {
    if (lastSelectIndex.value !== index) return
    const container = mergedContainerRef.value
    if (container) {
      const rowEl = container.children[index] as HTMLElement | undefined
      if (rowEl) {
        rowEl.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
      }
    }
    autoScroll.value = wasAutoScroll
  })
}

/** 证据帧占位图（无实际图片时显示） */
function getEvidencePlaceholder(clip: SmokeClip): string {
  const levelText = formatRingelmannLevel(ringelmannLevel.value || clip.ringelmannLevel)
  const color = getRingelmannColor(ringelmannLevel.value || clip.ringelmannLevel)
  const confText = clip.confidence > 0 ? clip.confidence.toFixed(2) : '默认帧'
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="320" height="240" viewBox="0 0 320 240">
    <rect width="320" height="240" fill="#f0f2f5"/>
    <rect x="0" y="0" width="320" height="4" fill="${color}"/>
    <text x="160" y="110" font-family="Arial, sans-serif" font-size="42" font-weight="bold" fill="${color}" text-anchor="middle">${levelText} 级</text>
    <text x="160" y="150" font-family="Arial, sans-serif" font-size="16" fill="#909399" text-anchor="middle">置信度 ${confText}</text>
    <text x="160" y="200" font-family="Arial, sans-serif" font-size="12" fill="#c0c4cc" text-anchor="middle">证据帧</text>
  </svg>`
  return `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`
}
</script>

<style scoped>
.video-test-page {
  padding: 16px 18px 20px;
  font-size: 15px;
  color: #303133;
}

.video-test-page :deep(.el-button) {
  font-size: 14px;
}

.video-test-page :deep(.el-input__inner),
.video-test-page :deep(.el-select .el-select__wrapper),
.video-test-page :deep(.el-checkbox__label),
.video-test-page :deep(.el-tag),
.video-test-page :deep(.el-tabs__item),
.video-test-page :deep(.el-descriptions__label),
.video-test-page :deep(.el-descriptions__content),
.video-test-page :deep(.el-form-item__label),
.video-test-page :deep(.el-alert__title) {
  font-size: 14px;
}

.mt12 {
  margin-top: 12px;
}

.card-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  font-size: 16px;
  font-weight: 600;
}

.header-tags {
  display: flex;
  gap: 6px;
  align-items: center;
}

/* === CSS Grid 布局（随视口自适应放大） === */
.grid-layout {
  display: grid;
  grid-template-columns: 1.35fr 1fr;
  gap: 18px;
  margin-top: 18px;
  align-items: stretch;
}

.grid-row {
  display: contents;
}

.grid-card {
  min-height: 0;
}

/* 第 1 行：预览区随屏高放大 */
.grid-row-1 .grid-card {
  height: clamp(500px, 48vh, 680px);
  display: flex;
  flex-direction: column;
}

.grid-row-1 .grid-card :deep(.el-card__body) {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

/* 第 2 行：结果 + 证据显著加高，证据图可直接看清 */
.grid-row-2 .grid-card {
  height: clamp(420px, 46vh, 600px);
}

/* 第 3 行：通栏 */
.grid-row-3 .result-card-full {
  grid-column: 1 / -1;
}

.grid-card :deep(.el-card__body) {
  padding: 16px;
}

/* 统一标题栏高度 */
.grid-card :deep(.el-card__header) {
  height: 52px;
  line-height: 52px;
  padding: 0 16px;
}

/* 统一视频Tab栏高度 */
.video-tabs :deep(.el-tabs__nav-wrap) {
  height: 52px;
  padding: 0 16px;
}
.video-tabs :deep(.el-tabs__nav-scroll) {
  height: 52px;
}
.video-tabs :deep(.el-tabs__item) {
  height: 52px;
  line-height: 52px;
  font-size: 15px;
}

/* 第 2 行卡片 flex 布局：确保合并卡片自动填充 */
.grid-row-2 .grid-card {
  display: flex;
  flex-direction: column;
}
.grid-row-2 .grid-card :deep(.el-card__body) {
  flex: 1;
  overflow: hidden;
  display: flex;
  flex-direction: column;
  padding: 10px 16px 14px;
}

/* === 操作按钮卡片 === */
.action-card :deep(.el-card__body) {
  padding: 16px;
}

.action-buttons {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.action-row {
  display: flex;
  gap: 16px;
  flex-wrap: wrap;
  align-items: center;
}

.upload-hint {
  font-size: 13px;
  color: #e6a23c;
  line-height: 1.4;
}

.server-pick-tip {
  margin-bottom: 12px;
}

.server-pick-toolbar {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 12px;
  flex-wrap: wrap;
}

.server-pick-crumb {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 2px 4px;
  margin-bottom: 10px;
  font-size: 13px;
}

.server-pick-crumb .crumb-sep {
  color: #909399;
  margin: 0 2px;
}

.entry-dir {
  color: #409eff;
  font-weight: 500;
}

.auto-report-switch {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-left: auto;
  padding-left: 16px;
  border-left: 1px solid #dcdfe6;
}

.plate-info-row {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px 12px;
  background: #f5f7fa;
  border-radius: 6px;
  border: 1px solid #e4e7ed;
}

.plate-label {
  font-size: 15px;
  color: #606266;
  white-space: nowrap;
}

.switch-label {
  font-size: 15px;
  color: #606266;
  white-space: nowrap;
}

.report-status-bar {
  margin-top: 16px;
}

/* === 最新黑烟检测结果卡片 === */
.latest-result-card {
  border: none;
}

.latest-result-card :deep(.el-card__body) {
  padding: 0;
  background: #fff;
}

.latest-result-wrap {
  display: flex;
  flex-direction: column;
  gap: 0;
  flex: 1;
  min-height: 0;
}

.latest-result-media {
  width: 100%;
  flex: 1;
  min-height: 360px;
  overflow: hidden;
  background-color: #000;
}

.latest-result-stage {
  position: relative;
  width: 100%;
  height: 100%;
}

.latest-result-image {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  aspect-ratio: 4 / 3;
  background-color: #000;
  display: block;
  transition: opacity 120ms ease-in-out;
  will-change: opacity;
  pointer-events: none;
}
.latest-result-image.is-active {
  pointer-events: auto;
}

.latest-result-info {
  display: flex;
  gap: 16px;
  padding: 8px 12px;
  font-size: 14px;
  color: #606266;
  flex-shrink: 0;
}

.latest-result-empty {
  width: 100%;
  height: 100%;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: 0;
  background-color: #000;
  color: #909399;
}

.latest-result-empty p {
  margin-top: 10px;
  font-size: 15px;
  color: #909399;
}

/* === 证据卡片：图片尽量占满可视区 === */
.evidence-card :deep(.el-card__body) {
  padding: 12px 16px 14px;
  gap: 10px;
}

.evidence-image {
  flex: 1 1 auto;
  width: 100%;
  min-height: 280px;
  background: #e8eaed;
  border-radius: 6px;
  overflow: hidden;
  cursor: zoom-in;
}

.evidence-meta {
  flex-shrink: 0;
}

.evidence-placeholder {
  position: relative;
  width: 100%;
  height: 100%;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  background: #e8eaed;
  color: #909399;
}

/* === 视频容器 === */
.video-tabs {
  flex: 1;
  display: flex;
  flex-direction: column;
  min-height: 0;
}

.video-tabs :deep(.el-tabs__content) {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
}

.video-tabs :deep(.el-tab-pane) {
  flex: 1;
  min-height: 0;
  height: 100%;
}

.video-container {
  position: relative;
  width: 100%;
  flex: 1;
  min-height: 360px;
  height: 100%;
  background: #000;
  border-radius: 0 0 4px 4px;
  overflow: hidden;
}

.video-player {
  width: 100%;
  height: 100%;
  object-fit: contain;
}

.detection-overlay {
  position: absolute;
  top: 0;
  left: 0;
  width: 100%;
  height: 100%;
  pointer-events: none;
  z-index: 10;
}

.video-placeholder {
  position: absolute;
  top: 50%;
  left: 50%;
  transform: translate(-50%, -50%);
  text-align: center;
  color: #909399;
}

.video-placeholder p {
  margin-top: 8px;
  font-size: 15px;
}

.video-status-tags {
  position: absolute;
  top: 8px;
  right: 8px;
  display: flex;
  gap: 4px;
  z-index: 20;
}

/* === 视频卡片（无标题行，直接 Tab） === */
.video-card :deep(.el-card__header) {
  display: none;
}

.video-card :deep(.el-card__body) {
  padding: 0;
}

.video-tabs {
  width: 100%;
}

.video-tabs :deep(.el-tabs__header) {
  margin-bottom: 0;
  padding: 0 16px;
  flex-shrink: 0;
}

.video-tabs :deep(.el-tabs__content) {
  padding: 0;
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
}

.video-tabs :deep(.el-tab-pane) {
  display: flex;
  flex-direction: column;
  flex: 1;
  min-height: 0;
  height: 100%;
}

/* === 黑烟检测结果合并卡片 === */
.merged-scroll {
  flex: 1;
  overflow-y: auto;
  scroll-behavior: smooth;
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-height: 0;
}

.merged-row {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 10px;
  border: 1px solid #ebeef5;
  border-radius: 6px;
  background: #fff;
  cursor: pointer;
  transition: border-color 0.2s, background-color 0.2s;
  flex-shrink: 0;
}

.merged-row:hover {
  border-color: #c0c4cc;
}

.merged-row.highlight-row {
  border-color: #409eff;
  background: #ecf5ff;
  border-left: 3px solid #409eff;
}

.merged-thumb {
  width: 72px;
  height: 54px;
  flex-shrink: 0;
  border-radius: 4px;
  background: #f5f7fa;
  overflow: hidden;
}

.merged-thumb-placeholder {
  width: 100%;
  height: 100%;
  display: flex;
  align-items: center;
  justify-content: center;
  background: #f5f7fa;
  color: #c0c4cc;
}

.merged-time {
  font-size: 14px;
  color: #606266;
  min-width: 64px;
  flex-shrink: 0;
}

.merged-confidence {
  min-width: 56px;
  flex-shrink: 0;
}

.merged-level {
  min-width: 64px;
  flex-shrink: 0;
}

/* 车牌/颜色/上报靠左紧挨等级，避免右侧颜色被裁切 */
.merged-right {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-left: 8px;
  flex: 1 1 auto;
  min-width: 0;
  justify-content: flex-start;
}

.merged-plate {
  width: 140px;
  max-width: 38%;
  flex: 0 1 140px;
}

.merged-plate-color {
  width: 120px;
  flex: 0 0 120px;
}

.merged-right :deep(.el-checkbox__label) {
  font-size: 14px;
  padding-left: 6px;
}

.video-clip-loading {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: 16px 0;
  color: #909399;
}

.video-clip-loading p {
  margin-top: 8px;
  font-size: 15px;
}

.video-clip-container {
  width: 100%;
  flex: 1;
  min-height: 360px;
  height: 100%;
  background: #000;
  overflow: hidden;
}

.video-clip-player {
  width: 100%;
  height: 100%;
  object-fit: contain;
  background: #000;
  display: block;
}

.video-clip-meta {
  display: flex;
  justify-content: space-between;
  margin-top: 12px;
  padding: 0 4px;
  font-size: 14px;
  color: #606266;
  flex-shrink: 0;
}

.video-clip-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: 30px 0;
  color: #c0c4cc;
}

.video-clip-empty p {
  margin-top: 8px;
  font-size: 15px;
}

.video-clip-fallback {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: 16px;
  background: #f5f7fa;
  border-radius: 6px;
  gap: 16px;
}

.video-clip-fallback .video-clip-name {
  font-size: 15px;
  font-weight: 600;
  color: #303133;
  margin: 0;
}

.video-clip-fallback .video-clip-tip {
  font-size: 14px;
  color: #909399;
  margin: 0;
}

/* === 检测结果卡片 === */
.result-card :deep(.el-card__body) {
  padding: 16px;
}

.evidence-empty {
  display: flex;
  flex: 1;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: 40px 0;
  color: #c0c4cc;
  min-height: 280px;
}

.evidence-empty p {
  margin-top: 10px;
  font-size: 15px;
}

.report-dialog :deep(.el-dialog__body) {
  max-height: 55vh;
  overflow-y: auto;
}
</style>

