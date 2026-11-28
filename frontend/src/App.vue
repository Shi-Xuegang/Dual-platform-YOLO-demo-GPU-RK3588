<template>
  <div v-if="bootLoading" class="boot-loading">正在加载平台配置…</div>
  <PlatformSetup v-else-if="!configured" @configured="onPlatformConfigured" />
  <Login v-else-if="!isLoggedIn" @login-success="onLoginSuccess" />
  <BlackSmokeSystem v-else @logout="onLogout" />
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import BlackSmokeSystem from '@/views/black-smoke/index.vue'
import Login from '@/views/black-smoke/login/index.vue'
import PlatformSetup from '@/views/black-smoke/platform-setup/index.vue'
import {
  clearAuthSession,
  clearLegacyAuthStorage,
  isAuthSessionActive
} from '@/utils/black-smoke/auth-session'
import { usePlatform } from '@/composables/usePlatform'

clearLegacyAuthStorage()
const isLoggedIn = ref(isAuthSessionActive())
const bootLoading = ref(true)
const { configured, refreshPlatform } = usePlatform()

onMounted(async () => {
  try {
    await refreshPlatform()
  } catch {
    // 后端不可达时仍显示平台选择，便于提示
  } finally {
    bootLoading.value = false
  }
})

const onPlatformConfigured = async () => {
  await refreshPlatform()
}

const onLoginSuccess = () => {
  isLoggedIn.value = isAuthSessionActive()
}

const onLogout = () => {
  clearAuthSession()
  isLoggedIn.value = false
}
</script>

<style>
* {
  margin: 0;
  padding: 0;
  box-sizing: border-box;
}
html, body, #app {
  height: 100%;
  font-family: 'Helvetica Neue', Helvetica, 'PingFang SC', 'Hiragino Sans GB', 'Microsoft YaHei', Arial, sans-serif;
}
.boot-loading {
  height: 100%;
  display: flex;
  align-items: center;
  justify-content: center;
  color: #606266;
  background: #f5f7fa;
}
</style>
