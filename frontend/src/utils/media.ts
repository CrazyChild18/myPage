import { API_BASE } from '@/api/request'

export function mediaUrl(url?: string | null): string {
  if (!url) return ''
  const value = String(url).trim()
  if (!value) return ''
  if (/^(https?:)?\/\//i.test(value) || value.startsWith('data:')) return value
  if (!API_BASE) return value.startsWith('/') ? value : `/${value}`
  return `${API_BASE}${value.startsWith('/') ? '' : '/'}${value}`
}
