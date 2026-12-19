import { request } from '@/api/request'

export interface User {
  id: string
  username: string
  nickname: string
  avatar_url: string
  status: string
  is_admin: boolean
  last_login_at: string | null
}

export const authApi = {
  login(username: string, password: string) {
    return request<{ user: User }>({
      url: '/api/auth/login',
      method: 'POST',
      data: { username, password },
    })
  },
  me() {
    return request<{ user: User | null }>({ url: '/api/auth/session' })
  },
  logout() {
    return request<{ ok: boolean }>({ url: '/api/auth/logout', method: 'POST' })
  },
}
