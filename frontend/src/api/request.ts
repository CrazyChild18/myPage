export const API_BASE = (import.meta.env.VITE_API_BASE || '').replace(/\/$/, '')

const COOKIE_KEY = 'vp_native_token'

export class ApiError extends Error {
  status: number
  data: unknown

  constructor(status: number, data: unknown) {
    const message =
      typeof data === 'object' && data && 'error' in data
        ? String((data as { error?: unknown }).error || '请求失败')
        : `请求失败（${status || '网络错误'}）`
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.data = data
  }
}

export type RequestMethod = 'GET' | 'POST' | 'PUT' | 'DELETE'

export interface RequestOptions {
  url: string
  method?: RequestMethod
  data?: any
  header?: Record<string, string>
  timeout?: number
}

export function headers(): Record<string, string> {
  const result: Record<string, string> = { 'X-Voyage-Client': 'web' }
  // #ifndef H5
  const token = uni.getStorageSync(COOKIE_KEY)
  if (token) result.Authorization = 'Bearer ' + token
  // #endif
  return result
}

export function clearAuthCookie() {
  try {
    uni.removeStorageSync(COOKIE_KEY)
  } catch {
    /* ignore */
  }
}

export function request<T>(options: RequestOptions): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    const header: Record<string, string> = { ...headers(), ...(options.header || {}) }
    const isFormData = typeof FormData !== 'undefined' && options.data instanceof FormData
    if (options.data !== undefined && !isFormData && !header['Content-Type']) {
      header['Content-Type'] = 'application/json'
    }
    // #ifndef H5
    if (!API_BASE) return reject(new ApiError(0, { error: '请配置 VITE_API_BASE' }))
    if (options.url === '/api/auth/login') options.data.client = 'native'
    // #endif

    uni.request({
      url: `${API_BASE}${options.url}`,
      method: options.method || 'GET',
      data: options.data,
      header,
      withCredentials: true,
      timeout: options.timeout || 15000,
      success: (res) => {
        // #ifndef H5
        if (options.url === '/api/auth/login' && res.statusCode === 200)
          uni.setStorageSync(COOKIE_KEY, (res.data as { token: string }).token)
        // #endif
        const status = res.statusCode
        if (status >= 200 && status < 300) {
          resolve(res.data as T)
          return
        }
        if (status === 401) {
          clearAuthCookie()
          if (!options.url.startsWith('/api/auth/')) uni.reLaunch({ url: '/pages/login/index' })
        }
        reject(new ApiError(status, res.data))
      },
      fail: (err) => {
        reject(new ApiError(0, { error: err.errMsg || '网络连接失败' }))
      },
    })
  })
}
