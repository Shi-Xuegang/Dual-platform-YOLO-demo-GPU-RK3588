<template>
  <el-card shadow="hover" class="clip-gallery-card">
    <template #header><span>黑烟典型片段</span></template>
    <div class="clip-gallery">
      <div v-for="clip in clips" :key="clip.id" class="clip-item" @click="$emit('preview', clip)">
        <div class="clip-image">
          <el-icon :size="32"><Picture /></el-icon>
          <span class="clip-confidence">{{ (clip.confidence * 100).toFixed(0) }}%</span>
        </div>
        <div class="clip-info">
          <span>{{ clip.timestamp.toFixed(1) }}s</span>
          <el-tag size="small" :color="getRingelmannColor(clip.ringelmannLevel)">
            {{ formatRingelmannLevel(clip.ringelmannLevel) }}级
          </el-tag>
        </div>
      </div>
      <div v-for="n in Math.max(0, 4 - clips.length)" :key="'empty-' + n" class="clip-item clip-empty">
        <el-icon :size="32" color="#c0c4cc"><Picture /></el-icon>
      </div>
    </div>
  </el-card>
</template>

<script setup lang="ts">
import { Picture } from '@element-plus/icons-vue'
import { getRingelmannColor, formatRingelmannLevel } from '@/utils/black-smoke/format'
import type { SmokeClip } from '@/types/black-smoke/common'

defineProps<{ clips: SmokeClip[] }>()
defineEmits<{ preview: [clip: SmokeClip] }>()
</script>

<style scoped>
.clip-gallery {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 8px;
}
.clip-item {
  border: 1px solid #e4e7ed;
  border-radius: 4px;
  overflow: hidden;
  cursor: pointer;
}
.clip-image {
  position: relative;
  aspect-ratio: 4 / 3;
  background: #f5f7fa;
  display: flex;
  align-items: center;
  justify-content: center;
  color: #c0c4cc;
}
.clip-confidence {
  position: absolute;
  top: 4px;
  right: 4px;
  background: rgba(255, 0, 0, 0.7);
  color: #fff;
  font-size: 10px;
  padding: 1px 4px;
  border-radius: 2px;
}
.clip-info {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 4px 6px;
  font-size: 11px;
  color: #606266;
}
.clip-empty {
  border-style: dashed;
  background: #fafafa;
  cursor: default;
}
</style>
