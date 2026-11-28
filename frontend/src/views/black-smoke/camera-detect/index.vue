<template>
  <div class="camera-detect-page">
    <!-- 三线状态条：切线不中断其它线拉流/检测 -->
    <div class="line-status-bar">
      <span class="line-status-title">检测线状态</span>
      <div
        v-for="line in detectLines"
        :key="line"
        class="line-status-chip"
        :class="{ active: currentLine === line }"
        @click="onSelectDetectLine(line)"
      >
        <span class="line-status-name">{{ line }} 线</span>
        <el-tag :type="lineStatusTag(line)" size="small" effect="plain">
          {{ lineStatusText(line) }}
        </el-tag>
      </div>
      <div class="line-parallel-readonly">
        <span class="line-parallel-label">YOLO 并行</span>
        <el-tag type="primary" effect="plain" size="small">{{ parallelLimit }} 路</el-tag>
        <el-text type="info" size="small">只读 · 检测线数量同步；请到系统配置改（1～6）</el-text>
      </div>
      <el-text type="info" size="small" class="line-status-hint">
        各线独立拉流/检测；切换仅改当前操作线
      </el-text>
    </div>

    <!-- 顶部：操作按钮区 -->
    <el-card shadow="hover" class="action-card">
      <div class="action-buttons">
        <!-- 三列：摄像头选择 + 对应拉流按钮上下对齐 -->
        <div
          class="camera-ops-grid"
          :class="{ 'has-plate-col': plateRecognitionEnabled }"
        >
          <div class="ops-col">
            <div class="camera-select-item">
              <span class="select-label">黑烟摄像头 1</span>
              <el-select
                v-model="selectedSmokeNvrId"
                placeholder="主摄"
                style="width: 240px"
                :disabled="anySmokeStreaming || streamStarting"
                @change="onSmokeNvrChange"
              >
                <el-option
                  v-for="item in nvrList"
                  :key="`smoke1-${item.id}`"
                  :label="nvrOptionLabel(item, 'smoke')"
                  :value="item.id"
                  :disabled="item.id === selectedSmokeNvrId2"
                />
              </el-select>
              <el-tag v-if="streamConnected" type="success" size="small">拉流中</el-tag>
            </div>
            <div class="ops-col-actions">
              <el-button
                type="primary"
                :icon="VideoCamera"
                :disabled="anySmokeStreaming || streamStarting || !selectedSmokeNvrId"
                :loading="streamStarting"
                @click="startStream"
              >
                启动双路拉流
              </el-button>
              <el-button
                :icon="VideoPause"
                :disabled="!anySmokeStreaming"
                @click="stopStream"
              >
                停止双路拉流
              </el-button>
            </div>
          </div>

          <div class="ops-col">
            <div class="camera-select-item">
              <span class="select-label">黑烟摄像头 2</span>
              <el-select
                v-model="selectedSmokeNvrId2"
                placeholder="副摄（可与主摄并行）"
                clearable
                style="width: 240px"
                :disabled="anySmokeStreaming || streamStarting"
                @change="onSmokeNvr2Change"
              >
                <el-option
                  v-for="item in nvrList"
                  :key="`smoke2-${item.id}`"
                  :label="nvrOptionLabel(item, 'smoke')"
                  :value="item.id"
                  :disabled="item.id === selectedSmokeNvrId"
                />
              </el-select>
              <el-tag v-if="streamConnected2" type="success" size="small">拉流中</el-tag>
            </div>
            <div class="ops-col-actions ops-col-actions--spacer" />
          </div>

          <div v-if="plateRecognitionEnabled" class="ops-col ops-col--plate">
            <div class="camera-select-item">
              <span class="select-label">车牌摄像头</span>
              <el-select
                v-model="selectedPlateNvrId"
                placeholder="选择车牌摄像头"
                clearable
                style="width: 240px"
                :disabled="plateStreamConnected || plateStreamStarting"
                @change="onPlateNvrChange"
              >
                <el-option
                  v-for="item in nvrList"
                  :key="`plate-${item.id}`"
                  :label="nvrOptionLabel(item, 'plate')"
                  :value="item.id"
                  :disabled="isNvrStreamingAsSmoke(item)"
                />
              </el-select>
              <el-tag v-if="plateStreamConnected" type="success" size="small">拉流中</el-tag>
            </div>
            <div class="ops-col-actions">
              <el-button
                type="primary"
                plain
                :disabled="!selectedPlateNvrId || plateStreamConnected || plateStreamStarting || plateStartBlockedBySmoke"
                :loading="plateStreamStarting"
                @click="startPlateStream"
              >
                启动车牌拉流
              </el-button>
              <el-button
                plain
                :disabled="!plateStreamConnected"
                @click="stopPlateStream"
              >
                停止车牌拉流
              </el-button>
              <el-button
                type="primary"
                plain
                :icon="Picture"
                :disabled="!plateStreamConnected"
                @click="openPlateDisplayDialog"
              >
                车牌显示
              </el-button>
            </div>
          </div>
        </div>

        <!-- 第二行：检测 / 重置 / 上报 -->
        <div class="action-row detect-report-row">
          <el-button
            type="success"
            :icon="Monitor"
            :disabled="!anySmokeStreaming || detecting"
            :loading="startingDetect"
            @click="startDetect"
          >
            开始检测
          </el-button>

          <el-button
            type="danger"
            :icon="VideoPause"
            :disabled="!detecting"
            @click="stopDetect"
          >
            结束检测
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
            v-if="!autoReport"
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
            placeholder="手填或来自车检信号（OCR 已停用）"
            style="width: 240px"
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

    <!-- 布局 A：顶行双路 LIVE 通栏；底行 最新结果 | 列表 | 证据 -->
    <div class="grid-layout layout-plan-a">
      <!-- 第 1 行：主摄 / 副摄实时画面（通栏加高） -->
      <div class="grid-row grid-row-live">
        <el-card shadow="hover" class="grid-card video-card" :body-style="{ padding: '0' }">
          <el-tabs v-model="mergedTab" class="video-tabs">
            <el-tab-pane label="实时画面" name="live">
              <div class="dual-live-grid">
                <div class="dual-live-pane">
                  <div class="dual-live-head">
                    <span class="dual-live-title">黑烟 1 · 主摄</span>
                    <el-tag :type="streamConnected ? 'success' : 'info'" size="small">
                      {{ streamConnected ? 'LIVE' : '未连接' }}
                    </el-tag>
                  </div>
                  <div class="dual-live-meta" v-if="nvrConfig?.ip">
                    {{ nvrConfig.ip }}:{{ nvrConfig.port }} / 通道 {{ nvrConfig.channel }}
                  </div>
                  <div class="video-container dual-video-box" ref="videoContainerRef">
                    <img
                      v-if="smoke1FeedUrl"
                      class="video-player"
                      :src="smoke1FeedUrl"
                      alt="黑烟摄像头1"
                    />
                    <div v-else class="video-placeholder">
                      <el-icon :size="36"><VideoCamera /></el-icon>
                      <p>启动拉流后显示主摄画面</p>
                    </div>
                    <canvas v-show="detecting" ref="canvasRef" class="detection-overlay" />
                  </div>
                </div>
                <div class="dual-live-pane">
                  <div class="dual-live-head">
                    <span class="dual-live-title">黑烟 2 · 副摄</span>
                    <el-tag :type="streamConnected2 ? 'success' : 'info'" size="small">
                      {{ streamConnected2 ? 'LIVE' : (selectedSmokeNvrId2 ? '未连接' : '未选择') }}
                    </el-tag>
                  </div>
                  <div class="dual-live-meta" v-if="nvrConfig2?.ip">
                    {{ nvrConfig2.ip }}:{{ nvrConfig2.port }} / 通道 {{ nvrConfig2.channel }}
                  </div>
                  <div class="video-container dual-video-box" ref="videoContainerRef2">
                    <img
                      v-if="smoke2FeedUrl"
                      class="video-player"
                      :src="smoke2FeedUrl"
                      alt="黑烟摄像头2"
                    />
                    <div v-else class="video-placeholder">
                      <el-icon :size="36"><VideoCamera /></el-icon>
                      <p>{{ selectedSmokeNvrId2 ? '启动拉流后显示副摄画面' : '可选第二路黑烟摄像头' }}</p>
                    </div>
                    <canvas
                      v-show="detecting && !!taskId2"
                      ref="canvasRef2"
                      class="detection-overlay"
                    />
                  </div>
                </div>
              </div>
            </el-tab-pane>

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
                <p class="video-clip-name">黑烟典型片段</p>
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

      <!-- 第 2 行：最新结果 | 检测列表（加宽） | 林格曼证据 -->
      <div class="grid-row grid-row-results">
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
                      <span>加载失败</span>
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

        <el-card shadow="hover" class="grid-card merged-detect-card">
          <template #header>
            <div class="card-header">
              <span>黑烟检测结果</span>
              <el-tag size="small" type="info">
                共 {{ detectionList.length }} 条（点击行回显到左侧最新结果）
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
            <el-descriptions-item label="黑烟1">
              <el-tag :type="streamConnected ? 'success' : 'info'" size="small" effect="light">
                {{ streamConnected ? '已连接' : '未连接' }}
              </el-tag>
            </el-descriptions-item>
            <el-descriptions-item label="黑烟2">
              <el-tag :type="streamConnected2 ? 'success' : 'info'" size="small" effect="light">
                {{ streamConnected2 ? '已连接' : (selectedSmokeNvrId2 ? '未连接' : '未选择') }}
              </el-tag>
            </el-descriptions-item>
            <el-descriptions-item label="车牌（手填/信号）">
              <span v-if="plateNumber" class="plate-result-text">{{ plateNumber }}</span>
              <span v-else class="plate-result-empty">
                {{ plateRecognitionEnabled ? '未识别/未填写' : '未填写（车牌识别已关闭）' }}
              </span>
            </el-descriptions-item>
            <el-descriptions-item label="车牌颜色">
              {{ plateColor || '-' }}
            </el-descriptions-item>
            <el-descriptions-item v-if="plateRecognitionEnabled" label="OCR 状态">
              <el-tag :type="plateOcrTagType" size="small">{{ plateOcrStatusText }}</el-tag>
              <span style="margin-left: 6px">{{ plateOcrHint || plateOcrSourceLabel }}</span>
            </el-descriptions-item>
            <el-descriptions-item label="检测状态">
              <el-tag :type="statusTagType" size="small">{{ statusText }}</el-tag>
            </el-descriptions-item>
            <el-descriptions-item label="检测帧数">{{ totalFrames }}</el-descriptions-item>
            <el-descriptions-item label="检出黑烟帧">{{ smokeFrames }}</el-descriptions-item>
            <el-descriptions-item label="推理速度">{{ fps }} FPS</el-descriptions-item>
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
              label="开始时间"
            >
              {{ formatTimeOnly(detectStartTime) }}
            </el-descriptions-item>
            <el-descriptions-item
              v-if="detectEndTime"
              label="结束时间"
            >
              {{ formatTimeOnly(detectEndTime) }}
            </el-descriptions-item>
            <el-descriptions-item
              v-if="detectStartTime"
              label="检测时长"
            >
              {{ formatDuration(detectionDuration) }}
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

          <div v-if="plateRecognitionEnabled && plateOcrHistory.length" class="plate-ocr-history">
            <div class="plate-ocr-history-title">最近识别记录（验证用）</div>
            <el-table :data="plateOcrHistory" size="small" max-height="180" stripe>
              <el-table-column prop="time" label="时间" width="170" />
              <el-table-column prop="plate" label="车牌" min-width="120" />
              <el-table-column prop="source" label="来源" width="120" />
            </el-table>
          </div>
        </el-card>
      </div>
    </div>

    <!-- 车牌摄像头画面 + 可调识别框 -->
    <el-dialog
      v-model="plateDisplayVisible"
      title="车牌摄像头画面"
      width="880px"
      align-center
      class="plate-display-dialog"
      destroy-on-close
      @opened="onPlateDisplayOpened"
      @closed="onPlateDisplayClosed"
    >
      <p class="plate-display-tip">
        拖动红框移动，拖四角缩放识别区域；松开后自动同步到服务端 OCR。
      </p>
      <div class="plate-display-stage" ref="plateDisplayContainerRef">
        <img
          v-if="plateFeedUrl"
          ref="plateDisplayImgRef"
          class="plate-display-img"
          :src="plateFeedUrl"
          alt="车牌摄像头"
          @load="updatePlateRoiContainRect"
        />
        <div v-else class="video-placeholder">
          <el-icon :size="40"><VideoCamera /></el-icon>
          <p>请先启动车牌拉流</p>
        </div>
        <div
          v-if="plateDisplayVisible && plateFeedUrl"
          class="plate-roi-layer"
          :style="plateRoiLayerStyle"
        >
          <div
            class="plate-roi-box"
            :style="plateRoiBoxStyle"
            @pointerdown="onPlateRoiPointerDown($event, 'move')"
          >
            <span class="plate-roi-label">车牌识别框</span>
            <i
              v-for="h in plateRoiHandles"
              :key="h"
              class="plate-roi-handle"
              :class="`handle-${h}`"
              @pointerdown.stop="onPlateRoiPointerDown($event, h)"
            />
          </div>
        </div>
      </div>
    </el-dialog>

    <!-- 上报确认弹窗 -->
    <el-dialog v-model="reportDialogVisible" title="上报确认" width="700px" align-center class="report-dialog">
      <el-form :model="reportForm" label-width="140px" size="small">
        <el-divider content-position="left">上报内容清单</el-divider>
        <el-form-item label="图片数量">{{ smokeClips.length }} 张</el-form-item>
        <el-form-item label="视频信息">
          实时流检测 ({{ formatDuration(detectionDuration) }})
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

    <!-- 上报详情弹窗（与上报复核页共用） -->
    <ReportDetailDialog
      v-model="reportDetailDialogVisible"
      :record="currentReportDetail"
    />

    <!-- 系统资源监控条由布局 footer 统一提供，此处不再重复挂载 -->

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
import { ref, reactive, computed, onMounted, onUnmounted, onActivated, nextTick, watch } from 'vue'
import {
  VideoCamera, VideoPlay, VideoPause, Picture, Loading,
  Monitor, Upload, Document, FolderChecked, RefreshLeft
} from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import {
  startDetect as apiStartDetect,
  getDetectResult,
  stopDetect as apiStopDetect,
  submitReport as apiSubmitReport,
  isBackendAvailable,
  getClipVideoUrl,
  savePlateInfo as apiSavePlateInfo, loadPlateInfo as apiLoadPlateInfo
} from '@/api/black-smoke/video-test'
import { getReportHistory, getReportDetailNormalized } from '@/api/black-smoke/report-review'
import ReportDetailDialog from '@/components/black-smoke/ReportDetailDialog/index.vue'
import { getNvrConfigList } from '@/api/black-smoke/nvr-config'
import { getYoloConfig } from '@/api/black-smoke/yolo-config'
import { getRuntimeFeatures } from '@/api/black-smoke/system-config'
import { useDetectLine, type DetectLine } from '@/composables/useDetectLine'
import {
  createEmptyLineStates,
  emptyLineState,
  lineStatusLabel,
  lineStatusTagType,
  type LineWorkbenchState,
} from '@/composables/useCameraLineWorkbench'
import {
  startCameraStream as apiStartCameraStream,
  stopCameraStream as apiStopCameraStream,
  startCameraDetect as apiStartCameraDetect,
  stopCameraDetect as apiStopCameraDetect,
  getCameraSnapshotUrl,
  getCameraDetectStatus,
  getCameraDetectResult,
  getPlateOcrStatus as apiGetPlateOcrStatus,
  setPlateRoi as apiSetPlateRoi
} from '@/api/black-smoke/camera-detect'
import {
  getRingelmannTagType, getRingelmannColor, formatRingelmannLevel,
  formatDuration, formatDateTime, formatTimeOnly, getPlateColorText, toVlpnColorCode, fromVlpnColorCode
} from '@/utils/black-smoke/format'
import {
  UNREADABLE_NOTICE, readabilityText, getReadabilityTagType, applyReadabilityFromPayload
} from '@/utils/black-smoke/readability'
import type {
  SmokeClip, ReportData, NvrConfig
} from '@/types/black-smoke/common'

