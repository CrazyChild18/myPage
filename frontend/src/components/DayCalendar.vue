<script setup lang="ts">
import { computed, ref, watch, onMounted, onUnmounted, nextTick, getCurrentInstance } from 'vue'
import type { Item } from '@/api/trips'
import { blocksFor, clamp, clock, dragged, localClock, modeIcons, type Leg } from '@/stores/calendar'
import { itemIcon, itemType } from '@/utils/ui'
import VoyageIcon from './VoyageIcon.vue'

defineOptions({ options: { virtualHost: true } })
const props = defineProps<{
  items: Item[]
  day: string
  zone: string
  active: string
  editing: boolean
  canEdit: boolean
  tab: string
  shown: boolean
  legs: Leg[]
}>()
const emit = defineEmits<{
  (event: 'pick', id: string): void
  (event: 'add', at?: number): void
  (event: 'leg', leg: Leg): void
  (event: 'adjust', id: string, time: string, end: string): void
}>()
const density = ref(clamp(Math.round(Number(uni.getStorageSync('vp-density')) || 2), 1, 3))
const names = ['紧凑', '标准', '详细']
const pixelsPerHour = [42, 62, 100]
const scale = computed(() => pixelsPerHour[density.value - 1] / 60)
const pad = 24
const rows = computed(() => blocksFor(props.items, props.day, scale.value))
type Block = ReturnType<typeof blocksFor>[number]
const total = computed(() => 1440 * scale.value + pad * 2 + 20)
const hours = Array.from({ length: 25 }, (_, n) => clock(n * 60))
const duration = computed(() => props.legs.reduce((sum, l) => sum + (l.duration || 0), 0))
const now = ref(new Date())
const currentMinute = computed(() => {
  const local = localClock(now.value, props.zone)
  return local?.day === props.day ? local.minute : -1
})
const top = ref(0),
  target = ref(0),
  height = ref(450)
const fraction = computed(() => ({
  top: (100 * top.value) / total.value + '%',
  height: 100 * Math.min(1, height.value / total.value) + '%',
}))
const owner = getCurrentInstance()
let viewportY = 0,
  railY = 0,
  railH = 1
