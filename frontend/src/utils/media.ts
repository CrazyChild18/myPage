import { ref, watch } from 'vue'
import type { Attachment } from '@/api/trips'
import { API_BASE, headers } from '@/api/request'

export function mediaUrl(url?: string | null): string {
  if (!url) return ''
  const value = String(url).trim()
  if (!value) return ''
  if (/^(https?:)?\/\//i.test(value) || value.startsWith('data:')) return value
  if (!API_BASE) return value.startsWith('/') ? value : `/${value}`
  return `${API_BASE}${value.startsWith('/') ? '' : '/'}${value}`
}

export function usePhotoSources(files: () => Attachment[]) {
  const failed = ref<Record<string, boolean>>({})
  const temp = ref<Record<string, string>>({})
  function source(file: Attachment) {
    // #ifndef H5
    if (file.url.startsWith('/uploads/')) return temp.value[file.id]
    // #endif
    return mediaUrl(file.url)
  }
  function load(file: Attachment) {
    failed.value[file.id] = !file.url
    // #ifndef H5
    if (!file.url.startsWith('/uploads/')) return
    uni.downloadFile({
      url: mediaUrl(file.url),
      header: headers(),
      success: (r) => {
        if (r.statusCode === 200) temp.value[file.id] = r.tempFilePath
        else failed.value[file.id] = true
      },
      fail: () => {
        failed.value[file.id] = true
      },
    })
    // #endif
  }
  watch(
    files,
    (photos) => {
      for (const file of photos) {
        if (!(file.id in failed.value)) load(file)
      }
    },
    { immediate: true },
  )

  return { failed, source, load }
}
