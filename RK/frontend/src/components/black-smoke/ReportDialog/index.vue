<template>
  <el-dialog v-model="visible" title="上报确认" width="700px" @close="$emit('close')">
    <el-form :model="formData" label-width="140px" size="small">
      <el-divider content-position="left">上报内容清单</el-divider>
      <el-form-item label="图片数量">{{ imageCount }} 张</el-form-item>
      <el-form-item label="视频信息">{{ videoInfo }}</el-form-item>

      <el-divider content-position="left">JSON 表单预览</el-divider>
      <el-form-item label="受理编码">
        <el-input v-model="formData.InspectionNum" />
      </el-form-item>
      <el-form-item label="检测站编码">
        <el-input v-model="formData.StationCode" />
      </el-form-item>
      <el-row :gutter="10">
        <el-col :span="12">
          <el-form-item label="车牌号码">
            <el-input v-model="formData.VLPN" />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item label="车牌颜色">
            <el-select v-model="formData.VLPNColor">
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
        <el-input v-model="formData.VIN" />
      </el-form-item>
      <el-row :gutter="10">
        <el-col :span="8">
          <el-form-item label="排放结果1">
            <el-input-number v-model="formData.ER1" :precision="2" :controls="false" />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item label="排放结果2">
            <el-input-number v-model="formData.ER2" :precision="2" :controls="false" />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item label="排放结果3">
            <el-input-number v-model="formData.ER3" :precision="2" :controls="false" />
          </el-form-item>
        </el-col>
      </el-row>
      <el-row :gutter="10">
        <el-col :span="8">
          <el-form-item label="平均结果">
            <el-input-number v-model="formData.ERA" :precision="2" :controls="false" />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item label="排放限值">
            <el-input-number v-model="formData.EL" :precision="2" :controls="false" />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item label="排放判定">
            <el-select v-model="formData.ED">
              <el-option label="合格" :value="1" />
              <el-option label="不合格" :value="0" />
            </el-select>
          </el-form-item>
        </el-col>
      </el-row>
      <el-form-item label="林格曼等级">
        <el-tag :color="getRingelmannColor(formData.RingelmannLevel)">
          {{ formatRingelmannLevel(formData.RingelmannLevel) }} 级
        </el-tag>
      </el-form-item>
      <el-form-item label="光吸收系数k">
        {{ formData.Flow_K.toFixed(2) }} m⁻¹
      </el-form-item>
    </el-form>

    <template #footer>
      <el-button @click="$emit('close')">取消</el-button>
      <el-button type="primary" :loading="loading" @click="$emit('submit', formData)">
        确认上报
      </el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { ref, watch } from 'vue'
import { getRingelmannColor, formatRingelmannLevel } from '@/utils/black-smoke/format'
import type { ReportData } from '@/types/black-smoke/common'

const props = defineProps<{
  modelValue: boolean
  reportData: ReportData
  imageCount: number
  videoInfo: string
  loading?: boolean
}>()

const emit = defineEmits<{
  'update:modelValue': [val: boolean]
  submit: [data: ReportData]
  close: []
}>()

const visible = ref(props.modelValue)
const formData = ref<ReportData>({ ...props.reportData })

watch(() => props.modelValue, (val) => {
  visible.value = val
  if (val) formData.value = { ...props.reportData }
})

watch(visible, (val) => {
  emit('update:modelValue', val)
})
</script>
