<script setup lang="ts">
import { computed, ref, watch, onUnmounted } from 'vue'
import type { Item } from '@/api/trips'
import { clock, clamp, modeIcons, railLayout, railLinks, type Leg } from '@/stores/calendar'
import { itemIcon, itemType, labels } from '@/utils/ui'
import { usePhotoSources } from '@/utils/media'
import VoyageIcon from './VoyageIcon.vue'

const props = defineProps<{
  items: Item[]
  day: string
  dayIndex: number
  active: string
  width: number
  shown: boolean
  short: boolean
  canEdit: boolean
  legs: Leg[]
  parent?: Item
  inside: number
}>()
const emit = defineEmits<{
  (event: 'pick', id: string): void
  (event: 'expand'): void
  (event: 'add', at?: number): void
  (event: 'leg', leg: Leg): void
}>()
const zoom = ref(1)
const scale = computed(() => [68, 100, 154][zoom.value])
const hours = Array.from({ length: 25 }, (_, i) => clock(i * 60))
const pad = 32
const rows = computed(() => railLayout(props.items, props.day, scale.value))
const links = computed(() => railLinks(rows.value, props.legs, scale.value))
const count = computed(() => Math.max(1, ...rows.value.map((r) => r.lane + 1)))
const pitch = computed(() => (count.value >= 3 ? 48 : count.value === 2 ? 55 : 74))
const visibleRows = computed(() => Math.min(props.short ? 2 : 3, count.value))
const laneTop = (lane: number) => 34 + lane * pitch.value
const trackWidth = computed(() => 24 * scale.value + pad * 2 + 24)
const selected = computed(() => rows.value.find((r) => r.item.id === props.active))
const current = computed(() => selected.value?.item)
const cover = computed(() => current.value?.photos?.[0])
const { source, failed } = usePhotoSources(() => (cover.value ? [cover.value] : []))
const travel = computed(() => props.legs.reduce((total, l) => total + (l.duration || 0), 0))
const summary = computed(() => {
  const row = selected.value
  if (!row) return ''
  const leg = props.legs.find((l) => l.from === props.active)
  if (row.item.type === 'transport') {
    const n = row.item.elapsed_minutes || 0
    const duration = (n >= 60 ? Math.floor(n / 60) + ' 小时 ' : '') + (n % 60 ? (n % 60) + ' 分' : '')
    return [
      row.item.details.service_number,
      duration.trim() || row.item.stops[0]?.name,
      row.item.stops[row.item.stops.length - 1]?.name,
    ]
      .filter(Boolean)
      .join(' · ')
  }
  const minutes = row.end - row.start
  const time = row.overnight
    ? row.checkout
      ? '退房'
      : '住宿'
    : minutes
      ? minutes + ' 分钟'
      : clock(row.start)
  if (props.parent) return time + ' · ' + props.parent.title + '期间'
  if (props.inside) return time + ' · 期间另有 ' + props.inside + ' 项安排'
  if (leg) return time + ' · ' + leg.description
  return time + ' · ' + labels[itemType(row.item)]
})
const left = ref(0),
  top = ref(0)
