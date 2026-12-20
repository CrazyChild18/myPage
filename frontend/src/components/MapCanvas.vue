<script setup lang="ts">
import { computed, ref, onMounted, onUnmounted, watch, nextTick } from 'vue'
import { tripsApi, type Item, type TripDetail } from '@/api/trips'
import { labels } from '@/utils/ui'
import { wgs84ToGcj02 } from '@/map/coordinates'
import VoyageIcon from './VoyageIcon.vue'
import type { Point, Route } from '@/map/web'
// #ifdef H5
import type { sketch } from '@/map/sketch'
import { mountMap } from '@/map/web'
// #endif
const props = defineProps<{
  trip: TripDetail
  items: Item[]
  active: string
  day: string
  connections: Route[]
  compact?: boolean
}>()
const emit = defineEmits<{ (e: 'select', id: string): void }>()
const points = computed<Point[]>(() =>
  props.items.flatMap((item, i) =>
    item.stops
      .filter((s) => s.lat != null && s.lng != null && !(s.lat === 0 && s.lng === 0))
      .map((s) => ({
        id: item.id,
        title: s.name || item.title,
        number: i + 1,
        lat: s.lat!,
        lng: s.lng!,
      })),
  ),
)
const lines = computed<Route[]>(() => [
  ...props.connections,
  ...props.items.flatMap((i) => {
    if (i.type !== 'transport') return []
    const real = i.routes.filter((r) => r.provider === props.trip.map_provider)
    if (real.length) return real.map((r) => ({ path: r.geometry, approx: r.approximate }))
    const path = points.value.filter((p) => p.id === i.id).map((p) => [p.lat, p.lng] as [number, number])
    return path.length > 1 ? [{ path, approx: true }] : []
  }),
])
const provider = computed(() => props.trip.map_provider)
const native = computed(() =>
  points.value.map((p, i) => {
    const [latitude, longitude] = wgs84ToGcj02(p.lat, p.lng)
    return {
      id: i + 1,
      latitude,
      longitude,
      title: p.title,
      width: 24,
      height: 24,
      callout: {
        content: String(p.number) + ' ' + p.title,
        display: 'ALWAYS',
        padding: 5,
        borderRadius: 6,
        color: p.id === props.active ? '#ffffff' : '#164938',
        bgColor: p.id === props.active ? '#b65333' : '#ffffff',
      },
    }
  }),
)
const nativeLines = computed(() =>
  lines.value.map((line) => ({
    color: '#21634e',
    width: 4,
    dottedLine: line.approx,
    points: line.path.map((p) => {
      const [latitude, longitude] = wgs84ToGcj02(...p)
      return { latitude, longitude }
    }),
  })),
)
function tapNative(e: any) {
  const pt = points.value[Number(e.detail.markerId) - 1]
  if (pt) emit('select', pt.id)
}
const diagram = computed(() => {
  const xs = points.value.map((p) => p.lng),
    ys = points.value.map((p) => p.lat)
  const west = Math.min(...xs),
    east = Math.max(...xs),
    south = Math.min(...ys),
    north = Math.max(...ys)
  return points.value.map((pt) => ({
    ...pt,
    x: west === east ? 50 : 13 + ((pt.lng - west) * 74) / (east - west),
    y: south === north ? 50 : 21 + ((north - pt.lat) * 55) / (north - south),
  }))
})
const state = ref('示意图'),
  mounted = ref(false)
