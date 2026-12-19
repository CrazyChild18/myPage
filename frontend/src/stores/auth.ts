import { defineStore } from 'pinia'
import { authApi, type User } from '@/api/auth'
import { clearSnapshots } from './cache'
import { ApiError, clearAuthCookie } from '@/api/request'

let restoreTask: Promise<void> | null = null

export const useAuthStore = defineStore('auth', {
  state: () => ({
    user: null as User | null,
    ready: false,
    loading: false,
    error: '',
  }),
  getters: {
    isLoggedIn: (state) => Boolean(state.user),
    isAdmin: (state) => Boolean(state.user?.is_admin),
    displayName: (state) => state.user?.nickname || state.user?.username || '',
  },
  actions: {
    async restore(force = false) {
      if (this.ready && !force) return
      if (restoreTask) return restoreTask
      this.loading = true
      this.error = ''
      restoreTask = (async () => {
        try {
          const result = await authApi.me()
          this.user = result.user
        } catch {
          this.user = null
        } finally {
          this.ready = true
          this.loading = false
        }
      })()
      try {
        await restoreTask
      } finally {
        restoreTask = null
      }
    },
    async login(username: string, password: string) {
      this.error = ''
      this.loading = true
      try {
        const result = await authApi.login(username.trim(), password)
        this.user = result.user
        this.ready = true
        return result.user
      } catch (error) {
        this.error = error instanceof Error ? error.message : '登录失败'
        throw error
      } finally {
        this.loading = false
      }
    },
    async logout(alreadyRevoked = false) {
      const account = this.user?.id
      try {
        if (!alreadyRevoked) await authApi.logout()
      } catch (e) {
        // The browser cannot revoke an HttpOnly cookie while offline.
        if (!(e instanceof ApiError && e.status === 401)) throw new Error('未能退出，请联网后重试')
      }
      clearAuthCookie()
      this.user = null
      this.ready = true
      if (account) await clearSnapshots(account).catch(() => {})
    },
  },
})