let pendingLocate = false
function locate() {
  pendingLocate = !props.shown
  if (pendingLocate) return
  const row = selected.value
  const x = row ? row.left + Math.min(row.width / 2, props.width * 0.37) : scale.value * 9
  const wanted = clamp(pad + x - props.width / 2, 0, trackWidth.value - props.width)
  left.value = wanted === left.value ? wanted + 0.01 : wanted
  const y = Math.max(0, (row?.lane || 0) - visibleRows.value + 1) * pitch.value
  top.value = y === top.value ? y + 0.01 : y
}
watch(
  () => props.shown,
  (shown) => {
    if (shown && pendingLocate) locate()
  },
  { flush: 'post' },
)
watch(
  [
    () => props.day,
    () => props.width,
    visibleRows,
    count,
    scale,
    () => props.active,
    () => selected.value?.left,
    () => selected.value?.lane,
  ],
  locate,
  { immediate: true, flush: 'post' },
)
let ignoreUntil = 0
function pick(id: string) {
  if (Date.now() < ignoreUntil) return
  if (id === props.active) emit('expand')
  else emit('pick', id)
}
function slot(at: number) {
  if (props.canEdit && Date.now() >= ignoreUntil) emit('add', at)
}
function transfer(leg: Leg) {
  if (Date.now() >= ignoreUntil) emit('leg', leg)
}
// Use native scroll-view touch physics. Also allow mouse dragging in narrow H5 windows.
let actual = 0
function scrolled(e: any) {
  actual = e.detail.scrollLeft
}
function drag(event: any) {
  // #ifdef H5
  const origin = event.clientX,
    start = actual
  let moved = false
  function move(e: MouseEvent) {
    if (!moved && Math.abs(e.clientX - origin) < 5) return
    moved = true
    left.value = clamp(start + origin - e.clientX, 0, trackWidth.value - props.width)
  }
  function release() {
    if (moved) ignoreUntil = Date.now() + 220
    document.removeEventListener('mousemove', move)
    document.removeEventListener('mouseup', release)
  }
  document.addEventListener('mousemove', move)
  document.addEventListener('mouseup', release)
  cleanup = release
  // #endif
}
let cleanup = () => {}
onUnmounted(() => cleanup())
</script>
<template>
  <view class="mobile-calendar">
    <view class="day-row">
      <text class="bold">第 {{ dayIndex }} 天</text>
      <text class="sub">{{ items.length }} 项{{ travel ? ' · 交通约 ' + travel + ' 分' : '' }}</text>
      <text v-if="count > visibleRows" class="sub">↕ {{ count }} 行</text>
      <button class="density" aria-label="切换时间轴缩放" @tap="zoom = (zoom + 1) % 3">
        <VoyageIcon name="arrow-up-down" :size="14" class="rotate" />
        {{ ['紧凑', '标准', '详细'][zoom] }}
      </button>
    </view>
    <scroll-view
      scroll-x
      :scroll-y="count > visibleRows"
      class="day-rail"
      :scroll-left="left"
      :scroll-top="top"
      :style="{ height: laneTop(visibleRows) + 4 + 'px' }"
      @scroll="scrolled"
    >
      <view
        class="board"
        :style="{ width: trackWidth + 'px', height: laneTop(count) + 4 + 'px' }"
        @mousedown="drag"
      >
        <view
          v-for="(hour, i) in hours.slice(0, 24)"
          :key="hour"
          class="guide"
          :style="{ left: pad + i * scale + 'px', width: scale + 'px' }"
          @tap="slot(Math.min(i * 60, 1439))"
        />
        <view class="ruler">
          <text
            v-for="(hour, i) in hours"
            :key="hour"
            class="tick"
            :style="{ left: pad + i * scale + 'px' }"
          >
            {{ hour }}
          </text>
        </view>
        <button
          v-for="r in rows"
          :key="r.item.id"
          class="event"
          :class="[
            itemType(r.item),
            { selected: r.item.id === active, cancelled: r.item.status === 'cancelled' },
          ]"
          :style="{
            left: pad + r.left + 'px',
            width: r.width + 'px',
            top: laneTop(r.lane) + 'px',
            height: pitch - 5 + 'px',
          }"
          :aria-label="r.number + ' ' + r.item.title + ' ' + clock(r.start) + ' 至 ' + clock(r.end)"
          @tap="pick(r.item.id)"
        >
          <view class="event-copy" :style="{ maxWidth: Math.min(190, width - 42) + 'px' }">
            <view class="name">
              <VoyageIcon v-if="r.width >= 88 || r.width < 60" :name="itemIcon(r.item)" :size="14" />
              <text v-if="r.width >= 60" class="truncate">{{ r.item.title || '新安排' }}</text>
            </view>
            <text class="times">
              {{ clock(r.start) }}{{ r.width >= 94 && r.end > r.start ? ' – ' + clock(r.end) : '' }}
            </text>
          </view>
        </button>
        <view
          v-for="link in links"
          :key="link.leg.from"
          class="transfer"
          :style="{
            left: pad + link.left + 'px',
            top: laneTop(link.lane) + 'px',
            height: pitch - 5 + 'px',
          }"
        >
          <button
            class="drive"
            :style="{ width: link.drive + 'px' }"
            :aria-label="link.leg.label"
            @tap="transfer(link.leg)"
          >
            <VoyageIcon :name="modeIcons[link.leg.mode]" :size="14" />
            <text>{{ link.leg.real ? '' : '约' }}{{ link.leg.duration }}分</text>
          </button>
          <button
            v-if="link.free"
            class="free"
            :style="{ width: link.free - 4 + 'px' }"
            @tap="slot(link.at)"
          >
            空档 {{ link.leg.spare }} 分
          </button>
        </view>
      </view>
    </scroll-view>
    <button v-if="current" class="summary" aria-label="查看安排详情" @tap="emit('expand')">
      <image
        v-if="cover && !failed[cover.id] && source(cover)"
        class="thumb"
        mode="aspectFill"
        :src="source(cover)"
        @error="failed[cover.id] = true"
      />
      <view v-else :class="['thumb', itemType(current)]">
        <VoyageIcon :name="itemIcon(current)" :size="20" />
      </view>
      <view class="grow">
        <view class="truncate bold">{{ current.title || '未命名安排' }}</view>
        <view class="truncate sub">{{ summary }}</view>
      </view>
      <VoyageIcon name="chevron-up" :size="16" />
    </button>
    <view v-else class="empty-day">
      {{ canEdit ? '今天还没有安排，点时间格添加' : '今天还没有安排' }}
    </view>
  </view>
