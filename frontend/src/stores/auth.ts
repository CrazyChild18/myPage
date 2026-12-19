import { defineStore } from 'pinia'
import { authApi, type User } from '@/api/auth'
import { clearAuthCookie } from '@/api/request'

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
    async logout() {
      try {
        await authApi.logout()
      } catch {
        /* the local session is cleared even if the server call fails */
      }
      clearAuthCookie()
      this.user = null
      this.ready = true
    },
  },
})
