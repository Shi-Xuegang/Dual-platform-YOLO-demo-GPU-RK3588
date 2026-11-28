<template>
  <Login v-if="!isLoggedIn" @login-success="onLoginSuccess" />
  <BlackSmokeSystem v-else @logout="onLogout" />
</template>

<script setup lang="ts">
import { ref } from 'vue'
import BlackSmokeSystem from '@/views/black-smoke/index.vue'
import Login from '@/views/black-smoke/login/index.vue'
import {
  clearAuthSession,
  clearLegacyAuthStorage,
  isAuthSessionActive
} from '@/utils/black-smoke/auth-session'

// 每次打开/刷新页面都要求重新登录（内存会话，不读 localStorage）
clearLegacyAuthStorage()
const isLoggedIn = ref(isAuthSessionActive())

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
</style>