const { currentLine, detectLines, setDetectLine, setDetectLineCount } = useDetectLine()
const lineStates = reactive(createEmptyLineStates())
let lineSwitching = false

// === 视频/拉流相关 ===
const videoRef = ref<HTMLVideoElement>()
const videoContainerRef = ref<HTMLDivElement>()
const videoContainerRef2 = ref<HTMLDivElement>()
const smokeVideoRef = ref<HTMLVideoElement>()
const videoUrl = ref('')
const smokeVideoUrl = ref('')
const smokeVideoError = ref(false)
const smokeVideoGenerating = ref(false)
const smokeClipStart = ref(0)
const smokeClipEnd = ref(0)
const smokeClipDuration = ref(0)
const videoPlaying = ref(false)
const streamConnected = ref(false)
const streamConnected2 = ref(false)
const streamStarting = ref(false)
const streamId = ref('')
const streamId2 = ref('')
const taskId2 = ref('')
const snapshotUrl = ref('')
/** 停止拉流前冻结的最后一帧，避免画面瞬间空白闪烁 */
const frozenPreviewUrl = ref('')
const livePreviewImgRef = ref<HTMLImageElement>()
const anySmokeStreaming = computed(() => streamConnected.value || streamConnected2.value)
const smoke1FeedUrl = computed(() =>
  streamConnected.value && streamId.value ? `/api/camera/feed/${streamId.value}` : ''
)
const smoke2FeedUrl = computed(() =>
  streamConnected2.value && streamId2.value ? `/api/camera/feed/${streamId2.value}` : ''
)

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

function onSmokeVideoError() {
  smokeVideoError.value = true
}

function onSmokeVideoLoaded() {
  smokeVideoError.value = false
}

// === 合并标签页 + 联动 ===
const mergedTab = ref<'live' | 'clip'>('live')
const selectedIndex = ref(-1)
const lastSelectIndex = ref(-1)
const autoScroll = ref(true)
const mergedContainerRef = ref<HTMLDivElement>()

const feedUrl = computed(() => {
  if (!streamId.value) return ''
  return `/api/camera/feed/${streamId.value}`
})

/** 实时预览：优先黑烟流；仅车牌拉流时预览车牌流 */
const liveFeedUrl = computed(() => {
  if (streamConnected.value && streamId.value) {
    return `/api/camera/feed/${streamId.value}`
  }
  if (plateStreamConnected.value && plateStreamId.value) {
    return `/api/camera/feed/${plateStreamId.value}`
  }
  return ''
})

const livePreviewConnected = computed(
  () => !!(liveFeedUrl.value)
)

/** 实时流 或 冻结帧，保持同一 img，停止时不闪黑/占位符 */
const displayPreviewUrl = computed(
  () => liveFeedUrl.value || frozenPreviewUrl.value
)

const previewFrozen = computed(
  () => !livePreviewConnected.value && !!frozenPreviewUrl.value
)

const livePreviewSourceLabel = computed(() => {
  if (streamConnected.value && streamId.value) return '黑烟摄像头'
  if (plateStreamConnected.value && plateStreamId.value) return '车牌摄像头'
  return '-'
})

/** 从当前 MJPEG 画面抓取静止帧 */
function captureLivePreviewFrame() {
  const img = livePreviewImgRef.value
  if (!img?.naturalWidth || !img.naturalHeight) return
  try {
    const canvas = document.createElement('canvas')
    canvas.width = img.naturalWidth
    canvas.height = img.naturalHeight
    const ctx = canvas.getContext('2d')
    if (!ctx) return
    ctx.drawImage(img, 0, 0)
    frozenPreviewUrl.value = canvas.toDataURL('image/jpeg', 0.85)
  } catch {
    // 跨域等失败时忽略，仍尽量平滑断流
  }
}

function clearFrozenPreview() {
  frozenPreviewUrl.value = ''
}

// === 车牌 OCR 检测框（归一化相对画面）===
const PLATE_ROI_STORAGE_KEY = 'plate_ocr_roi_v1'
const DEFAULT_PLATE_ROI = { x: 0.15, y: 0.38, w: 0.7, h: 0.35 }
const plateRoi = ref({ ...DEFAULT_PLATE_ROI })
const plateRoiHandles = ['nw', 'ne', 'sw', 'se'] as const
type PlateRoiHandle = 'move' | typeof plateRoiHandles[number]
const plateRoiContain = ref({ left: 0, top: 0, width: 0, height: 0 })
let plateRoiDrag: {
  mode: PlateRoiHandle
  startX: number
  startY: number
  orig: { x: number; y: number; w: number; h: number }
} | null = null
let plateRoiSyncTimer: ReturnType<typeof setTimeout> | null = null

const plateDisplayVisible = ref(false)
const plateDisplayContainerRef = ref<HTMLDivElement>()
const plateDisplayImgRef = ref<HTMLImageElement>()
let plateDisplayResizeObserver: ResizeObserver | null = null

const plateFeedUrl = computed(() => {
  if (!plateStreamConnected.value || !plateStreamId.value) return ''
  return `/api/camera/feed/${plateStreamId.value}`
})

/** 弹窗内显示可拖拽识别框 */
const showPlateRoiBox = computed(
  () => plateDisplayVisible.value && !!plateFeedUrl.value
)

const plateRoiLayerStyle = computed(() => ({
  left: `${plateRoiContain.value.left}px`,
  top: `${plateRoiContain.value.top}px`,
  width: `${plateRoiContain.value.width}px`,
  height: `${plateRoiContain.value.height}px`,
}))

const plateRoiBoxStyle = computed(() => ({
  left: `${plateRoi.value.x * 100}%`,
  top: `${plateRoi.value.y * 100}%`,
  width: `${plateRoi.value.w * 100}%`,
  height: `${plateRoi.value.h * 100}%`,
}))

function clampPlateRoi(r: { x: number; y: number; w: number; h: number }) {
  let { x, y, w, h } = r
  x = Math.max(0, Math.min(0.92, x))
  y = Math.max(0, Math.min(0.92, y))
  w = Math.max(0.08, Math.min(1 - x, w))
  h = Math.max(0.08, Math.min(1 - y, h))
  return { x, y, w, h }
}

function loadPlateRoiFromStorage() {
  try {
    const raw = localStorage.getItem(PLATE_ROI_STORAGE_KEY)
    if (!raw) return
    const parsed = JSON.parse(raw)
    plateRoi.value = clampPlateRoi({
      x: Number(parsed.x),
      y: Number(parsed.y),
      w: Number(parsed.w),
      h: Number(parsed.h),
    })
  } catch {
    // ignore
  }
}

function savePlateRoiToStorage() {
  try {
    localStorage.setItem(PLATE_ROI_STORAGE_KEY, JSON.stringify(plateRoi.value))
  } catch {
    // ignore
  }
}

function updatePlateRoiContainRect() {
  const img = plateDisplayImgRef.value
  const box = plateDisplayContainerRef.value
  if (!img || !box) return
  const cw = box.clientWidth
  const ch = box.clientHeight
  const nw = img.naturalWidth || 1
  const nh = img.naturalHeight || 1
  if (nw <= 1 || nh <= 1) return
  const scale = Math.min(cw / nw, ch / nh)
  const dw = nw * scale
  const dh = nh * scale
  plateRoiContain.value = {
    left: (cw - dw) / 2,
    top: (ch - dh) / 2,
    width: dw,
    height: dh,
  }
}

async function syncPlateRoiToBackend() {
  if (!plateStreamId.value) return
  savePlateRoiToStorage()
  try {
    await apiSetPlateRoi(plateStreamId.value, plateRoi.value)
  } catch (e) {
    console.warn('同步车牌检测框失败', e)
  }
}

function scheduleSyncPlateRoi() {
  if (plateRoiSyncTimer) clearTimeout(plateRoiSyncTimer)
  plateRoiSyncTimer = setTimeout(() => {
    plateRoiSyncTimer = null
    syncPlateRoiToBackend()
  }, 280)
}

function onPlateRoiPointerDown(ev: PointerEvent, mode: PlateRoiHandle) {
  if (!showPlateRoiBox.value) return
  updatePlateRoiContainRect()
  plateRoiDrag = {
    mode,
    startX: ev.clientX,
    startY: ev.clientY,
    orig: { ...plateRoi.value },
  }
  ;(ev.target as HTMLElement).setPointerCapture?.(ev.pointerId)
  window.addEventListener('pointermove', onPlateRoiPointerMove)
  window.addEventListener('pointerup', onPlateRoiPointerUp)
  window.addEventListener('pointercancel', onPlateRoiPointerUp)
}

function onPlateRoiPointerMove(ev: PointerEvent) {
  if (!plateRoiDrag) return
  const { width, height } = plateRoiContain.value
  if (width < 8 || height < 8) return
  const dx = (ev.clientX - plateRoiDrag.startX) / width
  const dy = (ev.clientY - plateRoiDrag.startY) / height
  const o = plateRoiDrag.orig
  let next = { ...o }
  const mode = plateRoiDrag.mode
  if (mode === 'move') {
    next.x = o.x + dx
    next.y = o.y + dy
  } else {
    if (mode.includes('e')) next.w = o.w + dx
    if (mode.includes('s')) next.h = o.h + dy
    if (mode.includes('w')) {
      next.x = o.x + dx
      next.w = o.w - dx
    }
    if (mode.includes('n')) {
      next.y = o.y + dy
      next.h = o.h - dy
    }
  }
  plateRoi.value = clampPlateRoi(next)
}

function onPlateRoiPointerUp() {
  plateRoiDrag = null
  window.removeEventListener('pointermove', onPlateRoiPointerMove)
  window.removeEventListener('pointerup', onPlateRoiPointerUp)
  window.removeEventListener('pointercancel', onPlateRoiPointerUp)
  scheduleSyncPlateRoi()
}