function measure(done?: () => void) {
  nextTick(() => {
    const query = uni.createSelectorQuery().in(owner?.proxy)
    query.select('.day-scroll').boundingClientRect()
    query.select('.mini-day').boundingClientRect()
    query.exec(([rect, bar]) => {
      if (!rect?.height || !bar?.height) return
      viewportY = rect.top
      height.value = rect.height
      railY = bar.top
      railH = bar.height
      done?.()
    })
  })
}
function scrollTo(y: number) {
  const value = clamp(y, 0, total.value - height.value)
  target.value = value === target.value ? value + 0.01 : value
}
function locate(id = props.active, force = false) {
  const selected = rows.value.find((b) => b.item.id === id) || rows.value[0]
  if (!selected) {
    scrollTo(pad + 8 * 60 * scale.value)
    return
  }
  const y = pad + selected.top
  if (force || y < top.value + 12 || y + selected.height > top.value + height.value - 12)
    scrollTo(y - (force ? 42 : Math.max(22, (height.value - selected.height) / 2)))
}
function densityMenu() {
  uni.showActionSheet({
    itemList: names.map((s, i) => s + (i + 1 === density.value ? ' · 当前' : '')),
    success: ({ tapIndex }) => {
      const minute = (top.value + height.value / 2 - pad) / scale.value
      const previous = density.value
      density.value = tapIndex + 1
      uni.setStorage({ key: 'vp-density', data: density.value })
      nextTick(() => {
        const row = rows.value.find((r) => r.item.id === props.active)
        const center = minute * scale.value + pad - height.value / 2
        const showActive =
          row &&
          (Math.abs(minute - (row.start + row.end) / 2) * pixelsPerHour[previous - 1]) / 60 <=
            height.value / 2
        scrollTo(
          showActive
            ? Math.min(
                pad + row.top - 30,
                Math.max(center, pad + row.top + row.height - height.value + 28),
              )
            : center,
        )
      })
    },
  })
}
function links() {
  const byId = new Map(rows.value.map((r) => [r.item.id, r]))
  return props.legs
    .map((leg) => {
      const a = byId.get(leg.from)!,
        b = byId.get(leg.to)!
      const y = a.top + a.height,
        space = b.top - y
      const compact = space < 20 || a.count > 1 || b.count > 1
      const bottom = pad + y
      return {
        leg,
        compact,
        slim: a.count > 1 || a.height < 55 || props.editing,
        style: {
          height: (compact ? 20 : Math.min(25, space)) + 'px',
          top: (compact ? bottom - 23 : bottom + Math.max(0, Math.min(6, (space - 25) / 2))) + 'px',
          ...(compact ? { right: 100 - ((a.lane + 1) * 100) / a.count + '%' } : {}),
        },
      }
    })
    .filter((c) => !(c.compact && props.editing))
}
const connections = computed(links)
const jumpBack = computed(() => {
  const row = rows.value.find((b) => b.item.id === props.active) || rows.value[0]
  if (!row) return ''
  if (top.value + height.value < row.top + pad + 10)
    return row === rows.value[0] ? '↓ 回到首项' : '↓ 定位当前站'
  if (top.value > row.top + pad + row.height - 10)
    return row === rows.value[0] ? '↑ 回到首项' : '↑ 定位当前站'
  return ''
})
watch(
  () => props.tab,
  (v) => {
    if (v === 'timeline') resize()
  },
)
const hasConflict = computed(
  () => rows.value.some((r) => r.conflict) || props.legs.some((l) => l.gap < 0),
)
const summary = computed(() => {
  const collision = props.legs.find((l) => l.gap < 0)
  if (collision) return collision.note
  if (hasConflict.value) return '时间冲突'
  if (!props.legs.length) return props.items.length + ' 项安排'
  const missing = props.legs.filter((l) => l.duration === null).length
  if (missing) return missing + ' 段缺坐标'
  return '交通' + (props.legs.some((l) => !l.real) ? '约 ' : ' ') + duration.value + ' 分'
})
let timer: ReturnType<typeof setInterval>
function resize() {
  measure(() => locate())
}
onMounted(() => {
  timer = setInterval(() => (now.value = new Date()), 15000)
  measure(() => locate(props.active, true))
  uni.onWindowResize(resize)
})
watch(
  () => props.day,
  () => {
    cancelGesture()
    measure(() => locate(props.active, true))
  },
)
watch(
  () => props.shown,
  (shown) => {
    if (shown) resize()
    else cancelGesture()
  },
)
watch(
  () => props.active,
  (id) => nextTick(() => locate(id)),
)
watch(
  () => rows.value.find((b) => b.item.id === props.active)?.start,
  () => {
    if (!drag.value) nextTick(() => locate())
  },
)
onUnmounted(() => {
  clearInterval(timer)
  uni.offWindowResize(resize)
  cancelGesture()
})

function clientY(e: any) {
  return e.touches?.[0]?.clientY ?? e.changedTouches?.[0]?.clientY ?? e.clientY ?? e.detail?.y
}
function blank(e: any) {
  if (!props.canEdit || blocked()) return
  const y = clientY(e)
  measure(() => {
    const at = clamp(Math.floor((y - viewportY + top.value - pad) / scale.value / 15) * 15, 0, 1425)
    if (Number.isFinite(at)) emit('add', at)
  })
}
function pick(id: string) {
  if (!blocked()) emit('pick', id)
}
const drag = ref<{
  id: string
  action: 'move' | 'resize'
  origin: number
  scroll: number
  delta: number
} | null>(null)
const preview = computed(() => {
  const d = drag.value,
    r = rows.value.find((r) => r.item.id === d?.id)
  if (!d || !r) return
  const value = dragged(r.item, d.action, d.delta)
  const changed = blocksFor([{ ...r.item, ...value }], props.day, scale.value)[0]
  return { ...changed, value }
})
let scrubbing = false,
  ignoreUntil = 0,
  scrollTimer: ReturnType<typeof setInterval> | undefined