</template>
<style scoped lang="scss">
.mobile-calendar {
  background: white;
}
.day-row,
.name,
.transfer,
.thumb {
  display: flex;
  align-items: center;
}
.day-row {
  height: 38px;
  padding: 0 16px;
  gap: 9px;
  font-size: 17px;
}
.sub {
  font-size: 12px;
  color: #536d65;
}
.density {
  height: 31px;
  font-size: 12px;
  margin-left: auto;
  background: #edf5f0;
  color: var(--teal);
  padding: 0 11px;
  gap: 4px;
  border-radius: 18px;
}
.rotate {
  transform: rotate(90deg);
}
.day-rail {
  width: 100%;
  white-space: nowrap;
  user-select: none;
  overscroll-behavior: contain;
}
.board {
  position: relative;
  cursor: grab;
  font-variant-numeric: tabular-nums;
}
.guide,
.tick,
.event,
.transfer {
  position: absolute;
}
.guide {
  top: 26px;
  bottom: 4px;
  border-left: 1px solid #dfebe5;
}
.ruler {
  position: sticky;
  top: 0;
  background: #fff;
  z-index: 3;
  height: 27px;
  mask-image: linear-gradient(90deg, transparent, black 7%, black 93%, transparent);
}
.tick {
  transform: translateX(-50%);
  top: 5px;
  font-size: 12px;
  color: #506761;
  font-weight: 550;
}
.event {
  padding: 0;
  justify-content: flex-start;
  text-align: left;
  overflow: visible;
  border-radius: 11px;
  border-color: #2546350c;
}
.event-copy {
  position: sticky;
  left: 6px;
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
  padding: 0 min(6px, 8%);
  overflow: hidden;
  width: 100%;
}
.name {
  gap: 4px;
  line-height: 18px;
  font-size: 12.5px;
  font-weight: 650;
}
.times {
  font-size: 10.5px;
}
.activity {
  background: #def1e8;
  color: #195b4b;
}
.meal {
  background: #fce7d7;
  color: #97421f;
}
.transport {
  background: #e6e5fc;
  color: #514392;
}
.lodging {
  background: #dfeefa;
  color: #295e86;
}
.event.selected {
  background: var(--teal);
  color: #fff;
  box-shadow: 0 2px 6px #164d3c24;
}
.cancelled {
  text-decoration: line-through;
  opacity: 0.66;
}
.drive,
.free {
  padding: 0;
  gap: 2px;
  font-size: 10px;
  color: #547267;
}
.drive {
  position: relative;
  flex-direction: column;
  overflow: hidden;
}
.drive:before,
.drive:after {
  content: '';
  position: absolute;
  top: 34%;
  width: calc(50% - 10px);
  border-top: 2px dotted #9fb7af;
}
.drive:before {
  left: 0;
}
.drive:after {
  right: 0;
  display: block;
  transform: none;
  height: 0;
  border-radius: 0;
}
.free {
  margin: 0 2px;
  border: 1px dashed #b8d0c6;
  border-radius: 10px;
  background: #f8fbf9;
  height: 36px;
  font-size: 11px;
}
.summary {
  display: flex;
  width: calc(100% - 28px);
  margin: 6px 14px 0;
  padding: 7px 11px 7px 8px;
  background: #eef5f1;
  text-align: left;
  border-radius: 15px;
  height: 58px;
  gap: 10px;
  line-height: 1.5;
  font-size: 15px;
}
.thumb {
  width: 42px;
  height: 42px;
  flex: none;
  border-radius: 10px;
  justify-content: center;
}
.empty-day {
  text-align: center;
  line-height: 50px;
  color: var(--soft);
  font-size: 13px;
}
</style>