async function applyPlateRoiOnStreamStart() {
  loadPlateRoiFromStorage()
  await nextTick()
  updatePlateRoiContainRect()
  await syncPlateRoiToBackend()
}

function openPlateDisplayDialog() {
  if (!plateStreamConnected.value || !plateStreamId.value) {
    ElMessage.warning('请先启动车牌拉流')
    return
  }
  plateDisplayVisible.value = true
}

async function onPlateDisplayOpened() {
  loadPlateRoiFromStorage()
  await nextTick()
  updatePlateRoiContainRect()
  setTimeout(updatePlateRoiContainRect, 400)
  await syncPlateRoiToBackend()
  const box = plateDisplayContainerRef.value
  if (box && typeof ResizeObserver !== 'undefined') {
    plateDisplayResizeObserver?.disconnect()
    plateDisplayResizeObserver = new ResizeObserver(() => updatePlateRoiContainRect())
    plateDisplayResizeObserver.observe(box)
  }
}

function onPlateDisplayClosed() {
  plateDisplayResizeObserver?.disconnect()
  plateDisplayResizeObserver = null
  if (plateRoiDrag) onPlateRoiPointerUp()
}

// === NVR 配置 ===
const nvrList = ref<NvrConfig[]>([])
const selectedSmokeNvrId = ref<number | null>(null)
const selectedSmokeNvrId2 = ref<number | null>(null)
const selectedPlateNvrId = ref<number | null>(null)
const plateRecognitionEnabled = ref(false)
/** YOLO 并行路数（只读，来自系统配置，1～6） */
const parallelLimit = ref(3)
const nvrConfig = ref<NvrConfig>({
  id: 1,
  ip: '192.168.1.100',
  port: 554,
  account: 'admin',
  password: '******',
  channel: 1,
  streamType: 'main',
  rtspUrl: 'rtsp://admin:***@192.168.1.100:554/stream1/main',
  status: 'normal'
})
const nvrConfig2 = ref<NvrConfig | null>(null)
const plateNvrConfig = ref<NvrConfig | null>(null)
const plateStreamId = ref('')
const plateStreamConnected = ref(false)
const plateStreamStarting = ref(false)

/** 是否同一物理摄像头（ip+port+通道） */
function sameCamera(a: Partial<NvrConfig> | null | undefined, b: Partial<NvrConfig> | null | undefined): boolean {
  if (!a?.ip || !b?.ip) return false
  return (
    String(a.ip) === String(b.ip) &&
    Number(a.port || 554) === Number(b.port || 554) &&
    Number(a.channel || 1) === Number(b.channel || 1)
  )
}

/** 该 NVR 正在作为黑烟拉流 → 车牌侧不可再选/启动 */
function isNvrStreamingAsSmoke(item: NvrConfig): boolean {
  if (!streamConnected.value) return false
  return sameCamera(item, nvrConfig.value)
}

/** 该 NVR 正在作为车牌拉流 → 黑烟侧不可再选/启动 */
function isNvrStreamingAsPlate(item: NvrConfig): boolean {
  if (!plateStreamConnected.value || !plateNvrConfig.value) return false
  return sameCamera(item, plateNvrConfig.value)
}

const smokeStartBlockedByPlate = computed(() => {
  if (!plateStreamConnected.value || !plateNvrConfig.value) return false
  return sameCamera(nvrConfig.value, plateNvrConfig.value)
})

const plateStartBlockedBySmoke = computed(() => {
  if (!streamConnected.value || !plateNvrConfig.value) return false
  return sameCamera(nvrConfig.value, plateNvrConfig.value)
})

function nvrOptionLabel(item: NvrConfig, _role: 'smoke' | 'plate' = 'smoke'): string {
  return `${item.ip}:${item.port} 通道${item.channel || 1}`
}

function applyNvrToConfig(target: 'smoke' | 'smoke2' | 'plate', id: number | null) {
  if (id == null) {
    if (target === 'plate') plateNvrConfig.value = null
    if (target === 'smoke2') nvrConfig2.value = null
    return
  }
  const found = nvrList.value.find(n => n.id === id) || null
  if (target === 'smoke' && found) {
    nvrConfig.value = { ...found }
    const ch = found.channel || 1
    videoFileName.value = `${found.ip || 'NVR'}_通道${ch}`
  }
  if (target === 'smoke2') {
    nvrConfig2.value = found ? { ...found } : null
  }
  if (target === 'plate') {
    plateNvrConfig.value = found ? { ...found } : null
  }
}

function onSmokeNvrChange(id: number | null) {
  applyNvrToConfig('smoke', id)
}

function onSmokeNvr2Change(id: number | null) {
  applyNvrToConfig('smoke2', id)
}

function onPlateNvrChange(id: number | null) {
  applyNvrToConfig('plate', id)
}

// === 检测相关 ===
const detecting = ref(false)
const startingDetect = ref(false)
const detectCompleted = ref(false)
const detectionFinalized = ref(false)
const readabilityStatus = ref('')
const readabilityLabel = ref('')
const resetting = ref(false)
const detectionDuration = ref(0)
const detectStartTime = ref<Date | null>(null)
const detectEndTime = ref<Date | null>(null)
const totalFrames = ref(0)
const smokeFrames = ref(0)
const fps = ref(0)
/** 副摄独立统计（叠加层用） */
const totalFrames2 = ref(0)
const smokeFrames2 = ref(0)
const fps2 = ref(0)
const ringelmannLevel = ref(0)
const videoPlaybackRate = ref(1)

// === Canvas叠加（主摄 + 副摄） ===
const canvasRef = ref<HTMLCanvasElement>()
const canvasRef2 = ref<HTMLCanvasElement>()
const canvasAnimId = ref<number | null>(null)
const smokeClips = ref<SmokeClip[]>([])
const evidenceClipsData = ref<SmokeClip[]>([])
const latestDetectedImage = ref<{ url: string; confidence: number; timestamp: string } | null>(null)
const latestImageSlots = ref<string[]>(['', ''])
const latestImageOpacity = ref<number[]>([0, 0])
const activeSlot = ref(0)
let latestImageSwitchId = 0
const latestResultPreviewList = computed(() => {
  const src = latestImageSlots.value[activeSlot.value]
  return src ? [src] : []
})
const taskId = ref('')

function stopLineTimers() {
  if (detectTimer) {
    clearInterval(detectTimer)
    detectTimer = null
  }
  if (durationTimer) {
    clearInterval(durationTimer)
    durationTimer = null
  }
  if (canvasAnimId.value) {
    cancelAnimationFrame(canvasAnimId.value)
    canvasAnimId.value = null
  }
}

function resumeLineTimersIfDetecting() {
  if (!detecting.value) return
  if (!durationTimer) {
    durationTimer = setInterval(() => {
      detectionDuration.value++
    }, 1000)
  }
  if (!detectTimer) {
    detectTimer = setInterval(pollDetectResult, 1000)
  }
  nextTick(() => {
    try {
      startCanvasDraw()
    } catch {
      /* ignore */
    }
  })
}

function snapshotActiveLine(line: DetectLine = currentLine.value) {
  const slot = lineStates[line] || emptyLineState()
  slot.streamConnected = streamConnected.value
  slot.streamConnected2 = streamConnected2.value
  slot.streamId = streamId.value
  slot.streamId2 = streamId2.value
  slot.taskId = taskId.value
  slot.taskId2 = taskId2.value
  slot.detecting = detecting.value
  slot.detectCompleted = detectCompleted.value
  slot.detectionFinalized = detectionFinalized.value
  slot.selectedSmokeNvrId = selectedSmokeNvrId.value
  slot.selectedSmokeNvrId2 = selectedSmokeNvrId2.value
  slot.nvrConfig = nvrConfig.value ? { ...nvrConfig.value } : null
  slot.nvrConfig2 = nvrConfig2.value ? { ...nvrConfig2.value } : null
  slot.smokeClips = [...smokeClips.value]
  slot.evidenceClipsData = [...evidenceClipsData.value]
  slot.detectionList = [...detectionList.value]
  slot.totalFrames = totalFrames.value
  slot.smokeFrames = smokeFrames.value
  slot.fps = fps.value
  slot.totalFrames2 = totalFrames2.value
  slot.smokeFrames2 = smokeFrames2.value
  slot.fps2 = fps2.value
  slot.ringelmannLevel = ringelmannLevel.value
  slot.readabilityStatus = readabilityStatus.value
  slot.readabilityLabel = readabilityLabel.value
  slot.detectionDuration = detectionDuration.value
  slot.detectStartTime = detectStartTime.value
  slot.detectEndTime = detectEndTime.value
  slot.latestDetectedImage = latestDetectedImage.value
    ? { ...latestDetectedImage.value }
    : null
  slot.latestImageSlots = [...latestImageSlots.value]
  slot.latestImageOpacity = [...latestImageOpacity.value]
  slot.activeSlot = activeSlot.value
  slot.frozenPreviewUrl = frozenPreviewUrl.value
  slot.videoFileName = videoFileName.value
  slot.smokeVideoUrl = smokeVideoUrl.value
  slot.smokeVideoError = smokeVideoError.value
  slot.smokeVideoGenerating = smokeVideoGenerating.value
  slot.plateNumber = plateNumber.value
  slot.plateColor = plateColor.value
  slot.reportStatus = reportStatus.value
  slot.selectedIndex = selectedIndex.value
  slot.mergedTab = mergedTab.value
  lineStates[line] = slot
}

function restoreLine(line: DetectLine) {
  const slot: LineWorkbenchState = lineStates[line] || emptyLineState()
  streamConnected.value = !!slot.streamConnected
  streamConnected2.value = !!slot.streamConnected2
  streamId.value = slot.streamId || ''
  streamId2.value = slot.streamId2 || ''
  taskId.value = slot.taskId || ''
  taskId2.value = slot.taskId2 || ''
  detecting.value = !!slot.detecting
  detectCompleted.value = !!slot.detectCompleted
  detectionFinalized.value = !!slot.detectionFinalized
  selectedSmokeNvrId.value = slot.selectedSmokeNvrId
  selectedSmokeNvrId2.value = slot.selectedSmokeNvrId2
  if (slot.nvrConfig) {
    nvrConfig.value = { ...slot.nvrConfig }
  }
  nvrConfig2.value = slot.nvrConfig2 ? { ...slot.nvrConfig2 } : null
  smokeClips.value = [...(slot.smokeClips || [])]
  evidenceClipsData.value = [...(slot.evidenceClipsData || [])]
  detectionList.value = [...(slot.detectionList || [])]
  totalFrames.value = slot.totalFrames || 0
  smokeFrames.value = slot.smokeFrames || 0
  fps.value = slot.fps || 0
  totalFrames2.value = slot.totalFrames2 || 0
  smokeFrames2.value = slot.smokeFrames2 || 0
  fps2.value = slot.fps2 || 0
  ringelmannLevel.value = slot.ringelmannLevel || 0
  readabilityStatus.value = slot.readabilityStatus || ''
  readabilityLabel.value = slot.readabilityLabel || ''
  detectionDuration.value = slot.detectionDuration || 0
  detectStartTime.value = slot.detectStartTime
  detectEndTime.value = slot.detectEndTime
  latestDetectedImage.value = slot.latestDetectedImage
    ? { ...slot.latestDetectedImage }
    : null
  latestImageSlots.value = [...(slot.latestImageSlots || ['', ''])]
  latestImageOpacity.value = [...(slot.latestImageOpacity || [0, 0])]
  activeSlot.value = slot.activeSlot || 0
  frozenPreviewUrl.value = slot.frozenPreviewUrl || ''
  videoFileName.value = slot.videoFileName || '摄像头'
  smokeVideoUrl.value = slot.smokeVideoUrl || ''
  smokeVideoError.value = !!slot.smokeVideoError
  smokeVideoGenerating.value = !!slot.smokeVideoGenerating
  plateNumber.value = slot.plateNumber || ''
  plateColor.value = slot.plateColor || ''
  reportStatus.value = slot.reportStatus || 'pending'
  selectedIndex.value = slot.selectedIndex ?? -1
  mergedTab.value = slot.mergedTab || 'live'
  startingDetect.value = false
  streamStarting.value = false
}

function activeLineStatusSnapshot(): LineWorkbenchState {
  return {
    ...(lineStates[currentLine.value] || emptyLineState()),
    streamConnected: streamConnected.value,
    streamConnected2: streamConnected2.value,
    detecting: detecting.value,
    detectCompleted: detectCompleted.value,
  }
}

function lineStatusText(line: DetectLine) {
  const s =
    line === currentLine.value
      ? activeLineStatusSnapshot()
      : (lineStates[line] || emptyLineState())
  return lineStatusLabel(s)
}

function lineStatusTag(line: DetectLine) {
  const s =
    line === currentLine.value
      ? activeLineStatusSnapshot()
      : (lineStates[line] || emptyLineState())
  return lineStatusTagType(s)
}

function onSelectDetectLine(line: DetectLine) {
  if (line === currentLine.value) return
  setDetectLine(line)
}