function blocked() {
  return Date.now() < ignoreUntil || !!drag.value
}
function bindMouse(e: any) {
  // #ifdef H5
  if (e.type === 'mousedown') {
    document.addEventListener('mousemove', track)
    document.addEventListener('mouseup', finish)
    window.addEventListener('blur', cancelGesture)
  }
  // #endif
}
function begin(e: any, r: Block, action: 'move' | 'resize') {
  if (!props.editing || e.button > 0 || drag.value) return
  if (r.item.date !== r.item.end_date || r.item.timezone !== r.item.end_timezone) return
  measure()
  drag.value = { id: r.item.id, action, origin: clientY(e), scroll: top.value, delta: 0 }
  bindMouse(e)
}
function scrub(e: any) {
  scrubbing = true
  bindMouse(e)
  const y = clientY(e)
  measure(() => seek(y))
}
function seek(y: number) {
  scrollTo(((y - railY) / railH) * total.value - height.value / 2)
}
function track(e: any) {
  const y = clientY(e)
  if (scrubbing) {
    seek(y)
    return
  }
  const d = drag.value
  if (!d) return
  const update = () => {
    d.delta = (y - d.origin + top.value - d.scroll) / scale.value
  }
  update()
  clearInterval(scrollTimer)
  const direction = y < viewportY + 22 ? -1 : y > viewportY + height.value - 22 ? 1 : 0
  if (direction)
    scrollTimer = setInterval(() => {
      scrollTo(top.value + direction * 9)
      update()
    }, 35)
}
function cancelGesture() {
  clearInterval(scrollTimer)
  scrubbing = false
  drag.value = null
  // #ifdef H5
  document.removeEventListener('mousemove', track)
  document.removeEventListener('mouseup', finish)
  window.removeEventListener('blur', cancelGesture)
  // #endif
}
function finish() {
  const d = drag.value,
    p = preview.value
  cancelGesture()
  if (!d || !p || Math.abs(d.delta) < 7.5) return
  ignoreUntil = Date.now() + 350
  emit('adjust', d.id, p.value.time, p.value.end_time)
}
function cardStyle(r: Block) {
  const row = drag.value?.id === r.item.id && preview.value ? preview.value : r
  return {
    top: pad + row.top + 'px',
    height: row.height + 'px',
    left: (r.lane * 100) / r.count + '%',
    width: 100 / r.count + '%',
  }
}
function textTime(r: Block) {
  if (drag.value?.id === r.item.id && preview.value) r = preview.value
  if (r.item.timezone !== r.item.end_timezone && r.item.date === r.item.end_date)
    return r.item.time + ' → ' + r.item.end_time
  if (r.overnight)
    return r.checkout
      ? '退房 ' + r.item.end_time
      : r.item.date < props.day
        ? '续住'
        : '入住 ' + r.item.time
  return clock(r.start) + (r.start === r.end ? '' : ' – ' + clock(r.end))
}
function legTap(l: Leg) {
  if (!blocked()) emit('leg', l)
}
</script>
<template>
  <view class="calendar">
    <view class="viewport">
      <scroll-view
        class="day-scroll"
        scroll-y
        :scroll-top="target"
        @scroll="top = $event.detail.scrollTop"
        :show-scrollbar="false"
      >
        <view class="sheet" :style="{ height: total + 'px' }" @tap="blank">
          <view class="ruler" />
          <view
            class="tick"
            v-for="(h, i) in hours"
            :key="h"
            :style="{ top: pad + i * 60 * scale + 'px' }"
          >
            {{ h }}
          </view>
          <view class="tracks">
            <view
              v-for="r in rows"
              :key="r.item.id"
              class="event"
              role="button"
              tabindex="0"
              :aria-label="r.item.title + ' ' + textTime(r)"
              :class="[
                itemType(r.item),
                {
                  selected: r.item.id === active,
                  conflicting: r.conflict,
                  short: r.height < 51,
                  narrow: r.count > 1,
                  changing: drag?.id === r.item.id,
                  editable:
                    editing &&
                    r.item.date === r.item.end_date &&
                    r.item.timezone === r.item.end_timezone,
                  cancelled: r.item.status === 'cancelled',
                },
              ]"
              :style="cardStyle(r)"
              @tap.stop="pick(r.item.id)"
              @keydown.enter="pick(r.item.id)"
              @mousedown="begin($event, r, 'move')"
            >
              <view class="stripe" />
              <view class="category"><VoyageIcon :name="itemIcon(r.item)" :size="16" /></view>
              <view class="copy grow">
                <view class="truncate bold">{{ r.item.title || '新安排' }}</view>
                <view class="when truncate">{{ textTime(r) }}</view>
                <view
                  v-if="
                    r.height > 110 &&
                    r.count === 1 &&
                    !drag &&
                    (r.item.stops[0]?.address || r.item.description)
                  "
                  class="when truncate"
                >
                  {{ r.item.stops[0]?.address || r.item.description }}
                </view>
              </view>
              <text v-if="!editing" class="ordinal">{{ r.conflict ? '冲突' : r.number }}</text>
              <template
                v-if="
                  editing && r.item.date === r.item.end_date && r.item.timezone === r.item.end_timezone
                "
              >
                <view
                  class="grab"
                  aria-label="移动安排"
                  @touchstart.stop="begin($event, r, 'move')"
                  @touchmove.stop.prevent="track"
                  @touchend.stop="finish"
                  @touchcancel="cancelGesture"
                >
                  <VoyageIcon name="grip-vertical" :size="16" />
                </view>
                <view
                  class="stretch"
                  aria-label="拉伸结束时间"
                  @mousedown.stop="begin($event, r, 'resize')"
                  @touchstart.stop="begin($event, r, 'resize')"
                  @touchmove.stop.prevent="track"
                  @touchend.stop="finish"
                  @touchcancel="cancelGesture"
                >
                  <view />
                </view>
              </template>
            </view>
            <button
              v-for="c in connections"
              :key="c.leg.from"
              class="leg"
              :class="[c.leg.status, { compact: c.compact }]"
              :style="c.style"
              :aria-label="c.leg.label + ' ' + c.leg.note"
              @tap.stop="legTap(c.leg)"
            >
              <VoyageIcon :name="modeIcons[c.leg.mode]" :size="14" />
              <text v-if="!c.compact">{{ c.leg.label }}</text>
              <text v-if="!c.compact || (c.leg.status && !c.slim)" class="spare">{{ c.leg.note }}</text>
              <VoyageIcon name="chevron-down" :size="12" />
            </button>
          </view>
          <view
            v-if="currentMinute >= 0"
            class="now"
            :style="{ top: pad + currentMinute * scale + 'px' }"
          >
            <text>{{ clock(currentMinute) }}</text>
          </view>
        </view>
      </scroll-view>
      <view
        class="mini-day"
        role="slider"
        tabindex="0"
        aria-valuemin="0"
        aria-valuemax="1440"
        :aria-valuenow="Math.round(top / scale)"
        @keydown.up.prevent="scrollTo(top - 60 * scale)"
        @keydown.down.prevent="scrollTo(top + 60 * scale)"
        aria-label="全天缩略导航"
        @mousedown.stop="scrub"
        @touchstart.stop="scrub"
        @touchmove.stop.prevent="track"
        @touchend="finish"
        @touchcancel="cancelGesture"
      >
        <view
          v-for="r in rows"
          :key="r.item.id"
          class="mark"
          :class="[itemType(r.item), { focus: r.item.id === active }]"
          :style="{
            top: (100 * (pad + r.top)) / total + '%',
            height: (100 * Math.max(9, r.end - r.start) * scale) / total + '%',
          }"
        />
        <view class="lens" :style="fraction" />
      </view>
      <button v-if="jumpBack" class="return primary mini" @tap="locate(active, true)">
        {{ jumpBack }}
      </button>
      <view v-if="!rows.length" class="hint">当天暂无安排{{ canEdit ? '，点按时间添加' : '' }}</view>
    </view>
    <view class="calendar-foot row">
      <text class="summary truncate grow" :class="{ warning: hasConflict }">{{ summary }}</text>
      <button class="density" aria-label="时间缩放" @tap="densityMenu">
        <VoyageIcon name="arrow-up-down" :size="14" />
        {{ names[density - 1] }}
      </button>
      <button v-if="canEdit" class="add" @tap="emit('add')">
        <VoyageIcon name="plus" :size="16" />
        添加安排
      </button>
    </view>
  </view>
