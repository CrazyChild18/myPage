<script setup lang="ts">
import { computed, ref, onMounted, onUnmounted, watch, nextTick } from 'vue'
import { tripsApi, type Item, type TripDetail } from '@/api/trips'
import { labels, itemIcon } from '@/utils/ui'
import { wgs84ToGcj02 } from '@/map/coordinates'
import VoyageIcon from './VoyageIcon.vue'
import {
  fitPath,
  displayedStops,
  makePoints,
  journeyView,
  pointColor,
  pointLabel,
  stationLabel,
  tourPath,
  segmentLines,
  projectRoute,
  paint,
  colorFor,
  type Scope,
  type Route,
} from '@/map/journey'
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
  touring?: boolean
}>()
const emit = defineEmits<{ (e: 'select', id: string): void }>()

const scope = ref<Scope>('auto')
const allPoints = computed(() => makePoints(props.items))
const routes = computed(() => [
  ...props.connections,
  ...props.items.flatMap((i) => segmentLines(i, props.trip.map_provider)),
])
const scene = computed(() =>
  journeyView(props.items, allPoints.value, routes.value, props.active, scope.value),
)
const points = computed(() => scene.value.points)
const lines = computed(() => scene.value.lines)
const ticket = computed(() => scene.value.ticket)
const thumbnail = computed(() =>
  projectRoute(
    scene.value.stops,
    routes.value.filter((r) => r.id === ticket.value?.id),
    54,
    23,
  ),
)
const journeyColor = computed(() => colorFor(ticket.value?.details.mode))
const showScope = computed(
  () =>
    ticket.value &&
    scene.value.stops.length &&
    (scene.value.split || allPoints.value.length > scene.value.stops.length),
)
const caption = computed(() => {
  const i = ticket.value
  if (!i) return ''
  if (!scene.value.origin || !scene.value.dest || scene.value.stops.length < displayedStops(i).length)
    return '缺少坐标'
  if (i.details.mode === 'flight') return '航线示意'
  if (routes.value.some((l) => l.id === i.id && l.approx)) return '路线示意'
  return labels[i.details.mode || 'other']
})
function pickScope() {
  const options: [Scope, string][] = [['segment', '查看交通全段']]
  if (scene.value.split) options.push(['departure', '出发前'], ['arrival', '抵达后'])
  options.push(['all', '全程'])
  uni.showActionSheet({
    itemList: options.map(([, label]) => label),
    success: ({ tapIndex }) => changeScope(options[tapIndex][0]),
  })
}
function changeScope(next: Scope) {
  if (next === 'segment' && ticket.value && props.active !== ticket.value.id) choose(ticket.value.id)
  scope.value = next
}
watch(
  [() => props.active, () => props.day, () => props.touring],
  () => {
    scope.value = 'auto'
  },
  { flush: 'sync' },
)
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
        content: pointLabel(p) + ' ' + stationLabel(p),
        display: 'ALWAYS',
        padding: 5,
        borderRadius: 6,
        color: p.id === props.active || p.role ? '#ffffff' : '#164938',
        bgColor: p.id === props.active || p.role ? pointColor(p, props.active) : '#ffffff',
      },
    }
  }),
)
const nativeBounds = computed(() =>
  fitPath(points.value, lines.value).map((p) => {
    const [latitude, longitude] = wgs84ToGcj02(p.lat, p.lng)
    return { latitude, longitude }
  }),
)
const nativeLines = computed(() =>
  lines.value.map((line) => ({
    color: paint(line, props.active).color,
    width: Math.round(paint(line, props.active).width),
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
const boardWidth = ref(Math.max(120, uni.getWindowInfo().windowWidth - 90))
const boardHeight = ref(92)
const diagram = computed(() =>
  projectRoute(points.value, lines.value, boardWidth.value, boardHeight.value),
)
function measureBoard() {
  const win = uni.getWindowInfo()
  boardWidth.value = Math.max(120, win.windowWidth - 90)
  boardHeight.value = Math.max(44, Math.min(190, win.windowHeight * (props.compact ? 0.07 : 0.15)))
}
onMounted(() => {
  measureBoard()
  uni.onWindowResize(measureBoard)
})
watch(() => props.compact, measureBoard)
onUnmounted(() => uni.offWindowResize(measureBoard))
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
  [points, lines, () => props.day, () => props.active, () => scene.value.selected],
  ([p, , d, id, view], [old, , before, last, previous]) => {
    const fit =
      d !== before ||
      view !== previous ||
      (id !== last && view === 'segment') ||
      !old.length ||
      p.length !== old.length ||
      p.some((v, i) => v.id !== old[i].id || v.lat !== old[i].lat || v.lng !== old[i].lng)
    if (drawing) drawing.update(p, props.active, fit, lines.value)
    else if (!adapter && !loading && p.length && !old.length) setup()
    else {
      adapter?.draw(p, lines.value, props.active, fit)
      const pt = p.find((p) => p.id === id)
      if (pt && id !== last && !fit) adapter?.focus(pt)
    }
  },
  { flush: 'post' },
)
// H5 overlay only. The trip clock and saved coordinates never change during replay.
watch(
  [() => props.touring, () => props.active, () => scene.value.selected],
  ([playing, id, view], _, cleanup) => {
    if (
      !playing ||
      view !== 'segment' ||
      window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    )
      return
    const at = tourPath(lines.value.filter((l) => l.id === id))
    const node = document.getElementById(mapId + '-vehicle')
    if (!at || !node || caption.value === '缺少坐标') return
    const plane = ticket.value?.details.mode === 'flight'
    const start = performance.now()
    let frame = 0
    function tick(now: number) {
      const t = (now - start - 250) / 2600
      if (t > 1) {
        node!.style.visibility = 'hidden'
        return
      }
      const { lat, lng, angle } = at!(t)
      const pixel = (drawing || adapter)?.pixel(lat, lng)
      if (t >= 0 && pixel && Number.isFinite(pixel.x + pixel.y)) {
        node!.style.transform =
          'translate3d(' +
          (pixel.x - 16) +
          'px,' +
          (pixel.y - 16) +
          'px,0) rotate(' +
          (plane ? angle : 0) +
          'deg)'
        node!.style.visibility = 'visible'
      }
      frame = requestAnimationFrame(tick)
    }
    frame = requestAnimationFrame(tick)
    cleanup(() => {
      cancelAnimationFrame(frame)
      node.style.visibility = 'hidden'
    })
  },
  { flush: 'post' },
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
    <view :id="mapId + '-vehicle'" class="vehicle" :style="{ color: journeyColor }">
      <VoyageIcon v-if="ticket" :name="itemIcon(ticket)" :size="20" />
    </view>
    <!-- #endif -->
    <!-- #ifdef MP-WEIXIN -->
    <map
      v-if="showNative && native.length"
      class="native-map"
      :latitude="native[0].latitude"
      :longitude="native[0].longitude"
      :include-points="nativeBounds"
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
      <view class="board" :style="{ width: boardWidth + 'px', height: boardHeight + 'px' }">
        <view
          v-for="(line, n) in diagram.pieces"
          :key="'line' + n"
          class="piece"
          :style="{
            left: line.x + 'px',
            top: line.y + 'px',
            width: line.width + 'px',
            transform: 'rotate(' + line.angle + 'deg)',
            borderColor: line.color,
            borderTopStyle: line.approx ? 'dashed' : 'solid',
          }"
        />
        <view
          v-for="(pt, i) in diagram.pins"
          :key="i"
          class="pin click"
          :class="{ current: active === pt.id }"
          :style="{ left: pt.x + 'px', top: pt.y + 'px' }"
          @tap="choose(pt.id)"
        >
          <view class="dot center" :style="{ background: pointColor(pt, active) }">
            {{ pointLabel(pt) }}
          </view>
          <text v-if="active === pt.id || diagram.pins.length <= 3" class="pin-label truncate">
            {{ stationLabel(pt) }}
          </text>
        </view>
      </view>
      <view class="compass center">
        <VoyageIcon name="navigation" :size="18" />
        N
      </view>
    </view>
    <button
      v-if="showScope && ticket && !compact"
      class="scope-picker"
      :style="{ color: journeyColor }"
      @tap="pickScope"
    >
      <VoyageIcon :name="itemIcon(ticket)" :size="15" />
      视图
      <VoyageIcon name="chevron-down" :size="12" />
    </button>
    <view
      v-if="showScope && ticket"
      class="journey"
      :class="{ condensed: compact }"
      :style="{ color: journeyColor }"
    >
      <button
        class="segment"
        :class="{ chosen: scene.selected === 'segment' }"
        aria-label="查看交通全段"
        @tap="changeScope('segment')"
      >
        <view v-if="thumbnail.pieces.length" class="mini-path">
          <view
            v-for="(part, i) in thumbnail.pieces"
            :key="i"
            class="piece"
            :style="{
              left: part.x + 'px',
              top: part.y + 'px',
              width: part.width + 0.5 + 'px',
              transform: 'rotate(' + part.angle + 'deg)',
            }"
          />
          <view
            v-for="(pin, i) in thumbnail.pins"
            :key="'p' + i"
            class="mini-pin"
            :style="{ left: pin.x + 'px', top: pin.y + 'px' }"
          />
        </view>
        <VoyageIcon :name="itemIcon(ticket)" :size="16" />
        <view class="journey-name">
          <view class="truncate">
            {{ ticket.details.service_number || labels[ticket.details.mode || 'other'] || '交通' }}
          </view>
          <view class="hint truncate">{{ scene.selected === 'segment' ? caption : '查看交通段' }}</view>
        </view>
      </button>
      <button
        v-if="scene.origin && scene.split"
        aria-label="查看出发地附近"
        :class="{ chosen: scene.selected === 'departure' }"
        @tap="changeScope('departure')"
      >
        出发前
      </button>
      <button
        v-if="scene.dest && scene.split"
        aria-label="查看抵达地附近"
        :class="{ chosen: scene.selected === 'arrival' }"
        @tap="changeScope('arrival')"
      >
        抵达后
      </button>
      <button
        :class="{ chosen: scene.selected === 'all' }"
        aria-label="查看全程"
        @tap="changeScope('all')"
      >
        全程
      </button>
    </view>
    <view v-if="!showNative" class="map-tag line" :class="{ withScope: showScope }">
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
.vehicle {
  position: absolute;
  left: 0;
  top: 0;
  z-index: 3;
  visibility: hidden;
  pointer-events: none;
  background: white;
  box-shadow: 0 2px 12px #16305e33;
  border-radius: 50%;
  width: 32px;
  height: 32px;
  display: flex;
  align-items: center;
  justify-content: center;
}

.board {
  position: absolute;
  left: 50%;
  top: 50%;
  transform: translate(-50%, -50%);
}
.scope-picker {
  display: none;
}
.journey {
  z-index: 5;
  position: absolute;
  top: 16px;
  left: calc(var(--west, 0px) + 14px);
  display: flex;
  align-items: center;
  gap: 2px;
  background: #fffffff2;
  border: 1px solid white;
  padding: 4px;
  border-radius: 22px;
  backdrop-filter: blur(14px);
  box-shadow: 0 3px 16px #143c311c;
}
.journey button {
  height: 39px;
  padding: 0 10px;
  font-size: 12px;
  font-weight: 600;
  white-space: nowrap;
  color: #365149;
  border-radius: 18px;
  gap: 6px;
}
.journey .segment {
  color: inherit;
  text-align: left;
}
.journey .chosen {
  color: inherit;
  background: #edf1f9;
}
.journey-name {
  max-width: 90px;
  font-size: 13px;
  line-height: 16px;
}
.hint {
  font-size: 10px;
  font-weight: 450;
  line-height: 13px;
}
.mini-path {
  position: relative;
  width: 54px;
  height: 23px;
  margin: 0 5px;
}
.piece,
.mini-pin {
  position: absolute;
}
.piece {
  border-top: 2px solid currentColor;
  transform-origin: 0 50%;
  margin-top: -1px;
}
.mini-pin {
  border: 2px solid currentColor;
  background: white;
  width: 7px;
  height: 7px;
  border-radius: 50%;
  transform: translate(-50%, -50%);
}
@media (min-width: 921px) {
  .map-canvas .map-tag.withScope {
    top: auto;
    bottom: 9px;
    padding: 4px 8px;
    font-size: 10px;
  }
}
@media (min-width: 921px) and (max-width: 1150px) {
  .journey .mini-path {
    display: none;
  }
  .journey button {
    padding: 0 6px;
  }
  .journey-name {
    max-width: 60px;
  }
}
@media (max-width: 920px) {
  .journey {
    top: 61px;
    left: 12px;
    padding: 3px;
    max-width: calc(100% - 24px);
  }
  .journey button {
    padding: 0 8px;
    height: 34px;
  }
  .journey-name {
    max-width: 68px;
    font-size: 12px;
  }
  .mini-path {
    display: none;
  }
  .condensed {
    display: none;
  }
}
@media (max-width: 365px), (max-height: 710px) and (max-width: 920px) {
  .journey button {
    padding: 0 6px;
    height: 30px;
    font-size: 11px;
  }
  .journey .hint {
    display: none;
  }
  .journey {
    top: 58px;
  }
}

@media (max-width: 920px) and (max-height: 735px) {
  .journey {
    display: none;
  }
  .scope-picker {
    position: absolute;
    z-index: 5;
    display: flex;
    align-items: center;
    gap: 4px;
    left: 132px;
    bottom: 32px;
    padding: 0 10px;
    font-size: 12px;
    font-weight: 600;
    height: 36px;
    border-radius: 20px;
    background: #fffffff2;
  }
}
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
