/**
 * 登录态仅存内存：刷新页面 / 关标签 / 服务重启后都必须重新登录。
 * 不再使用 localStorage 持久化 token，避免「前端以为已登录、后端 token 已失效」。
 */

let authToken = ''
let authUser = ''

/** 清理历史版本遗留的持久化登录态 */
export function clearLegacyAuthStorage() {
  try {
    localStorage.removeItem('smoke_auth')
    localStorage.removeItem('smoke_user')
  } catch {
    /* ignore */
  }
}

export function setAuthSession(token: string, username: string) {
  authToken = String(token || '').trim()
  authUser = String(username || '').trim()
}

export function clearAuthSession() {
  authToken = ''
  authUser = ''
  clearLegacyAuthStorage()
}

export function getAuthToken(): string {
  return authToken
}

export function getAuthUser(): string {
  return authUser
}

export function isAuthSessionActive(): boolean {
  return !!authToken
}