</template>
<style scoped>
.calendar,
.viewport {
  display: flex;
  flex-direction: column;
  flex: 1;
  min-height: 0;
  position: relative;
}
.viewport {
  padding-right: 31px;
  user-select: none;
}
.day-scroll {
  height: 0;
  flex: 1;
  overscroll-behavior: contain;
  mask-image: linear-gradient(transparent, #000 12px, #000 calc(100% - 12px), transparent);
}
.sheet {
  position: relative;
  font-variant-numeric: tabular-nums;
  cursor: crosshair;
}
.tick {
  position: absolute;
  left: 0;
  right: 0;
  transform: translateY(-50%);
  font-size: 11px;
  color: #485f5e;
  padding-left: 12px;
  display: flex;
  align-items: center;
  font-weight: 550;
  pointer-events: none;
}
.tick:after {
  content: '';
  position: absolute;
  left: 58px;
  right: 0;
  height: 1px;
  background: #243c4214;
}
.ruler {
  position: absolute;
  left: 53px;
  height: 100%;
  border-left: 1px solid #54706a2b;
}
.tracks {
  position: absolute;
  top: 0;
  left: 65px;
  right: 2px;
}
.event {
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 0 10px;
  background: rgba(255, 255, 255, 0.88);
  position: absolute;
  border-radius: 14px;
  box-shadow:
    0 2px 7px #2248360a,
    inset 0 0 0 1px #ffffffc9;
  cursor: pointer;
  color: #163831;
  transition: box-shadow 0.14s;
}
.event.selected {
  background: #f6fffc;
  box-shadow:
    0 0 0 2px #0c7660,
    0 4px 12px #0e735821;
  z-index: 1;
}
.event:not(.selected):hover {
  box-shadow: inset 0 0 0 1px #36897677;
}
.event.conflicting {
  box-shadow: inset 0 0 0 1px #cc4038;
  background: #fff3f1;
}
.event.conflicting.selected {
  outline: 2px solid #b72d28;
}
.conflicting .ordinal {
  color: #bc2924;
}
.event.cancelled {
  opacity: 0.55;
  text-decoration: line-through;
}
.activity {
  --tone: #349273;
  --ink: #12614c;
  --wash: #d9f3e7;
}
.transport {
  --tone: #8291d2;
  --ink: #554e97;
  --wash: #e9e8fa;
}
.lodging {
  --tone: #5899d1;
  --ink: #355a80;
  --wash: #deedfc;
}
.meal {
  --tone: #ec8859;
  --ink: #a44621;
  --wash: #ffe8dc;
}
.stripe {
  position: absolute;
  left: -14px;
  width: 5px;
  top: 0;
  bottom: 0;
  border-radius: 4px;
  background: var(--tone);
}
.category {
  color: var(--ink);
  background: var(--wash);
  height: 31px;
  width: 31px;
  border-radius: 11px;
  display: flex;
  align-items: center;
  justify-content: center;
  flex: none;
}
.copy {
  font-size: 14px;
  line-height: 1.38;
}
.when {
  font-size: 12px;
  color: #536664;
  margin-top: 2px;
}
.ordinal {
  font-size: 11px;
  color: #5e736e;
}
.narrow {
  padding: 0 6px;
  border-radius: 9px;
  border-left: 3px solid var(--tone);
}
.narrow .category,
.narrow .stripe,
.narrow .ordinal,
.short .ordinal {
  display: none;
}
.short .copy,
.narrow .copy {
  font-size: 12px;
}
.short .when,
.narrow .when {
  font-size: 11px;
  margin-top: 0;
}
.leg {
  position: absolute;
  left: 0;
  height: 25px;
  padding: 0 5px;
  gap: 5px;
  font-size: 12px;
  color: #2f6456;
  font-weight: 550;
  overflow: visible;
}
.leg:not(.compact):before {
  content: '';
  position: absolute;
  left: -12px;
  height: 70%;
  border-left: 2px dotted #7c9892;
}
.spare {
  font-weight: 450;
  border-left: 1px solid #22443627;
  padding-left: 6px;
  color: #4c625e;
}
.leg.tight,
.tight .spare {
  color: #a54709;
  background: #fff0dc;
}
.leg.conflict,
.conflict .spare {
  color: #bc332d;
  background: #ffebe8;
}
.leg.compact {
  height: 21px;
  left: auto;
  font-size: 10px;
  gap: 2px;
  background: #eaf5ef;
  padding: 0 4px;
  z-index: 2;
  transform: translateX(-3px);
}
.compact.conflict {
  background: #ffebe8;
}
.compact.tight {
  background: #fff0dc;
}
.editable {
  cursor: grab;
}
.changing {
  opacity: 0.94;
  box-shadow: 0 2px 17px #184f4b43;
  outline: 2px solid #087858;
  z-index: 6 !important;
  cursor: grabbing;
}
.grab,
.stretch {
  position: absolute;
  touch-action: none;
  display: flex;
  align-items: center;
  justify-content: center;
}
.grab {
  right: 0;
  color: #53796c;
  width: 28px;
  height: 100%;
  top: 0;
}
.stretch {
  bottom: -4px;
  height: 19px;
  width: 52%;
  left: 24%;
  cursor: ns-resize;
}
.stretch view {
  background: #629990;
  height: 3px;
  width: 25px;
  border-radius: 5px;
}
.editable .copy {
  padding-right: 15px;
}
.narrow.editable .copy {
  padding-bottom: 8px;
}
.narrow.editable .when {
  font-size: 10px;
}
.editable.short:not(.narrow) .copy {
  display: flex;
  gap: 5px;
}
.now {
  position: absolute;
  left: 5px;
  right: 0;
  pointer-events: none;
  z-index: 8;
  height: 2px;
  background: #e04d50;
}
.now text {
  position: absolute;
  top: -9px;
  background: #d7393c;
  color: white;
  font-size: 11px;
  font-weight: bold;
  padding: 2px 6px;
  border-radius: 11px;
}
.mini-day {
  position: absolute;
  top: 12px;
  bottom: 12px;
  right: 8px;
  width: 16px;
  cursor: ns-resize;
  touch-action: none;
  border-radius: 12px;
  background: #143c420e;
}
.mini-day:before {
  content: '';
  position: absolute;
  inset: 0 -7px;
}
.mark,
.lens {
  position: absolute;
  border-radius: 9px;
  pointer-events: none;
}
.mark {
  left: 5px;
  right: 5px;
  min-height: 4px;
  background: var(--tone);
  opacity: 0.8;
}
.mark.focus {
  background: #084936;
  opacity: 1;
}
.lens {
  left: 0;
  right: 0;
  border: 1px solid #126952a8;
  background: #257d680e;
}
.calendar-foot {
  border-top: 1px solid #27363219;
  padding: 13px 15px;
  gap: 7px;
}
.calendar-foot button {
  border-radius: 22px;
  background: #ffffffb8;
  height: 38px;
  color: var(--teal);
  font-size: 13px;
  padding: 0 11px;
  gap: 4px;
}
.summary {
  font-size: 12px;
  color: #425d56;
  font-weight: 550;
}
.summary.warning {
  color: #ae3831;
}
.return,
.hint {
  position: absolute;
  bottom: 16px;
  align-self: center;
}
.hint {
  font-size: 13px;
  color: var(--soft);
  background: #ffffffcf;
  padding: 8px 14px;
  border-radius: 20px;
  pointer-events: none;
}
@media (max-width: 1150px) {
  .calendar-foot {
    padding: 11px 9px;
    gap: 4px;
  }
  .calendar-foot button {
    padding: 0 7px;
  }
  .copy {
    font-size: 13px;
  }
  .event {
    gap: 6px;
  }
  .leg {
    font-size: 11px;
    gap: 3px;
  }
}
@media (max-width: 920px) {
  .calendar-foot {
    padding-right: 57px;
  }
}
@media (max-width: 370px) {
  .calendar-foot button {
    font-size: 12px;
    padding: 0 4px;
    gap: 2px;
  }
  .calendar-foot .summary {
    font-size: 11px;
  }
}
</style>