const mapId = 'map-' + Math.random().toString(36).slice(2)
const showNative = ref(false)
function choose(id: string) {
  emit('select', id)
}
const illustrated = ref(false)
let zoom = (step: number) => {}
let reset = () => {}
let retry = () => {}
// #ifdef H5
let adapter: Awaited<ReturnType<typeof mountMap>> | undefined
let drawing: ReturnType<typeof sketch> | undefined
let epoch = 0
let loading = false
let observer: ResizeObserver | undefined
let resizeDelay: ReturnType<typeof setTimeout> | undefined
async function failed() {
  const id = ++epoch
  state.value = '点位示意 · 非导航'
  loading = false
  adapter?.destroy()
  adapter = undefined
  if (drawing) return
  try {
    const { sketch } = await import('@/map/sketch')
    if (id !== epoch || !mounted.value) return
    drawing = sketch(document.getElementById(mapId)!, choose)
    reset()
    illustrated.value = true
  } catch {
    illustrated.value = false
  }
}
function googleDisabled() {
  if (provider.value === 'google') failed()
}
zoom = (step) => {
  if (drawing) drawing.zoom(step)
  else adapter?.zoom(step)
}
async function setup() {
  const id = ++epoch
  if (!mounted.value || !points.value.length) {
    loading = false
    return
  }
  loading = true
  state.value = '加载地图中'
  await nextTick()
  try {
    const cfg = await tripsApi.maps()
    if (id !== epoch) return
    const div = document.getElementById(mapId)!
    const result = await mountMap(div, provider.value, cfg.public_keys, points.value[0], choose)
    if (id !== epoch) {
      result.destroy()
      return
    }
    adapter = result
    state.value = ''
    reset()
  } catch {
    if (id === epoch) failed()
  } finally {
    if (id === epoch) loading = false
  }
}
reset = () => {
  adapter?.draw(points.value, lines.value, props.active, true)
  drawing?.update(points.value, props.active, true, lines.value)
}
retry = () => {
  drawing?.destroy()
  drawing = undefined
  illustrated.value = false
  adapter?.destroy()
  adapter = undefined
  setup()
}
onMounted(() => {
  mounted.value = true
  window.addEventListener('voyage:google-map-auth-error', googleDisabled)
  const frame = document.getElementById(mapId)
  if (frame && typeof ResizeObserver !== 'undefined') {
    observer = new ResizeObserver(() => {
      clearTimeout(resizeDelay)
      if (adapter || drawing) resizeDelay = setTimeout(() => reset(), 180)
    })
    observer.observe(frame)
    const slot = frame.parentElement?.querySelector('.map-safe')
    if (slot) observer.observe(slot)
  }
  setup()
})
watch(provider, retry)
watch(
  [points, lines, () => props.day],
  ([p, , d], [old, , before]) => {
    const fit =
      d !== before ||
      !old.length ||
      p.length !== old.length ||
      p.some((v, i) => v.lat !== old[i].lat || v.lng !== old[i].lng)
    if (drawing) drawing.update(p, props.active, fit, lines.value)
    else if (!adapter && !loading && p.length && !old.length) setup()
    else adapter?.draw(p, lines.value, props.active, fit)
  },
  { flush: 'post' },
)
watch(
  () => props.active,
  (id) => {
    drawing?.update(points.value, id, false, lines.value)
    adapter?.draw(points.value, lines.value, id, false)
    const pt = points.value.find((p) => p.id === id)
    if (pt) adapter?.focus(pt)
  },
)
onUnmounted(() => {
  epoch++
  observer?.disconnect()
  clearTimeout(resizeDelay)
  mounted.value = false
  drawing?.destroy()
  adapter?.destroy()
  window.removeEventListener('voyage:google-map-auth-error', googleDisabled)
})
// #endif
// #ifdef MP-WEIXIN
watch(
  provider,
  (p) => {
    showNative.value = p === 'tencent'
    state.value = showNative.value ? '' : '点位示意'
  },
  { immediate: true },
)
// #endif
</script>
<template>
  <view class="map-canvas">
    <!-- #ifdef H5 -->
    <view class="map-safe" />
    <view
      :id="mapId"
      class="web-map"
      :style="{ opacity: (state && !illustrated) || !points.length ? 0 : 1 }"
    />
    <!-- #endif -->
    <!-- #ifdef MP-WEIXIN -->
    <map
      v-if="showNative && native.length"
      class="native-map"
      :latitude="native[0].latitude"
      :longitude="native[0].longitude"
      :include-points="native"
      :markers="native"
      :polyline="nativeLines"
      @markertap="tapNative"
      @callouttap="tapNative"
    />
    <!-- #endif -->
    <view v-if="!points.length" class="no-place empty">
      <VoyageIcon name="map-pinned" :size="34" />
      <view class="subhead">这一天还没有标记地点</view>
      <text>编辑安排时搜索地点，即可在地图上查看。</text>
    </view>
    <view v-else-if="state && !illustrated" class="diagram">
      <view
        v-for="(pt, i) in diagram"
        :key="i"
        class="pin click"
        :class="{ current: active === pt.id }"
        :style="{ left: pt.x + '%', top: pt.y + '%' }"
        @tap="choose(pt.id)"
      >
        <view class="dot center">{{ pt.number }}</view>
        <text v-if="active === pt.id || diagram.length <= 3" class="pin-label truncate">
          {{ pt.title }}
        </text>
      </view>
      <view class="compass center">
        <VoyageIcon name="navigation" :size="18" />
        N
      </view>
    </view>
    <view v-if="!showNative" class="map-tag line">
      <VoyageIcon name="map" :size="15" />
      {{ illustrated ? '本地示意图' : labels[provider] }}
      <text v-if="points.length && state">· {{ illustrated ? '非导航' : state }}</text>
      <text v-else-if="lines.some((x) => x.approx)">· 含估算线</text>
    </view>
    <view v-if="!compact && (illustrated || !state) && !showNative && points.length" class="zoom">
      <button aria-label="放大" @tap="zoom(1.6)"><VoyageIcon name="plus" /></button>
      <button aria-label="缩小" @tap="zoom(0.625)"><VoyageIcon name="minus" /></button>
      <button v-if="illustrated" aria-label="显示全部点位" @tap="zoom(0)">
        <VoyageIcon name="locate-fixed" />
      </button>
    </view>
    <button
      v-if="points.length && !showNative"
      class="icon-btn fit"
      :aria-label="state ? '重试加载地图' : '重置地图'"
      @tap="state ? retry() : reset()"
    >
      <VoyageIcon :name="state ? 'refresh-cw' : 'locate-fixed'" />
    </button>
  </view>
