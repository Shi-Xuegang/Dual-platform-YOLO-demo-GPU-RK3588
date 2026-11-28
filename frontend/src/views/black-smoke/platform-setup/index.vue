<template>
  <div class="platform-setup">
    <div class="card">
      <h1>选择运行平台</h1>
      <p class="desc">
        请按本机已安装的推理环境选择。选择后业务界面与推理将按该平台配置运行；
        检测进行中不可切换，空闲时管理员可在「系统配置」中修改。
      </p>

      <div class="choices">
        <button
          class="choice"
          :class="{ active: selected === 'gpu' }"
          type="button"
          @click="selected = 'gpu'"
        >
          <strong>GPU</strong>
          <span>NVIDIA CUDA + Ultralytics（.pt / .onnx / .engine）</span>
        </button>
        <button
          class="choice"
          :class="{ active: selected === 'rk3588' }"
          type="button"
          @click="selected = 'rk3588'"
        >
          <strong>RK3588</strong>
          <span>NPU + RKNN（.rknn）</span>
        </button>
      </div>

      <el-alert
        v-if="error"
        type="error"
        :closable="false"
        show-icon
        class="err"
        :title="error"
      />

      <el-button
        type="primary"
        size="large"
        class="confirm"
        :disabled="!selected"
        :loading="saving"
        @click="onConfirm"
      >
        确认并继续
      </el-button>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { ElMessage } from 'element-plus'
import { usePlatform } from '@/composables/usePlatform'
import type { PlatformId } from '@/api/black-smoke/platform'

const emit = defineEmits<{
  (e: 'configured'): void
}>()

const { choosePlatform } = usePlatform()
const selected = ref<PlatformId | null>(null)
const saving = ref(false)
const error = ref('')

async function onConfirm() {
  if (!selected.value) return
  saving.value = true
  error.value = ''
  try {
    const res = await choosePlatform(selected.value)
    if (res.status === 'ok') {
      ElMessage.success(`已选择 ${selected.value === 'gpu' ? 'GPU' : 'RK3588'}`)
      emit('configured')
      return
    }
    error.value = res.message || '保存失败'
  } catch (e: any) {
    error.value = e?.message || String(e)
  } finally {
    saving.value = false
  }
}
</script>

<style scoped>
.platform-setup {
  min-height: 100%;
  display: flex;
  align-items: center;
  justify-content: center;
  background: linear-gradient(160deg, #0f1c2e 0%, #1a3352 45%, #0d2137 100%);
  padding: 24px;
}
.card {
  width: min(560px, 100%);
  background: #fff;
  border-radius: 12px;
  padding: 32px 28px 28px;
  box-shadow: 0 12px 40px rgba(0, 0, 0, 0.25);
}
h1 {
  margin: 0 0 8px;
  font-size: 22px;
  color: #1f2d3d;
}
.desc {
  margin: 0 0 20px;
  color: #606266;
  line-height: 1.6;
  font-size: 14px;
}
.choices {
  display: grid;
  gap: 12px;
  margin-bottom: 16px;
}
.choice {
  text-align: left;
  border: 1px solid #dcdfe6;
  border-radius: 10px;
  background: #fafafa;
  padding: 14px 16px;
  cursor: pointer;
  display: flex;
  flex-direction: column;
  gap: 4px;
  transition: border-color 0.15s, box-shadow 0.15s;
}
.choice strong {
  font-size: 16px;
  color: #303133;
}
.choice span {
  font-size: 13px;
  color: #909399;
}
.choice:hover {
  border-color: #409eff;
}
.choice.active {
  border-color: #409eff;
  background: #ecf5ff;
  box-shadow: 0 0 0 1px #409eff inset;
}
.err {
  margin-bottom: 12px;
}
.confirm {
  width: 100%;
}
</style>