/** 检测结果详情列表 */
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

/** 同步 smokeClips 到 detectionList */
function syncDetectionList() {
  const existingMap = new Map(detectionList.value.map(item => [item.index, item]))
  const currentPlate = plateNumber.value || '未识别'
  const currentPlateColor = plateColor.value || '未知'
  detectionList.value = smokeClips.value.map((clip, index) => {
    const existing = existingMap.get(index)
    return {
      index,
      time: `${clip.timestamp.toFixed(1)}s`,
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

/** 合并容器滚动事件 */
function onMergedScroll() {
  const el = mergedContainerRef.value
  if (!el) return
  autoScroll.value = (el.scrollHeight - el.scrollTop - el.clientHeight) < 20
}

/** 联动：点击历史黑烟结果 → 回显到「最新黑烟检测结果」 */
async function selectDetection(index: number) {
  if (index < 0 || index >= smokeClips.value.length) return
  // 检测进行中以实时最新帧为准；结束后才允许点击历史回显
  if (detecting.value) {
    ElMessage.info('检测进行中，最新结果自动刷新；结束后可点击历史帧回显')
    return
  }

  selectedIndex.value = index
  lastSelectIndex.value = index
  autoScroll.value = false

  const clip = smokeClips.value[index]
  if (!clip?.imageUrl) {
    ElMessage.warning('该帧图片不可用')
    return
  }

  await replaceLatestResult(clip)

  if (lastSelectIndex.value !== index) return

  nextTick(() => {
    if (lastSelectIndex.value !== index) return
    const container = mergedContainerRef.value
    if (container) {
      const rowEl = container.children[index] as HTMLElement | undefined
      if (rowEl) {
        rowEl.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
      }
    }
  })
}

// === 后端状态 ===
const backendAvailable = ref(false)
const usingMock = ref(false)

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
const mode = 'camera' as const
const plateNumber = ref('')
const plateColor = ref('')
const plateOcrRunning = ref(false)
const plateOcrBackends = ref<string[]>([])
const plateOcrTime = ref('')
const plateOcrSource = ref('')
const plateOcrRaw = ref('')
const plateOcrLastTry = ref('')
const plateOcrMiss = ref(false)
const plateOcrBlur = ref(0)
const plateOcrBlurOk = ref(true)
const plateOcrScore = ref(0)
const plateOcrReason = ref('')
const plateOcrPending = ref('')
const plateOcrPendingHits = ref(0)
const plateOcrDone = ref(false)
const plateOcrHint = ref('')
const plateOcrHistory = ref<Array<{ plate: string; time: string; source: string }>>([])
let plateOcrPollTimer: ReturnType<typeof setInterval> | null = null

const plateOcrSourceLabel = computed(() => {
  const s = plateOcrSource.value
  if (!s) return '-'
  if (s === 'ocr_preview') return '拉流预览OCR'
  if (s === 'ocr_rtsp') return '检测中OCR'
  if (s === 'manual') return '手动录入'
  return s
})

const plateOcrStatusText = computed(() => {
  if (!plateStreamConnected.value) return '未拉流'
  if (!plateOcrBackends.value.length) return '无引擎'
  if (!plateOcrRunning.value) return '已停止'
  if (plateOcrReason.value === 'cooldown' || (plateOcrHint.value || '').includes('秒后再次识别')) {
    return '已识别·冷却后再识'
  }
  if (plateOcrReason.value === 'static_skip') return '画面静止·跳过'
  if (!plateOcrBlurOk.value || plateOcrReason.value === 'blurry') return '车牌模糊·3秒后重试'
  if (plateOcrPending.value) return `确认中 ${plateOcrPendingHits.value}`
  return '识别中'
})

const plateOcrTagType = computed(() => {
  if (!plateStreamConnected.value) return 'info'
  if (plateOcrReason.value === 'cooldown') return 'success'
  if (!plateOcrBlurOk.value || plateOcrReason.value === 'blurry') return 'warning'
  if (plateOcrRunning.value) return 'success'
  return 'info'
})

const plateRecognizeHint = computed(() => {
  if (!plateStreamConnected.value) return '-'
  if (!plateOcrBackends.value.length) return '无OCR引擎，无法自动识牌'
  if (plateOcrReason.value === 'cooldown' || (plateOcrHint.value || '').includes('秒后再次识别')) {
    return plateOcrHint.value || '已识别，5秒后再次识别…'
  }
  if (!plateOcrBlurOk.value || plateOcrReason.value === 'blurry' || plateOcrHint.value === '车牌模糊') {
    return '车牌模糊，3秒后再次识别…'
  }
  if (plateOcrPending.value) {
    return `候选「${plateOcrPending.value}」确认中`
  }
  if (!plateOcrRunning.value) return 'OCR已停止'
  if (plateOcrRaw.value) return '已读到文字但未达高置信，继续识别中…'
  return '识别中…请保证车牌在画面正中/中下部清晰可读'
})

function stopPlateOcrPolling() {
  if (plateOcrPollTimer) {
    clearInterval(plateOcrPollTimer)
    plateOcrPollTimer = null
  }
}

async function refreshPlateOcrStatus() {
  if (!plateStreamId.value) return
  try {
    const res = await apiGetPlateOcrStatus(
      detecting.value ? taskId.value : undefined,
      plateStreamId.value
    )
    const data = res?.data || {}
    plateOcrBackends.value = Array.isArray(data.backends) ? data.backends : []
    plateOcrRunning.value = !!data.ocr_running
    plateOcrRaw.value = data.ocr_raw || ''
    plateOcrLastTry.value = data.ocr_last_try || ''
    plateOcrMiss.value = !!data.ocr_miss
    plateOcrBlur.value = Number(data.ocr_blur || 0)
    plateOcrBlurOk.value = data.ocr_blur_ok !== false
    plateOcrScore.value = Number(data.ocr_score || 0)
    plateOcrReason.value = data.ocr_reason || ''
    plateOcrPending.value = data.ocr_pending || ''
    plateOcrPendingHits.value = Number(data.ocr_pending_hits || 0)
    plateOcrDone.value = !!data.ocr_done
    plateOcrHint.value = data.ocr_hint || ''
    // 持续识别：不再因识别成功停止轮询
    if (Array.isArray(data.history)) {
      plateOcrHistory.value = data.history.slice().reverse()
    }
    if (data.plate && data.plate !== plateNumber.value) {
      plateNumber.value = data.plate
      plateColor.value = data.plateColor || plateColor.value
      plateOcrTime.value = data.plate_time || ''
      plateOcrSource.value = data.source || ''
      ElMessage.success(`识别到车牌：${data.plate}`)
    } else if (data.plate) {
      plateNumber.value = data.plate
      plateColor.value = data.plateColor || plateColor.value
      plateOcrTime.value = data.plate_time || plateOcrTime.value
      plateOcrSource.value = data.source || plateOcrSource.value
    }
  } catch (e) {
    console.warn('轮询车牌 OCR 状态失败:', e)
  }
}

function startPlateOcrPolling() {
  stopPlateOcrPolling()
  refreshPlateOcrStatus()
  plateOcrPollTimer = setInterval(refreshPlateOcrStatus, 2000)
}

/** 上报/程序回填车牌时跳过 input@change 自动保存 */
let suppressPlateAutoSave = false

async function handleSavePlate(opts: { silent?: boolean } = {}) {
  if (!plateNumber.value.trim()) {
    if (!opts.silent) ElMessage.warning('请输入车牌号')
    return
  }
  // 双路时同步当前主/辅任务，绝不广播到其它历史摄像头任务
  const tids = [taskId.value, taskId2.value].filter(Boolean)
  const res = await apiSavePlateInfo(
    mode,
    plateNumber.value.trim(),
    plateColor.value,
    tids.length ? tids : undefined,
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
  const res = await apiLoadPlateInfo(mode)
  if (res.plate) {
    suppressPlateAutoSave = true
    plateNumber.value = res.plate
    plateColor.value = res.plateColor || ''
    detectionList.value.forEach(item => {
      item.plate = res.plate || '未识别'
      item.plateColor = res.plateColor || ''
    })
    await nextTick()
    suppressPlateAutoSave = false
  }
}

function savePlateInfo() {
  if (suppressPlateAutoSave) return
  if (plateNumber.value.trim()) {
    handleSavePlate()
  }
}

// === 视频文件名 ===
const videoFileName = ref('摄像头')

// === 定时器 ===
let detectTimer: ReturnType<typeof setInterval> | null = null
let durationTimer: ReturnType<typeof setInterval> | null = null
const RESULT_CARD_RENDER_DELAY_MS = 800
let resultCardRenderTimer: number | null = null

// === 配置更新WebSocket ===
let configWs: WebSocket | null = null

// === Mock 视频录制 ===
let mockStreamRecorder: MediaRecorder | null = null
let mockStreamChunks: Blob[] = []

function scrollMergedToBottom() {
  if (!autoScroll.value) return
  nextTick(() => {
    requestAnimationFrame(() => {
      const container = mergedContainerRef.value
      if (container && autoScroll.value) {
        container.scrollTop = container.scrollHeight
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

    // 仅检测中自动跳到最新行；结束后保留用户选中，便于点击回显
    if (detecting.value) {
      const clipCount = smokeClips.value.length
      if (clipCount > 0) {
        selectedIndex.value = clipCount - 1
      }
      scrollMergedToBottom()
    }
  }, RESULT_CARD_RENDER_DELAY_MS)
}

// === 黑烟帧列表同步：检测中最新结果实时跟随；结束后点击历史行回显 ===
watch(() => smokeClips.value.length, (clipCount) => {
  if (clipCount === 0) {
    clearResultCardRenderTimer()
    syncDetectionList()
    selectedIndex.value = 0
    return
  }

  // 历史列表按帧立即同步，便于查看检测过程中的每一帧结果
  syncDetectionList()

  const latestClip = smokeClips.value[clipCount - 1]
  if (detecting.value && latestClip?.imageUrl) {
    // 检测进行中：最新黑烟检测结果始终显示实时最新帧
    replaceLatestResult(latestClip)
    selectedIndex.value = clipCount - 1
    scrollMergedToBottom()
  } else {
    // 检测已结束：不自动覆盖最新结果，保留用户点击回显
    scheduleResultCardRender()
  }
}, { flush: 'post' })

// === 计算属性 ===
const statusText = computed(() => {
  if (detecting.value) return '检测中'
  if (detectCompleted.value) return '已完成'
  if (streamConnected.value) return '就绪'
  return '待连接'
})

const statusTagType = computed<'info' | 'warning' | 'success' | 'danger'>(() => {
  if (detecting.value) return 'warning'
  if (detectCompleted.value) return 'success'
  if (streamConnected.value) return 'info'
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

// === 后端URL处理 ===
function getBackendUrl(path: string): string {
  if (!path) return ''
  if (path.startsWith('http')) return path
  return path
}

// === Canvas叠加绘制（主/副摄各一块） ===
function paintDetectOverlay(
  canvas: HTMLCanvasElement | undefined,
  container: HTMLDivElement | undefined,
  stats: { total: number; smoke: number; fps: number }
) {
  if (!canvas || !container) return
  const dpr = window.devicePixelRatio || 1
  const displayWidth = container.clientWidth
  const displayHeight = container.clientHeight
  if (displayWidth <= 0 || displayHeight <= 0) return

  if (canvas.width !== displayWidth * dpr || canvas.height !== displayHeight * dpr) {
    canvas.width = displayWidth * dpr
    canvas.height = displayHeight * dpr
    canvas.style.width = displayWidth + 'px'
    canvas.style.height = displayHeight + 'px'
  }

  const ctx = canvas.getContext('2d')
  if (!ctx) return

  ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
  ctx.clearRect(0, 0, displayWidth, displayHeight)

  const padding = 12
  const lineHeight = 20
  let y = padding + lineHeight

  ctx.font = 'bold 14px "Microsoft YaHei", sans-serif'
  ctx.textBaseline = 'top'

  const status = detecting.value ? '进行中' : (detectCompleted.value ? '已完成' : '待检测')
  ctx.fillStyle = detecting.value ? '#67C23A' : (detectCompleted.value ? '#409EFF' : '#909399')
  ctx.fillText(`检测状态: ${status}`, padding, y)
  y += lineHeight

  ctx.fillStyle = '#E6A23C'
  ctx.font = '13px "Microsoft YaHei", sans-serif'
  ctx.fillText(`已处理: ${stats.total} 帧`, padding, y)
  y += lineHeight

  ctx.fillStyle = '#F56C6C'
  ctx.fillText(`检出黑烟: ${stats.smoke} 帧`, padding, y)
  y += lineHeight

  ctx.fillStyle = '#409EFF'
  ctx.fillText(`推理速度: ${Number(stats.fps || 0).toFixed(1)} FPS`, padding, y)
}

function startCanvasDraw() {
  if (canvasAnimId.value) {
    cancelAnimationFrame(canvasAnimId.value)
    canvasAnimId.value = null
  }

  const draw = () => {
    paintDetectOverlay(canvasRef.value, videoContainerRef.value, {
      total: totalFrames.value,
      smoke: smokeFrames.value,
      fps: fps.value
    })
    if (taskId2.value) {
      paintDetectOverlay(canvasRef2.value, videoContainerRef2.value, {
        total: totalFrames2.value,
        smoke: smokeFrames2.value,
        fps: fps2.value
      })
    }
    if (detecting.value) {
      canvasAnimId.value = requestAnimationFrame(draw)
    } else {
      canvasAnimId.value = null
    }
  }

  nextTick(() => {
    draw()
  })
}

// === 方法 ===
function createDefaultReport(): ReportData {
  const now = new Date()
  return {
    InspectionNum: `INS_${now.getTime()}`,
    StationCode: '44060501',
    VLPN: '',
    VLPNColor: '01',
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

/** 初始化 Mock 视频 */
async function initMockVideo() {
  const canvas = document.createElement('canvas')
  canvas.width = 640
  canvas.height = 360
  const ctx = canvas.getContext('2d')
  if (!ctx) return

  const stream = canvas.captureStream(30)
  const mimeTypes = ['video/webm;codecs=vp9', 'video/webm;codecs=vp8', 'video/webm']
  let mimeType = ''
  for (const mt of mimeTypes) {
    if (MediaRecorder.isTypeSupported(mt)) {
      mimeType = mt
      break
    }
  }
  if (!mimeType) return

  mockStreamRecorder = new MediaRecorder(stream, { mimeType })
  mockStreamChunks = []

  mockStreamRecorder.ondataavailable = (e) => {
    if (e.data.size > 0) mockStreamChunks.push(e.data)
  }

  mockStreamRecorder.onstop = () => {
    const blob = new Blob(mockStreamChunks, { type: mimeType })
    videoUrl.value = URL.createObjectURL(blob)
    mockStreamChunks = []
  }

  mockStreamRecorder.start()

  const duration = 4000
  const startTime = Date.now()

  const drawFrame = () => {
    const elapsed = Date.now() - startTime
    const progress = (elapsed % duration) / duration

    ctx.fillStyle = '#1a1a2e'
    ctx.fillRect(0, 0, canvas.width, canvas.height)

    const barWidth = canvas.width * 0.3
    const barHeight = canvas.height * 0.4
    const barX = (canvas.width - barWidth) / 2
    const barY = (canvas.height - barHeight) / 2

    const gradient = ctx.createLinearGradient(barX, barY, barX + barWidth, barY)
    gradient.addColorStop(0, '#11998e')
    gradient.addColorStop(1, '#38ef7d')
    ctx.fillStyle = gradient
    ctx.fillRect(barX, barY, barWidth, barHeight * progress)

    ctx.fillStyle = '#ffffff'
    ctx.font = 'bold 22px Arial'
    ctx.textAlign = 'center'
    ctx.fillText('机动车黑烟检测系统', canvas.width / 2, 60)

    ctx.font = '16px Arial'
    ctx.fillStyle = '#b0b0b0'
    ctx.fillText(`RTSP 实时流模拟 - ${nvrConfig.value.ip}`, canvas.width / 2, 100)

    ctx.font = '14px Arial'
    ctx.fillStyle = '#888'
    const timeStr = formatDateTime(new Date())
    ctx.fillText(timeStr, canvas.width / 2, canvas.height - 20)

    if (elapsed < duration + 200) {
      requestAnimationFrame(drawFrame)
    } else {
      mockStreamRecorder?.stop()
    }
  }
  drawFrame()
}

function onVideoPlay() {
  videoPlaying.value = true
}

function onVideoPause() {
  videoPlaying.value = false
}

function onVideoEnded() {
  if (streamConnected.value && videoRef.value) {
    videoRef.value.currentTime = 0
    videoRef.value.play()
  }
}

/** 按当前下拉选中项同步配置（不重置用户选择） */
function syncSelectedNvrConfigsFromList() {
  if (selectedSmokeNvrId.value != null) {
    const found = nvrList.value.find(n => n.id === selectedSmokeNvrId.value)
    if (found) {
      nvrConfig.value = { ...found }
      const ch = found.channel || 1
      videoFileName.value = `${found.ip || 'NVR'}_通道${ch}`
    }
  }
  if (selectedSmokeNvrId2.value != null) {
    const found = nvrList.value.find(n => n.id === selectedSmokeNvrId2.value)
    nvrConfig2.value = found ? { ...found } : null
  } else {
    nvrConfig2.value = null
  }
  if (selectedPlateNvrId.value != null) {
    const found = nvrList.value.find(n => n.id === selectedPlateNvrId.value)
    plateNvrConfig.value = found ? { ...found } : null
  } else {
    plateNvrConfig.value = null
  }
}

/** 仅刷新 NVR 列表，保留当前黑烟/车牌选择 */
async function refreshNvrListKeepSelection() {
  const nvrRes = await getNvrConfigList(currentLine.value)
  const list = (nvrRes.list || []) as NvrConfig[]
  nvrList.value = list
  syncSelectedNvrConfigsFromList()
}

async function startOneSmokeStream(cfg: NvrConfig): Promise<string> {
  const result = await apiStartCameraStream({
    ip: cfg.ip,
    port: cfg.port,
    account: cfg.account,
    password: cfg.password,
    channel: cfg.channel,
    stream_type: cfg.streamType || 'main',
    nvr_config_id: cfg.id,
    rtspUrl: cfg.rtspUrl || '',
    role: 'smoke',
    line: currentLine.value
  })
  if (result.status !== 'ok' || !result.stream_id) {
    throw new Error(result.message || '摄像头连接失败')
  }
  return result.stream_id as string
}

/** 启动双路黑烟拉流 */
async function startStream() {
  streamStarting.value = true
  try {
    await refreshNvrListKeepSelection()
  } catch {
    /* ignore */
  }

  if (!nvrConfig.value?.ip) {
    ElMessage.error('请先选择黑烟摄像头 1')
    streamStarting.value = false
    return
  }
  if (
    selectedSmokeNvrId2.value != null &&
    selectedSmokeNvrId.value === selectedSmokeNvrId2.value
  ) {
    ElMessage.error('两路黑烟不可选同一摄像头')
    streamStarting.value = false
    return
  }

  const ok: string[] = []
  const fail: string[] = []
  try {
    const sid1 = await startOneSmokeStream(nvrConfig.value)
    streamId.value = sid1
    streamConnected.value = true
    ok.push('主摄')
    clearFrozenPreview()
    const ch = nvrConfig.value.channel || 1
    videoFileName.value = `${nvrConfig.value.ip || 'NVR'}_通道${ch}`

    if (nvrConfig2.value?.ip) {
      try {
        const sid2 = await startOneSmokeStream(nvrConfig2.value)
        streamId2.value = sid2
        streamConnected2.value = true
        ok.push('副摄')
      } catch (e: any) {
        fail.push(`副摄: ${e?.message || '失败'}`)
      }
    }
    if (ok.length) {
      ElMessage.success(
        `已启动拉流：${ok.join('、')}` + (fail.length ? `（${fail.join('；')}）` : '')
      )
    } else {
      ElMessage.error(fail.join('；') || '拉流失败')
    }
    await nextTick()
    snapshotActiveLine(currentLine.value)
  } catch (e: any) {
    console.error('启动拉流失败:', e)
    ElMessage.error(e?.message || '摄像头连接失败')
  } finally {
    streamStarting.value = false
    snapshotActiveLine(currentLine.value)
  }
}

/** 停止双路拉流（并行，避免串行等待翻倍）——仅当前线 */
async function stopStream() {
  if (detecting.value) {
    ElMessage.warning('请先结束检测再停止拉流')
    return
  }
  captureLivePreviewFrame()
  const sids = [streamId.value, streamId2.value].filter(Boolean)
  await Promise.all(
    sids.map(sid => apiStopCameraStream(sid).catch(() => null))
  )
  streamConnected.value = false
  streamConnected2.value = false
  streamId.value = ''
  streamId2.value = ''
  snapshotActiveLine(currentLine.value)
  ElMessage.info('已停止双路拉流')
}

async function startPlateStream() {
  if (!plateRecognitionEnabled.value) {
    ElMessage.warning('车牌识别功能已关闭；请在系统配置中开启')
    return
  }
  if (!plateNvrConfig.value) {
    ElMessage.warning('请先选择车牌摄像头')
    return
  }
  if (plateStartBlockedBySmoke.value) {
    ElMessage.warning('该摄像头正在作为黑烟拉流，请先停止黑烟拉流')
    return
  }
  plateStreamStarting.value = true
  try {
    const cfg = plateNvrConfig.value
    const result = await apiStartCameraStream({
      ip: cfg.ip,
      port: cfg.port,
      account: cfg.account,
      password: cfg.password,
      channel: cfg.channel,
      stream_type: cfg.streamType || 'main',
      nvr_config_id: cfg.id,
      rtspUrl: cfg.rtspUrl || '',
      role: 'plate',
      line: currentLine.value,
    })
    if (result.status !== 'ok') {
      ElMessage.error(result.message || '车牌拉流失败')
      return
    }
    plateStreamId.value = result.stream_id || ''
    plateStreamConnected.value = true
    plateOcrBackends.value = Array.isArray(result.plate_ocr_backends)
      ? result.plate_ocr_backends
      : []
    plateOcrRunning.value = !!result.plate_ocr_started
    startPlateOcrPolling()
    await applyPlateRoiOnStreamStart()
    ElMessage.success(result.reused ? '已复用车牌拉流' : '车牌拉流已启动')
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '车牌拉流失败')
  } finally {
    plateStreamStarting.value = false
  }
}

async function stopPlateStream() {
  const sid = plateStreamId.value
  stopPlateOcrPolling()
  plateDisplayVisible.value = false
  if (sid) {
    try {
      await apiStopCameraStream(sid)
    } catch {
      /* ignore */
    }
  }
  plateStreamConnected.value = false
  plateStreamId.value = ''
  plateOcrRunning.value = false
}

/** 开始检测（双路并行；车牌 OCR 已停用） */
async function startDetect() {
  if (!anySmokeStreaming.value) {
    ElMessage.warning('请先启动双路拉流')
    return
  }

  startingDetect.value = true
  detectionDuration.value = 0
  totalFrames.value = 0
  smokeFrames.value = 0
  fps.value = 0
  totalFrames2.value = 0
  smokeFrames2.value = 0
  fps2.value = 0
  smokeClips.value = []
  detectionList.value = []
  selectedIndex.value = 0
  evidenceClipsData.value = []
  ringelmannLevel.value = 0
  readabilityStatus.value = ''
  readabilityLabel.value = ''
  detectCompleted.value = false
  detectionFinalized.value = false
  reportStatus.value = 'pending'
  clearLatestResult()
  detectStartTime.value = new Date()
  detectEndTime.value = null
  taskId2.value = ''

  if (smokeVideoUrl.value) {
    URL.revokeObjectURL(smokeVideoUrl.value)
    smokeVideoUrl.value = ''
  }

  taskId.value = `cam_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`

  try {
    const targets: Array<{ sid: string; tid: string; label: string }> = []
    if (streamConnected.value && streamId.value) {
      targets.push({ sid: streamId.value, tid: taskId.value, label: '主摄' })
    }
    if (streamConnected2.value && streamId2.value) {
      const tid2 = `cam2_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`
      taskId2.value = tid2
      targets.push({ sid: streamId2.value, tid: tid2, label: '副摄' })
    }
    if (!targets.length) {
      ElMessage.warning('没有可用的黑烟流')
      startingDetect.value = false
      return
    }

    let primaryOk = false
    const failMsgs: string[] = []
    for (const t of targets) {
      try {
        const plateSid =
          plateRecognitionEnabled.value && plateStreamConnected.value
            ? (plateStreamId.value || '')
            : ''
        const result = await apiStartCameraDetect(t.sid, t.tid, plateSid, currentLine.value)
        if (result.status !== 'ok') {
          failMsgs.push(`${t.label}: ${result.message || '失败'}`)
          continue
        }
        if (t.tid === taskId.value) primaryOk = true
        // 手填车牌只写入本路任务（页面侧仍可 sync）
        if (plateNumber.value.trim()) {
          try {
            await apiSavePlateInfo(
              'camera',
              plateNumber.value.trim(),
              plateColor.value || '',
              t.tid,
            )
          } catch {
            /* ignore */
          }
        }
      } catch (e: any) {
        failMsgs.push(`${t.label}: ${e?.message || '失败'}`)
      }
    }
    if (!primaryOk && !taskId2.value) {
      ElMessage.error(failMsgs.join('；') || '启动检测失败')
      startingDetect.value = false
      return
    }
    if (!primaryOk && taskId2.value) {
      // 主摄失败但副摄成功：用副摄作主任务展示
      taskId.value = taskId2.value
      primaryOk = true
    }
    const result = { status: primaryOk ? 'ok' : 'error', message: failMsgs.join('；') }
    if (result.status !== 'ok') {
      ElMessage.error(result.message || '启动检测失败')
      startingDetect.value = false
      return
    }
    if (failMsgs.length) {
      ElMessage.warning(`部分路失败：${failMsgs.join('；')}`)
    } else {
      ElMessage.success(
        taskId2.value ? '双路黑烟检测已启动' : '黑烟检测已启动'
      )
    }
  } catch (e) {
    console.error('启动检测失败:', e)
    ElMessage.error(e instanceof Error ? e.message : '启动检测失败')
    startingDetect.value = false
    return
  }

  startingDetect.value = false
  detecting.value = true
  snapshotActiveLine(currentLine.value)

  // 启动Canvas叠加绘制
  nextTick(() => {
    startCanvasDraw()
  })

  durationTimer = setInterval(() => {
    detectionDuration.value++
  }, 1000)

  detectTimer = setInterval(pollDetectResult, 1000)
}

/** 把一路状态里的黑烟/证据帧合并进页面列表 */
function mergeClipsFromStatus(result: any) {
  if (result.smoke_clips && result.smoke_clips.length > 0) {
    const existingIds = new Set(smokeClips.value.map((c: SmokeClip) => c.id))
    let added = 0
    result.smoke_clips.forEach((clip: any) => {
      const cid = clip.id != null ? `t${result.task_id}_${clip.id}` : clip.id
      if (!existingIds.has(cid) && !existingIds.has(clip.id)) {
        smokeClips.value.push({
          id: cid,
          imageUrl: getBackendUrl(clip.frame_url || ''),
          timestamp: clip.timestamp || detectionDuration.value,
          confidence: clip.confidence || 0,
          ringelmannLevel: clip.ringelmann_level || 0
        })
        added++
      }
    })
    if (added > 0) {
      smokeFrames.value = smokeClips.value.length
    }
  }
  if (result.evidence_frames && result.evidence_frames.length > 0) {
    const candidates: SmokeClip[] = result.evidence_frames.map((frame: any) => ({
      id: `t${result.task_id}_${frame.id}`,
      imageUrl: getBackendUrl(frame.url),
      timestamp: frame.timestamp || 0,
      confidence: frame.confidence || 0,
      ringelmannLevel: frame.ringelmann_level || 0
    }))
    setHighestEvidence([...evidenceClipsData.value, ...candidates])
    candidates.forEach((frame) => {
      if (frame.ringelmannLevel > ringelmannLevel.value) {
        ringelmannLevel.value = frame.ringelmannLevel
      }
    })
  }
  if (result.max_ringelmann_level !== undefined) {
    const newLevel = result.max_ringelmann_level
    if (newLevel > ringelmannLevel.value) {
      ringelmannLevel.value = newLevel
    }
  }
  const rb = applyReadabilityFromPayload(result)
  if (rb.status) {
    readabilityStatus.value = rb.status
    readabilityLabel.value = rb.label
  }
}

/** 轮询检测结果（主摄 + 副摄各自统计） */
async function pollDetectResult() {
  try {
    const tids = [taskId.value, taskId2.value].filter(Boolean)
    if (!tids.length) return

    const results = await Promise.all(
      tids.map(tid => getCameraDetectStatus(tid).catch(() => null))
    )
    const primary = results[0]
    const secondary = taskId2.value ? results[1] : null

    if (primary && primary.task_id) {
      totalFrames.value = primary.total_frames ?? 0
      fps.value = primary.infer_fps ?? primary.fps ?? 0
      if (primary.plate && primary.plate !== plateNumber.value) {
        plateNumber.value = primary.plate
        plateColor.value = primary.plate_color || plateColor.value
        detectionList.value.forEach(item => {
          item.plate = primary.plate
          item.plateColor = primary.plate_color || item.plateColor
        })
        ElMessage.success(`已识别车牌：${primary.plate}`)
      }
      mergeClipsFromStatus(primary)
      // 主摄叠加「检出黑烟」用本任务计数（接口字段 smoke_frames）
      if (primary.smoke_frames != null) {
        smokeFrames.value = Number(primary.smoke_frames) || 0
      }
    }

    if (secondary && secondary.task_id) {
      totalFrames2.value = secondary.total_frames ?? 0
      fps2.value = secondary.infer_fps ?? secondary.fps ?? 0
      smokeFrames2.value =
        secondary.smoke_frames != null
          ? Number(secondary.smoke_frames)
          : (secondary.smoke_clips?.length ?? smokeFrames2.value)
      mergeClipsFromStatus(secondary)
    }

    // 双路都结束后再收尾（仅一路时看主摄）
    const primaryDone =
      primary &&
      primary.is_running === false &&
      primary.status === 'completed'
    const secondaryDone =
      !taskId2.value ||
      (secondary &&
        secondary.is_running === false &&
        secondary.status === 'completed')
    if (primaryDone && secondaryDone && !detectionFinalized.value) {
      detectionFinalized.value = true
      detecting.value = false
      detectEndTime.value = new Date()
      if (detectTimer) {
        clearInterval(detectTimer)
        detectTimer = null
      }
      await finalizeDetection(primary)
      for (let i = 0; i < 3; i++) {
        const ok = await fetchAndDisplayResult()
        if (ok) break
        await new Promise(r => setTimeout(r, 1000))
      }
      await new Promise(r => setTimeout(r, 1000))
      fetchReportHistory()
    }
  } catch (e) {
    // ignore polling errors
  }
}

/** 结束检测 */
async function stopDetect() {
  if (durationTimer) {
    clearInterval(durationTimer)
    durationTimer = null
  }
  if (canvasAnimId.value) {
    cancelAnimationFrame(canvasAnimId.value)
    canvasAnimId.value = null
  }

  detecting.value = false
  detectEndTime.value = new Date()
  snapshotActiveLine(currentLine.value)

  // 双路并行停检：避免一路收尾完再停另一路导致等待翻倍
  const pairs: Array<[string, string]> = []
  if (taskId.value && streamId.value) pairs.push([taskId.value, streamId.value])
  if (taskId2.value && streamId2.value) pairs.push([taskId2.value, streamId2.value])
  await Promise.all(
    pairs.map(([tid, sid]) =>
      apiStopCameraDetect(tid, sid).catch((e) => {
        console.error('停止检测失败:', e)
        return null
      })
    )
  )

  if (!detectTimer) {
    detectTimer = setInterval(pollDetectResult, 800)
  }
  snapshotActiveLine(currentLine.value)
}

/** 检测完成时收尾（林格曼判定、证据帧、合成视频） */
async function finalizeDetection(result: any) {
  console.log('[Camera Detect] finalizeDetection 开始处理结果', {
    max_ringelmann_level: result.max_ringelmann_level,
    evidence_frames_count: result.evidence_frames?.length || 0,
    clip_video_url: result.clip_video_url,
    smoke_clips_count: result.smoke_clips?.length || 0
  })

  detectCompleted.value = true

  if (result.video_name) {
    videoFileName.value = result.video_name
  }

  if (result.max_ringelmann_level !== undefined) {
    ringelmannLevel.value = result.max_ringelmann_level
  }

  const rb = applyReadabilityFromPayload(result)
  if (rb.status) {
    readabilityStatus.value = rb.status
    readabilityLabel.value = rb.label
  }

  // 更新黑烟帧列表（从result中获取）
  if (result.smoke_clips && result.smoke_clips.length > 0) {
    // 合并已有和新的黑烟帧
    const existingIds = new Set(smokeClips.value.map((c: SmokeClip) => c.id))
    result.smoke_clips.forEach((clip: any) => {
      if (!existingIds.has(clip.id)) {
        smokeClips.value.push({
          id: clip.id,
          imageUrl: getBackendUrl(clip.frame_url || ''),
          timestamp: clip.timestamp || 0,
          confidence: clip.confidence || 0,
          ringelmannLevel: clip.ringelmann_level || 0
        })
      }
    })
    smokeFrames.value = smokeClips.value.length
  }

  // 更新证据帧（后端生成的高等级证据帧）
  if (result.evidence_frames && result.evidence_frames.length > 0) {
    setHighestEvidence(result.evidence_frames.map((f: any) => ({
      id: `evidence_${f.id}`,
      imageUrl: getBackendUrl(f.url),
      timestamp: 0,
      confidence: f.confidence,
      ringelmannLevel: f.ringelmann_level
    })))
    console.log('[Camera Detect] 证据帧已更新', evidenceClipsData.value.length)
  } else {
    console.log('[Camera Detect] 无后端证据帧，使用黑烟帧中置信度最高的作为证据')
  }

  // 更新最新检测大图
  if (result.smoke_clips && result.smoke_clips.length > 0) {
    const latest = result.smoke_clips[result.smoke_clips.length - 1]
    if (latest?.frame_url) {
      replaceLatestResult({
        id: latest.id || `latest_${Date.now()}`,
        imageUrl: getBackendUrl(latest.frame_url),
        timestamp: latest.timestamp || 0,
        confidence: latest.confidence || 0,
        ringelmannLevel: latest.ringelmann_level || 0
      })
    }
  }

  // 更新clip视频URL（后端合成的视频片段）
  if (result.clip_video_url || result.evidence_clip_url) {
    smokeVideoUrl.value = getBackendUrl(result.clip_video_url || result.evidence_clip_url)
    console.log('[Camera Detect] clip视频URL已设置', smokeVideoUrl.value)
  } else {
    console.warn('[Camera Detect] 无clip视频URL')
  }

  if (result.clip_start !== undefined) {
    smokeClipStart.value = result.clip_start
  }
  if (result.clip_end !== undefined) {
    smokeClipEnd.value = result.clip_end
  }
  if (result.clip_duration !== undefined) {
    smokeClipDuration.value = result.clip_duration
  } else if (result.clip_duration_sec !== undefined) {
    smokeClipDuration.value = result.clip_duration_sec
  }

  updateReportForm()

  // 结束时同步历史列表，并将最新结果定位到最后一帧（之后可点击历史回显）
  syncDetectionList()
  if (smokeClips.value.length > 0) {
    selectedIndex.value = smokeClips.value.length - 1
  }

  // 重新启动Canvas绘制（显示完成状态）
  nextTick(() => {
    startCanvasDraw()
  })

  if (readabilityStatus.value === 'unreadable') {
    ElMessage.error(UNREADABLE_NOTICE)
  } else if (result.max_ringelmann_level > 0) {
    ElMessage.success(
      `检测完成！最高林格曼等级：${formatRingelmannLevel(result.max_ringelmann_level)}级` +
      (readabilityLabel.value ? `，${readabilityLabel.value}` : '')
    )
  } else {
    ElMessage.success(
      '检测完成！未检测到黑烟' +
      (readabilityLabel.value ? `，${readabilityLabel.value}` : '')
    )
  }
}

/** 从后端获取并展示检测结果 */
async function fetchAndDisplayResult(): Promise<boolean> {
  if (!taskId.value) return false
  try {
    const result = await getCameraDetectResult(taskId.value)
    console.log('[Camera Detect] fetchAndDisplayResult 结果', {
      has_task_id: !!result?.task_id,
      total_frames: result?.total_frames,
      smoke_frames: result?.smoke_frames,
      max_ringelmann_level: result?.max_ringelmann_level,
      evidence_frames_count: result?.evidence_frames?.length || 0,
      smoke_clips_count: result?.smoke_clips?.length || 0,
      clip_video_url: result?.clip_video_url,
      detections_count: result?.detections?.length || 0
    })

    if (result && result.task_id) {
      detectCompleted.value = true
      totalFrames.value = result.total_frames || 0
      smokeFrames.value = result.smoke_frames || 0
      // 实时更新最高等级
      const newLevel = result.max_ringelmann_level || 0
      if (newLevel > ringelmannLevel.value) {
        ringelmannLevel.value = newLevel
      }

      const rb = applyReadabilityFromPayload(result)
      if (rb.status) {
        readabilityStatus.value = rb.status
        readabilityLabel.value = rb.label
      }

      // 更新黑烟帧
      if (result.smoke_clips && result.smoke_clips.length > 0) {
        const existingIds = new Set(smokeClips.value.map((c: SmokeClip) => c.id))
        result.smoke_clips.forEach((clip: any) => {
          if (!existingIds.has(clip.id)) {
            smokeClips.value.push({
              id: clip.id,
              imageUrl: getBackendUrl(clip.frame_url || ''),
              timestamp: clip.timestamp || 0,
              confidence: clip.confidence || 0,
              ringelmannLevel: clip.ringelmann_level || 0
            })
          }
        })
      }

      // 更新证据帧
      if (result.evidence_frames && result.evidence_frames.length > 0) {
        setHighestEvidence(result.evidence_frames.map((f: any) => ({
          id: `evidence_${f.id}`,
          imageUrl: getBackendUrl(f.url),
          timestamp: 0,
          confidence: f.confidence,
          ringelmannLevel: f.ringelmann_level
        })))
        console.log('[Camera Detect] 证据帧已加载', evidenceClipsData.value.length)
      }

      // 更新黑烟典型片段
      if (result.clip_video_url || result.evidence_clip_url) {
        smokeVideoUrl.value = getBackendUrl(result.clip_video_url || result.evidence_clip_url)
        console.log('[Camera Detect] clip视频已设置', smokeVideoUrl.value)
      } else {
        console.warn('[Camera Detect] clip视频URL为空')
      }

      if (result.clip_start !== undefined) {
        smokeClipStart.value = result.clip_start
      }
      if (result.clip_end !== undefined) {
        smokeClipEnd.value = result.clip_end
      }
      if (result.clip_duration !== undefined) {
        smokeClipDuration.value = result.clip_duration
      }

      updateReportForm()

      // 重新启动Canvas绘制（显示完成状态）
      nextTick(() => {
        startCanvasDraw()
      })

      // 注意：不在这里弹窗，避免重试循环中重复弹出。完成提示由 finalizeDetection 统一处理。
      return true
    }
    return false
  } catch (e) {
    console.warn('获取检测结果失败（任务可能尚未完成）:', e)
    return false
  }
}

/** 重置摄像头检测状态（停留本页，不清空 NVR 下拉选择） */
async function resetAll() {
  if (resetting.value) return
  resetting.value = true

  try {
    if (backendAvailable.value && !usingMock.value) {
      const pairs: Array<[string, string]> = []
      if (taskId.value && streamId.value) pairs.push([taskId.value, streamId.value])
      if (taskId2.value && streamId2.value) pairs.push([taskId2.value, streamId2.value])
      await Promise.all(
        pairs.map(([tid, sid]) =>
          apiStopCameraDetect(tid, sid, false).catch(() => null)
        )
      )
      const sids = [streamId.value, streamId2.value, plateStreamId.value].filter(Boolean)
      await Promise.all(
        sids.map(sid => apiStopCameraStream(sid).catch(() => null))
      )
    }

    stopLineTimers()
    stopPlateOcrPolling()

    detecting.value = false
    startingDetect.value = false
    detectCompleted.value = false
    detectionFinalized.value = false
    detectionDuration.value = 0
    detectStartTime.value = null
    detectEndTime.value = null
    totalFrames.value = 0
    smokeFrames.value = 0
    fps.value = 0
    totalFrames2.value = 0
    smokeFrames2.value = 0
    fps2.value = 0
    ringelmannLevel.value = 0
    readabilityStatus.value = ''
    readabilityLabel.value = ''
    smokeClips.value = []
    evidenceClipsData.value = []
    detectionList.value = []
    selectedIndex.value = 0
    reportStatus.value = 'pending'
    clearLatestResult()

    streamConnected.value = false
    streamConnected2.value = false
    streamId.value = ''
    streamId2.value = ''
    taskId.value = ''
    taskId2.value = ''
    plateDisplayVisible.value = false
    plateStreamConnected.value = false
    plateStreamId.value = ''
    plateStreamStarting.value = false
    plateOcrRunning.value = false
    plateOcrHint.value = ''
    plateOcrPending.value = ''
    plateOcrPendingHits.value = 0
    plateOcrDone.value = false
    plateOcrHistory.value = []
    plateNumber.value = ''
    plateColor.value = ''

    if (smokeVideoUrl.value) {
      URL.revokeObjectURL(smokeVideoUrl.value)
      smokeVideoUrl.value = ''
    }

    ElMessage.success('已重置当前摄像头检测页')
  } catch (e) {
    console.error('重置失败:', e)
    ElMessage.error(e instanceof Error ? e.message : '重置失败')
  } finally {
    resetting.value = false
  }
}

/** 模拟停止检测流程 */
async function mockStopDetectFlow() {
  ringelmannLevel.value = Math.floor(Math.random() * 3) + 1
  detectCompleted.value = true

  if (smokeClips.value.length === 0) {
    for (let i = 0; i < 3; i++) {
      smokeClips.value.push({
        id: `default_clip_${Date.now()}_${i}`,
        imageUrl: '',
        timestamp: i * 0.5,
        confidence: 0.95 - i * 0.1,
        ringelmannLevel: ringelmannLevel.value || 2
      })
    }
  }

  updateReportForm()

  // 重新启动Canvas绘制
  nextTick(() => {
    startCanvasDraw()
  })

  ElMessage.success(`检测完成，林格曼等级: ${ringelmannLevel.value} 级`)

  if (autoReport.value) {
    await submitReport()
  }

  await generateSmokeVideoClip()
}

/** 更新上报表单 */
function updateReportForm() {
  reportForm.value.RingelmannLevel = ringelmannLevel.value
  reportForm.value.ER1 = +(Math.random() * 1.5 + 0.5).toFixed(2)
  reportForm.value.ER2 = +(Math.random() * 1.5 + 0.5).toFixed(2)
  reportForm.value.ER3 = +(Math.random() * 1.5 + 0.5).toFixed(2)
  reportForm.value.ERA = +((reportForm.value.ER1 + reportForm.value.ER2 + reportForm.value.ER3) / 3).toFixed(2)
  reportForm.value.ED = reportForm.value.ERA <= reportForm.value.EL ? 1 : 0
  reportForm.value.DetectEndTime = formatDateTime(new Date())
}

/** 生成黑烟典型视频片段 */
async function generateSmokeVideoClip() {
  if (!videoUrl.value) return

  smokeVideoGenerating.value = true

  const video = videoRef.value
  const duration = video?.duration || 4
  if (!duration || duration <= 0) {
    smokeVideoGenerating.value = false
    return
  }

  const startTime = duration * 0.3
  const clipLength = Math.min(5, duration * 0.15)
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
  canvas.height = video?.videoHeight || 360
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

/** 把页面识别/手填的车牌号与颜色同步进上报表单 */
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
    (fromList?.plateColor || '').trim()
  if (color) {
    reportForm.value.VLPNColor = toVlpnColorCode(color)
  }
}

function openReportDialog() {
  syncPlateToReportForm()
  reportDialogVisible.value = true
}

async function submitReport() {
  reportStatus.value = 'uploading'
  // 先固定弹窗已填车牌，避免 syncPlateToReportForm 用空值冲掉
  const confirmedPlate = (reportForm.value.VLPN || '').trim()
  const confirmedColor = (reportForm.value.VLPNColor || '').trim()
  reportDialogVisible.value = false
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
      taskId: taskId.value || '',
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
      if (confirmedPlate) {
        await handleSavePlate({ silent: true })
      }
      ElMessage.success('上报成功，车牌已写回记录列表')
      if (reportHistoryDialogVisible.value) {
        fetchReportHistory()
      }
    } else {
      ElMessage.error((result as any).message || '上报失败')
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

/** 仅为当前线填默认摄像头（不触碰其它线状态） */
async function applyDefaultNvrSelectionForCurrentLine() {
  const yoloRes = await getYoloConfig(currentLine.value).catch(() => null)
  const list = nvrList.value
  if (!list.length) return

  const defaultId = yoloRes?.data?.default_nvr_id
  const defaultId2 = yoloRes?.data?.default_nvr_id_2
  const matched = defaultId != null
    ? list.find((item: any) => item.id === defaultId)
    : null

  const smoke = matched || list[0]
  selectedSmokeNvrId.value = smoke?.id ?? null
  if (smoke) {
    nvrConfig.value = { ...smoke }
    const ch = nvrConfig.value.channel || 1
    videoFileName.value = `${nvrConfig.value.ip || 'NVR'}_通道${ch}`
  }

  let smoke2 = defaultId2 != null
    ? list.find((item: any) => item.id === defaultId2)
    : null
  if (!smoke2) {
    smoke2 = list.find(item => item.id !== smoke?.id) || null
  }
  selectedSmokeNvrId2.value = smoke2?.id ?? null
  nvrConfig2.value = smoke2 ? { ...smoke2 } : null

  if (!plateRecognitionEnabled.value) {
    selectedPlateNvrId.value = null
    plateNvrConfig.value = null
  } else {
    const plateCand = list.find(
      (item: any) => item.id !== smoke?.id && item.id !== smoke2?.id
    ) || null
    if (!selectedPlateNvrId.value) {
      selectedPlateNvrId.value = plateCand?.id ?? null
      plateNvrConfig.value = plateCand ? { ...plateCand } : null
    } else {
      const found = list.find((item: any) => item.id === selectedPlateNvrId.value)
      plateNvrConfig.value = found ? { ...found } : null
    }
  }
}

async function loadRuntimeFeatures() {
  try {
    const res = await getRuntimeFeatures()
    plateRecognitionEnabled.value = !!(res?.data?.plateRecognitionEnabled)
    const n = Number(res?.data?.detectLineCount ?? res?.data?.maxInferConcurrent)
    if (Number.isFinite(n) && n >= 1) {
      parallelLimit.value = Math.max(1, Math.min(6, Math.round(n)))
      setDetectLineCount(parallelLimit.value)
    }
  } catch {
    plateRecognitionEnabled.value = false
  }
  return plateRecognitionEnabled.value
}

async function loadNvrConfig() {
  const nvrRes = await getNvrConfigList(currentLine.value)
  nvrList.value = (nvrRes.list || []) as NvrConfig[]
  await applyDefaultNvrSelectionForCurrentLine()
  snapshotActiveLine(currentLine.value)
}

function connectConfigWs() {
  if (!backendAvailable.value) return
  try {
    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
    const host = window.location.hostname || 'localhost'
    const port = window.location.port
    const origin = port ? `${host}:${port}` : host
    configWs = new WebSocket(`${protocol}//${origin}/ws/config`)

    configWs.onmessage = async (event) => {
      try {
        const msg = JSON.parse(event.data)
        if (msg.type === 'nvr_config_updated' || msg.type === 'nvr_config_deleted') {
          await loadNvrConfig()
          if (streamConnected.value) {
            ElMessage.warning('配置已更新，请重新启动拉流以应用新配置')
          } else {
            ElMessage.success('配置已更新')
          }
        }
      } catch (e) {
        console.error('配置更新消息解析失败:', e)
      }
    }

    configWs.onclose = () => {
      configWs = null
      setTimeout(() => connectConfigWs(), 3000)
    }

    configWs.onerror = () => {
      if (configWs) {
        configWs.close()
      }
    }
  } catch (e) {
    console.error('配置WebSocket连接失败:', e)
  }
}

// === 生命周期 ===
onMounted(async () => {
  backendAvailable.value = await isBackendAvailable()
  if (!backendAvailable.value) {
    usingMock.value = false
    ElMessage.warning('后端未连接，请先启动服务后再演示（已禁用模拟数据）')
  }

  await loadRuntimeFeatures()
  await loadNvrConfig()
  connectConfigWs()

  await initMockVideo()

  // 加载已保存的车牌信息
  loadPlateInfo()
  loadPlateRoiFromStorage()

  window.addEventListener('pagehide', onPageHide)
  window.addEventListener('beforeunload', onPageHide)
  window.addEventListener('resize', updatePlateRoiContainRect)
})

onActivated(async () => {
  // 系统配置改完开关后切回本页，避免 keep-alive 仍用旧的关闭状态
  const prev = plateRecognitionEnabled.value
  await loadRuntimeFeatures()
  if (plateRecognitionEnabled.value && !prev) {
    await loadNvrConfig()
  }
})

watch(currentLine, async (newLine, oldLine) => {
  if (lineSwitching) return
  lineSwitching = true
  try {
    const from = (oldLine || currentLine.value) as DetectLine
    const to = (newLine || '01') as DetectLine
    if (from && from !== to) {
      stopLineTimers()
      snapshotActiveLine(from)
    }
    // 仅刷新当前线 NVR 列表，不覆盖其它线已保存的选择/流状态
    try {
      const nvrRes = await getNvrConfigList(to)
      nvrList.value = (nvrRes.list || []) as NvrConfig[]
    } catch {
      nvrList.value = []
    }
    restoreLine(to)
    const slot = lineStates[to]
    const hasSelection = slot?.selectedSmokeNvrId != null || slot?.streamConnected
    if (!hasSelection) {
      await applyDefaultNvrSelectionForCurrentLine()
    } else {
      syncSelectedNvrConfigsFromList()
    }
    resumeLineTimersIfDetecting()
    snapshotActiveLine(to)
  } finally {
    lineSwitching = false
  }
})

watch(showPlateRoiBox, async (show) => {
  if (show) {
    await nextTick()
    updatePlateRoiContainRect()
    setTimeout(updatePlateRoiContainRect, 400)
  }
})

watch(plateFeedUrl, (url) => {
  if (!url && plateDisplayVisible.value) {
    plateDisplayVisible.value = false
  }
})

/** 汇总三条线（含当前视图）上的流/任务，离开页面时全部释放 */
function collectAllLineResources() {
  snapshotActiveLine(currentLine.value)
  const detectPairs: Array<{ tid: string; sid: string }> = []
  const streamIds = new Set<string>()
  for (const line of detectLines) {
    const s = lineStates[line] || emptyLineState()
    if (s.taskId && s.streamId) detectPairs.push({ tid: s.taskId, sid: s.streamId })
    if (s.taskId2 && s.streamId2) detectPairs.push({ tid: s.taskId2, sid: s.streamId2 })
    if (s.streamId) streamIds.add(s.streamId)
    if (s.streamId2) streamIds.add(s.streamId2)
  }
  if (plateStreamId.value) streamIds.add(plateStreamId.value)
  return { detectPairs, streamIds: [...streamIds] }
}

/** 离开页面时释放后端摄像头/检测资源（含关标签页）——三条线全部释放 */
function releaseCameraResourcesKeepalive() {
  if (usingMock.value || !backendAvailable.value) return
  const { detectPairs, streamIds } = collectAllLineResources()
  if (!detectPairs.length && !streamIds.length) return

  const headers = { 'Content-Type': 'application/json' }
  for (const p of detectPairs) {
    fetch('/api/camera/detect/stop', {
      method: 'POST',
      headers,
      body: JSON.stringify({ task_id: p.tid, stream_id: p.sid, reset: false }),
      keepalive: true
    }).catch(() => {})
  }
  for (const sid of streamIds) {
    fetch('/api/camera/stream/stop', {
      method: 'POST',
      headers,
      body: JSON.stringify({ stream_id: sid }),
      keepalive: true
    }).catch(() => {})
  }
}

async function releaseCameraResources() {
  stopLineTimers()

  if (!usingMock.value && backendAvailable.value) {
    const { detectPairs, streamIds } = collectAllLineResources()
    await Promise.all(
      detectPairs.map((p) =>
        apiStopCameraDetect(p.tid, p.sid).catch(() => null)
      )
    )
    await Promise.all(
      streamIds.map((sid) => apiStopCameraStream(sid).catch(() => null))
    )
  }
  for (const line of detectLines) {
    lineStates[line] = emptyLineState()
  }

  detecting.value = false
  streamConnected.value = false
  streamId.value = ''
  plateStreamConnected.value = false
  plateStreamId.value = ''
  clearFrozenPreview()
}

function onPageHide() {
  releaseCameraResourcesKeepalive()
}

onUnmounted(() => {
  window.removeEventListener('pagehide', onPageHide)
  window.removeEventListener('beforeunload', onPageHide)
  window.removeEventListener('resize', updatePlateRoiContainRect)
  window.removeEventListener('pointermove', onPlateRoiPointerMove)
  window.removeEventListener('pointerup', onPlateRoiPointerUp)
  window.removeEventListener('pointercancel', onPlateRoiPointerUp)
  plateDisplayResizeObserver?.disconnect()
  plateDisplayResizeObserver = null
  plateDisplayVisible.value = false
  if (plateRoiSyncTimer) {
    clearTimeout(plateRoiSyncTimer)
    plateRoiSyncTimer = null
  }
  stopPlateOcrPolling()
  void releaseCameraResources()
  clearResultCardRenderTimer()
  clearLatestResult()
  if (configWs) {
    configWs.close()
    configWs = null
  }
  if (videoUrl.value) URL.revokeObjectURL(videoUrl.value)
  if (smokeVideoUrl.value) URL.revokeObjectURL(smokeVideoUrl.value)
})
</script>

<style scoped>
.line-status-bar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  margin-bottom: 12px;
  padding: 8px 12px;
  background: #f5f7fa;
  border: 1px solid #e4e7ed;
  border-radius: 6px;
}
.line-status-title {
  font-size: 13px;
  font-weight: 600;
  color: #303133;
  margin-right: 4px;
}
.line-status-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 10px;
  border-radius: 4px;
  border: 1px solid #dcdfe6;
  background: #fff;
  cursor: pointer;
  user-select: none;
}
.line-status-chip.active {
  border-color: #409eff;
  background: #ecf5ff;
}
.line-status-name {
  font-size: 13px;
  color: #606266;
}
.line-parallel-readonly {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  margin-left: 8px;
  padding: 2px 8px;
  border-radius: 4px;
  background: #fff;
  border: 1px dashed #c0c4cc;
}
.line-parallel-label {
  font-size: 12px;
  color: #909399;
}
.line-status-hint {
  margin-left: auto;
}
.camera-detect-page {
  padding: 16px 18px 20px;
  font-size: 15px;
  color: #303133;
}

.camera-detect-page :deep(.el-button) {
  font-size: 14px;
}

.camera-detect-page :deep(.el-input__inner),
.camera-detect-page :deep(.el-select .el-select__wrapper),
.camera-detect-page :deep(.el-checkbox__label),
.camera-detect-page :deep(.el-tag),
.camera-detect-page :deep(.el-tabs__item),
.camera-detect-page :deep(.el-descriptions__label),
.camera-detect-page :deep(.el-descriptions__content),
.camera-detect-page :deep(.el-form-item__label),
.camera-detect-page :deep(.el-alert__title),
.camera-detect-page :deep(.el-table),
.camera-detect-page :deep(.el-table th),
.camera-detect-page :deep(.el-table td) {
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

/* === 布局 A：顶行双路 LIVE；底行 最新 | 列表 | 证据 === */
.grid-layout.layout-plan-a {
  display: flex;
  flex-direction: column;
  gap: 16px;
  margin-top: 16px;
}

.grid-row {
  min-width: 0;
}

.grid-card {
  min-height: 0;
}

.grid-row-live .video-card {
  height: clamp(380px, 44vh, 560px);
  display: flex;
  flex-direction: column;
}

.grid-row-live .video-card :deep(.el-card__body) {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  padding: 0;
}

.grid-row-results {
  display: grid;
  grid-template-columns: minmax(220px, 1fr) minmax(320px, 1.45fr) minmax(220px, 1fr);
  gap: 16px;
  align-items: stretch;
}

.grid-row-results .grid-card {
  height: clamp(300px, 34vh, 440px);
  display: flex;
  flex-direction: column;
}

.grid-row-results .grid-card :deep(.el-card__body) {
  flex: 1;
  overflow: hidden;
  display: flex;
  flex-direction: column;
  padding: 10px 16px 14px;
  min-height: 0;
}

.grid-row-results .latest-result-card :deep(.el-card__body) {
  padding: 0;
  background: #fff;
}

.grid-card :deep(.el-card__body) {
  padding: 16px;
}

.grid-card :deep(.el-card__header) {
  height: 52px;
  line-height: 52px;
  padding: 0 16px;
}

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

@media (max-width: 1200px) {
  .grid-row-results {
    grid-template-columns: 1fr 1fr;
  }
  .grid-row-results .merged-detect-card {
    grid-column: 1 / -1;
  }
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

.camera-ops-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(280px, 1fr));
  gap: 12px 24px;
  align-items: start;
}

.camera-ops-grid.has-plate-col {
  grid-template-columns: repeat(3, minmax(260px, 1fr));
}

.ops-col {
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-width: 0;
}

.camera-select-item {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  min-height: 32px;
}

.ops-col-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
  min-height: 32px;
}

.ops-col-actions--spacer {
  visibility: hidden;
  pointer-events: none;
}

.select-label {
  font-size: 15px;
  color: #606266;
  white-space: nowrap;
}

.action-row,
.detect-report-row {
  display: flex;
  gap: 16px;
  flex-wrap: wrap;
  align-items: center;
}

.detect-report-row {
  padding-top: 4px;
  border-top: 1px dashed #e4e7ed;
}

.auto-report-switch {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-left: auto;
  padding-left: 16px;
  border-left: 1px solid #dcdfe6;
}

@media (max-width: 1200px) {
  .camera-ops-grid,
  .camera-ops-grid.has-plate-col {
    grid-template-columns: 1fr;
  }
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
  min-height: 180px;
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

/* === 双路黑烟实时预览 === */
.dual-live-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 14px;
  padding: 12px 14px 16px;
  flex: 1;
  min-height: 0;
  background: linear-gradient(180deg, #f4f7fb 0%, #eef2f7 100%);
}
.dual-live-pane {
  background: #fff;
  border-radius: 10px;
  border: 1px solid #e4e9f0;
  overflow: hidden;
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
  display: flex;
  flex-direction: column;
  min-height: 0;
}
.dual-live-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 10px 12px 6px;
}
.dual-live-title {
  font-size: 14px;
  font-weight: 600;
  color: #1f2937;
  letter-spacing: 0.02em;
}
.dual-live-meta {
  padding: 0 12px 8px;
  font-size: 12px;
  color: #6b7280;
}
.dual-video-box {
  flex: 1;
  min-height: 260px;
  background: #0f172a;
}
.dual-video-box .video-placeholder {
  color: #94a3b8;
}
@media (max-width: 1100px) {
  .dual-live-grid {
    grid-template-columns: 1fr;
  }
}

/* === 实时画面卡片 === */
.video-card :deep(.el-card__header) {
  display: none;
}

.video-card :deep(.el-card__body) {
  padding: 0;
}

.video-tabs {
  width: 100%;
  flex: 1;
  display: flex;
  flex-direction: column;
  min-height: 0;
}

.video-tabs :deep(.el-tabs__header) {
  margin-bottom: 0;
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

.nvr-config-bar {
  padding: 8px 16px;
  background: #f5f7fa;
  border-bottom: 1px solid #e4e7ed;
  flex-shrink: 0;
}

.nvr-config-bar :deep(.el-descriptions) {
  --el-descriptions-table-border: var(--el-border-color-lighter);
}

.video-container {
  position: relative;
  width: 100%;
  flex: 1;
  min-height: 320px;
  height: 100%;
  background: #000;
  border-radius: 0 0 4px 4px;
  overflow: hidden;
}

.video-status-tags {
  position: absolute;
  top: 8px;
  right: 8px;
  display: flex;
  gap: 4px;
  z-index: 20;
}

.video-player {
  width: 100%;
  height: 100%;
  object-fit: contain;
}

.video-player.is-frozen {
  filter: brightness(0.92);
}

.stream-indicator--stopped {
  color: #e6e6e6;
  letter-spacing: 0;
}

.plate-display-tip {
  margin: 0 0 12px;
  color: #606266;
  font-size: 13px;
  line-height: 1.5;
}

.plate-display-stage {
  position: relative;
  width: 100%;
  height: min(62vh, 520px);
  background: #111;
  overflow: hidden;
  border-radius: 4px;
}

.plate-display-img {
  width: 100%;
  height: 100%;
  object-fit: contain;
  display: block;
  user-select: none;
  pointer-events: none;
}

.plate-roi-layer {
  position: absolute;
  z-index: 15;
  pointer-events: none;
}

.plate-roi-box {
  position: absolute;
  border: 2px solid #ff3333;
  box-shadow: 0 0 0 9999px rgba(0, 0, 0, 0.28);
  cursor: move;
  pointer-events: auto;
  box-sizing: border-box;
  background: transparent;
}

.plate-roi-label {
  position: absolute;
  left: 0;
  top: -24px;
  font-size: 13px;
  color: #ff3333;
  background: rgba(0, 0, 0, 0.55);
  padding: 2px 8px;
  white-space: nowrap;
  pointer-events: none;
  user-select: none;
}

.plate-roi-handle {
  position: absolute;
  width: 10px;
  height: 10px;
  background: #ff3333;
  border: 1px solid #fff;
  box-sizing: border-box;
  pointer-events: auto;
}

.plate-roi-handle.handle-nw {
  left: -5px;
  top: -5px;
  cursor: nwse-resize;
}
.plate-roi-handle.handle-ne {
  right: -5px;
  top: -5px;
  cursor: nesw-resize;
}
.plate-roi-handle.handle-sw {
  left: -5px;
  bottom: -5px;
  cursor: nesw-resize;
}
.plate-roi-handle.handle-se {
  right: -5px;
  bottom: -5px;
  cursor: nwse-resize;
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

.stream-indicator {
  position: absolute;
  top: 12px;
  left: 12px;
  background: rgba(0, 0, 0, 0.6);
  color: #ff4444;
  font-size: 14px;
  font-weight: 600;
  padding: 4px 12px;
  border-radius: 3px;
  display: flex;
  align-items: center;
  gap: 6px;
  letter-spacing: 1px;
}

.live-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: #ff4444;
  display: inline-block;
  animation: live-pulse 1.5s ease-in-out infinite;
}

@keyframes live-pulse {
  0%, 100% { opacity: 1; }
  50% { opacity: 0.3; }
}

.detecting-tag {
  display: flex;
  align-items: center;
  gap: 4px;
}

.detecting-tag .live-dot {
  width: 5px;
  height: 5px;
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

/* 车牌/颜色/上报靠左紧挨等级，避免颜色被裁切 */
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
  min-height: 320px;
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

/* === 证据空状态 === */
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

/* === 检测结果卡片 === */
.result-card :deep(.el-card__body) {
  padding: 16px;
}

.plate-result-text {
  font-weight: 600;
  font-size: 18px;
  letter-spacing: 1px;
  color: #303133;
}

.plate-result-empty {
  color: #909399;
  font-size: 14px;
}

.plate-ocr-history {
  margin-top: 14px;
}

.plate-ocr-raw {
  font-size: 14px;
  color: #606266;
  word-break: break-all;
}

.report-dialog :deep(.el-dialog__body) {
  max-height: 55vh;
  overflow-y: auto;
}

</style>