</template>
<style scoped lang="scss">
.map-canvas {
  height: 100%;
  width: 100%;
  position: relative;
  overflow: hidden;
  border-radius: 16px;
  background: #e5eee6;
}
.web-map,
.diagram,
.no-place {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
}
.native-map {
  width: 100%;
  height: 100%;
}
.map-tag,
.fit,
.compass {
  background: white;
  box-shadow: 0 3px 14px #193a2a12;
  position: absolute;
  z-index: 4;
}
.map-tag {
  top: 14px;
  left: 14px;
  padding: 9px 12px;
  border-radius: 10px;
  font-size: 12px;
  pointer-events: none;
}
.zoom {
  display: flex;
  flex-direction: column;
  position: absolute;
  right: 14px;
  top: 64px;
  z-index: 4;
  background: white;
  border-radius: 11px;
  box-shadow: 0 2px 12px #0a352218;
}
.zoom button {
  width: 37px;
  height: 37px;
  padding: 0;
}
.fit {
  top: 14px;
  right: 14px;
  border-radius: 10px;
  width: 37px;
  height: 37px;
}
.diagram,
.no-place {
  background-color: #e6eee5;
  background-image:
    linear-gradient(90deg, #ffffff94 1px, transparent 1px),
    linear-gradient(#ffffff94 1px, transparent 1px),
    radial-gradient(ellipse at 85% 100%, #c2deda 0%, transparent 60%);
  background-size:
    44px 44px,
    44px 44px,
    100% 100%;
}
.compass {
  right: 16px;
  bottom: 16px;
  padding: 8px 12px;
  border-radius: 20px;
  color: var(--teal);
  font-size: 12px;
}
.pin {
  position: absolute;
  transform: translate(-50%, -50%);
  z-index: 1;
}
.dot {
  background: var(--teal);
  font-weight: 600;
  color: white;
  font-size: 14px;
  width: 34px;
  height: 34px;
  border: 2px solid white;
  box-shadow: 0 3px 10px #223b2740;
  border-radius: 50%;
}
.pin-label {
  position: absolute;
  left: 50%;
  transform: translateX(-50%);
  top: 39px;
  background: #fffefb;
  padding: 4px 8px;
  font-size: 12px;
  border-radius: 6px;
  max-width: 142px;
  box-shadow: 0 3px 10px #223b2710;
}
.current {
  z-index: 3;
}
.current .dot {
  background: var(--rust);
  transform: scale(1.13);
}

.map-safe {
  position: absolute;
  inset: 0;
  pointer-events: none;
}
@media (min-width: 921px) {
  .map-canvas {
    border-radius: 0;
  }
  .no-place {
    padding-left: var(--west);
    padding-right: var(--east);
  }
  .map-safe,
  .diagram {
    left: var(--west);
    right: var(--east);
    width: auto;
  }
  .map-tag {
    left: calc(var(--west) + 16px);
    border-radius: 24px;
  }
  .fit,
  .zoom {
    right: calc(var(--east) + 16px);
    border-radius: 20px;
  }
  .map-tag,
  .fit,
  .zoom {
    background: #ffffffdf;
    backdrop-filter: blur(15px);
    border: 1px solid white;
  }
}
@media (max-width: 920px) {
  .map-canvas {
    border-radius: 0;
  }
  .map-tag {
    top: auto;
    bottom: 20px;
    right: 12px;
    left: auto;
    padding: 0 6px;
    border-radius: 6px;
    white-space: nowrap;
    font-size: 9px;
    color: #49695d;
    background: #ffffffbf;
    gap: 3px;
  }
  .fit,
  .zoom {
    top: auto;
    right: 12px;
    bottom: 42px;
    border-radius: 22px;
  }
  .zoom {
    bottom: 84px;
  }
  .zoom button,
  .fit {
    height: 34px;
    width: 34px;
  }
  .compass {
    display: none;
  }
  .no-place {
    padding: 48px 15px 22px;
    gap: 4px;
  }
  .diagram {
    top: 43px;
    height: calc(100% - 92px);
  }
}
@media (max-width: 920px) and (max-height: 750px) {
  .zoom {
    display: none;
  }
  .no-place .subhead {
    font-size: 14px;
  }
}
</style>
