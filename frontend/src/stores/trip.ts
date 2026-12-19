import { computed, ref, inject, type InjectionKey } from 'vue'
import { onLoad, onShow, onHide, onUnload } from '@dcloudio/uni-app'
import { useAuthStore } from './auth'
import { tripsApi, type TripDetail } from '@/api/trips'
import { ApiError, type RequestMethod } from '@/api/request'
import { login, message, toast } from '@/utils/ui'

import { cache } from './cache'

export function useTrip(freeze: () => boolean = () => false) {
  const auth = useAuthStore()
  const slug = ref(''),
    trip = ref<TripDetail>(),
    error = ref(''),
    busy = ref(false),
    offline = ref(false)
  const canEdit = computed(() => !!trip.value && trip.value.role !== 'viewer')
  const storageKey = computed(() => auth.user?.id + '-' + slug.value)
  let active = false,
    timer: ReturnType<typeof setInterval> | undefined,
    generation = 0
  async function reload(force = true) {
    if (!slug.value || (!force && (freeze() || busy.value))) return
    const seq = ++generation
    await auth.restore()
    if (!auth.user) {
      login()
      return
    }
    const key = 'bundle-' + storageKey.value
    try {
      const t = await tripsApi.detail(slug.value, force ? undefined : trip.value?.revision)
      if (seq !== generation || key !== 'bundle-' + storageKey.value || (!force && freeze())) return
      if (!t.notModified) {
        trip.value = t
        cache(key, t).catch(() => {})
      }
      error.value = ''
      offline.value = false
    } catch (e) {
      if (seq !== generation) return
      if (e instanceof ApiError && e.status === 0) {
        if (!trip.value) trip.value = await cache(key).catch(() => null)
        offline.value = true
      } else if (e instanceof ApiError && [401, 403, 404].includes(e.status)) {
        trip.value = undefined
        await cache(key, null).catch(() => {})
      }
      error.value =
        offline.value && trip.value ? '离线浏览 · 草稿保存在此设备，联网后可提交' : message(e)
    } finally {
      uni.stopPullDownRefresh()
    }
  }
  async function write(
    url: string,
    method: RequestMethod,
    data: Record<string, unknown> = {},
    onSuccess?: (result: any) => void,
  ) {
    if (!trip.value || busy.value || !canEdit.value) return false
    busy.value = true
    try {
      const result = await tripsApi.write(trip.value, url, method, data)
      await reload()
      onSuccess?.(result)
      return true
    } catch (e) {
      toast(e)
      if (e instanceof ApiError && e.status === 409) error.value = e.message
      return false
    } finally {
      busy.value = false
    }
  }
  function hide() {
    active = false
    clearInterval(timer)
  }
  function show() {
    hide()
    active = true
    reload(!trip.value)
    timer = setInterval(() => {
      if (active) reload(false)
    }, 25000)
  }
  onLoad((opt) => {
    slug.value = decodeURIComponent(String(opt?.slug || ''))
  })
  onShow(show)
  onHide(hide)
  onUnload(hide)
  // #ifdef H5
  function visibility() {
    if (document.hidden) clearInterval(timer)
    else if (active) show()
  }
  document.addEventListener('visibilitychange', visibility)
  onUnload(() => document.removeEventListener('visibilitychange', visibility))
  // #endif
  return { slug, trip, error, busy, offline, canEdit, reload, write, storageKey }
}
export interface DetailProps {
  trip: TripDetail
  canEdit: boolean
  busy: boolean
}
export const writerKey: InjectionKey<ReturnType<typeof useTrip>['write']> = Symbol('tripWriter')
export function useWriter() {
  const write = inject(writerKey)
  if (!write) throw new Error('缺少行程写入操作')
  return write
}
