import { computed, ref } from 'vue'
import {
  getPlatformStatus,
  setPlatform,
  type PlatformId,
  type PlatformStatus,
} from '@/api/black-smoke/platform'

const status = ref<PlatformStatus | null>(null)
const loading = ref(false)
const loaded = ref(false)

export function usePlatform() {
  const platform = computed(() => status.value?.platform ?? null)
  const configured = computed(() => Boolean(status.value?.configured && status.value?.platform))
  const isGpu = computed(() => platform.value === 'gpu')
  const isRk = computed(() => platform.value === 'rk3588')
  const busy = computed(() => Boolean(status.value?.busy))
  const canSwitch = computed(() => Boolean(status.value?.canSwitch))
  const maxInferConcurrent = computed(() => 6)
  const modelAcceptHint = computed(() =>
    isRk.value
      ? '.rknn 模型（RK3588）'
      : '.pt / .onnx / .engine 模型（GPU）',
  )
  const platformLabel = computed(() => {
    if (platform.value === 'gpu') return 'GPU CUDA'
    if (platform.value === 'rk3588') return 'RK3588 NPU'
    return '未选择平台'
  })

  async function refreshPlatform() {
    loading.value = true
    try {
      const res = await getPlatformStatus()
      if (res?.data) {
        status.value = res.data
      } else {
        status.value = {
          platform: null,
          configured: false,
          busy: false,
          canSwitch: true,
          allowed: ['gpu', 'rk3588'],
        }
      }
      loaded.value = true
      return status.value
    } finally {
      loading.value = false
    }
  }

  async function choosePlatform(next: PlatformId) {
    const res = await setPlatform(next)
    if (res.status === 'ok' && res.data) {
      status.value = res.data
      loaded.value = true
      return res
    }
    // 409 等错误仍可能带回 data
    if (res.data) {
      status.value = res.data
    }
    return res
  }

  return {
    status,
    loading,
    loaded,
    platform,
    configured,
    isGpu,
    isRk,
    busy,
    canSwitch,
    maxInferConcurrent,
    modelAcceptHint,
    platformLabel,
    refreshPlatform,
    choosePlatform,
  }
}
