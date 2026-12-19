export const API_BASE = (
  import.meta.env.VITE_API_BASE ||
  (process.env.UNI_PLATFORM === 'h5' ? '' : 'https://travel.crazychild.cn:25565')
).replace(/\/$/, '')

const COOKIE_KEY = 'vp_session_cookie'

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

function storedCookie(): string {
  try {
    return uni.getStorageSync(COOKIE_KEY) || ''
  } catch {
    return ''
  }
}

function captureCookie(header: Record<string, string> | undefined) {
  if (!header) return
  const raw = header['Set-Cookie'] || header['set-cookie']
  if (!raw) return
  const first = Array.isArray(raw) ? raw[0] : raw.split(';')[0]
  if (first) {
    try {
      uni.setStorageSync(COOKIE_KEY, first)
    } catch {
      /* ignore storage failures */
    }
  }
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
    const header: Record<string, string> = { ...(options.header || {}) }
    const isFormData = typeof FormData !== 'undefined' && options.data instanceof FormData
    if (options.data !== undefined && !isFormData && !header['Content-Type']) {
      header['Content-Type'] = 'application/json'
    }
    const cookie = storedCookie()
    if (cookie && !header.Cookie) header.Cookie = cookie

    uni.request({
      url: `${API_BASE}${options.url}`,
      method: options.method || 'GET',
      data: options.data,
      header,
      withCredentials: true,
      timeout: options.timeout || 15000,
      success: (res) => {
        captureCookie(res.header as Record<string, string>)
        const status = res.statusCode
        if (status >= 200 && status < 300) {
          resolve(res.data as T)
          return
        }
        if (status === 401) clearAuthCookie()
        reject(new ApiError(status, res.data))
      },
      fail: (err) => {
        reject(new ApiError(0, { error: err.errMsg || '网络连接失败' }))
      },
    })
  })
}
