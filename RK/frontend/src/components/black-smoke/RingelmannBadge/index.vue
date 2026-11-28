<template>
  <el-tag :color="tagColor" size="small" effect="dark">
    {{ formatRingelmannLevel(level) }} 级
  </el-tag>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { getRingelmannColor, formatRingelmannLevel } from '@/utils/black-smoke/format'

const props = defineProps<{ level: number }>()

const tagColor = computed(() => getRingelmannColor(props.level))
</script>
