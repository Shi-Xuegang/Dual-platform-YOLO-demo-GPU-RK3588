<template>
  <div class="login-container">
    <div class="login-box">
      <div class="login-header">
        <el-icon :size="48" color="#409eff"><VideoCamera /></el-icon>
        <h1 class="login-title">机动车黑烟检测系统</h1>
        <p class="login-subtitle">智能检测平台</p>
      </div>
      <el-form
        ref="loginFormRef"
        :model="loginForm"
        :rules="loginRules"
        class="login-form"
        @submit.prevent="handleLogin"
      >
        <el-form-item prop="username">
          <el-input
            v-model="loginForm.username"
            placeholder="请输入账号"
            size="large"
            :prefix-icon="User"
          />
        </el-form-item>
        <el-form-item prop="password">
          <el-input
            v-model="loginForm.password"
            type="password"
            placeholder="请输入密码"
            size="large"
            :prefix-icon="Lock"
            show-password
          />
        </el-form-item>
        <el-form-item>
          <el-button
            type="primary"
            size="large"
            class="login-btn"
            :loading="loading"
            @click="handleLogin"
          >
            登 录
          </el-button>
        </el-form-item>
      </el-form>
      <div class="login-footer">
        <span>© 2026 黑烟检测系统</span>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, reactive } from 'vue'
import { ElMessage, type FormInstance, type FormRules } from 'element-plus'
import { User, Lock, VideoCamera } from '@element-plus/icons-vue'
import axios from 'axios'
import { setAuthSession } from '@/utils/black-smoke/auth-session'

const emit = defineEmits<{
  (e: 'login-success'): void
}>()

const loginFormRef = ref<FormInstance>()
const loading = ref(false)

const loginForm = reactive({
  username: '',
  password: ''
})

const loginRules: FormRules = {
  username: [{ required: true, message: '请输入账号', trigger: 'blur' }],
  password: [{ required: true, message: '请输入密码', trigger: 'blur' }]
}

const handleLogin = async () => {
  if (!loginFormRef.value) return
  await loginFormRef.value.validate(async (valid) => {
    if (!valid) return
    loading.value = true
    try {
      const { data } = await axios.post('/api/auth/login', {
        username: loginForm.username,
        password: loginForm.password
      })
      if (data.status === 'ok') {
        setAuthSession(data.token || '', loginForm.username)
        ElMessage.success('登录成功')
        emit('login-success')
      } else {
        ElMessage.error(data.message || '登录失败')
      }
    } catch (err: unknown) {
      const ax = err as { response?: { status?: number; data?: { message?: string } }; code?: string; message?: string }
      if (ax.response?.status === 401) {
        ElMessage.error(ax.response.data?.message || '账号或密码错误')
      } else if (ax.response?.status) {
        ElMessage.error(ax.response.data?.message || `服务异常（HTTP ${ax.response.status}）`)
      } else if (ax.code === 'ECONNABORTED' || ax.message?.includes('timeout')) {
        ElMessage.error('请求超时，请检查服务是否正常')
      } else {
        ElMessage.error('网络错误，请确认后端已启动（./start.sh）')
      }
    } finally {
      loading.value = false
    }
  })
}
</script>

<style scoped>
.login-container {
  display: flex;
  align-items: center;
  justify-content: center;
  height: 100vh;
  width: 100%;
  background: linear-gradient(135deg, #001529 0%, #002140 50%, #001529 100%);
}

.login-box {
  width: 400px;
  background: #fff;
  border-radius: 8px;
  padding: 40px 36px 24px;
  box-shadow: 0 8px 32px rgba(0, 0, 0, 0.3);
}

.login-header {
  text-align: center;
  margin-bottom: 32px;
}

.login-title {
  font-size: 22px;
  font-weight: 600;
  color: #303133;
  margin: 12px 0 4px;
}

.login-subtitle {
  font-size: 13px;
  color: #909399;
}

.login-form {
  margin-top: 8px;
}

.login-btn {
  width: 100%;
}

.login-footer {
  text-align: center;
  margin-top: 16px;
  font-size: 12px;
  color: #c0c4cc;
}
</style>
