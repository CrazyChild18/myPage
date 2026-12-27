<script setup lang="ts">
import { ref, computed, provide, nextTick, watch, getCurrentInstance } from 'vue'
import DayMenu from '@/components/DayMenu.vue'
import MobileCalendar from '@/components/MobileCalendar.vue'
import DayCalendar from '@/components/DayCalendar.vue'
import {
  clock,
  minute,
  insideSlot,
  itemsForDay,
  modeNames,
  modeIcons,
  modes,
  type Leg,
} from '@/stores/calendar'
import { displayedStops, type LegKey } from '@/map/journey'
import { useLegs } from '@/stores/legs'
import { writerKey } from '@/stores/trip'
import { useFileUpload } from '@/utils/files'
import ItemPhotos from '@/components/ItemPhotos.vue'
import TransportTicket from '@/components/TransportTicket.vue'
import dayjs from 'dayjs'
import { useItinerary } from '@/stores/itinerary'
import { labels, itemIcon, itemType, typeIcon, money, toast, confirm } from '@/utils/ui'
import { onLoad, onResize } from '@dcloudio/uni-app'
import { initialSection, workspacePath, type Section } from '@/stores/sections'
import TripNavigation from '@/components/TripNavigation.vue'
import TripOverview from '@/components/TripOverview.vue'
import Expenses from '@/components/Expenses.vue'
import Checklist from '@/components/Checklist.vue'
import Attachments from '@/components/Attachments.vue'
import VoyageIcon from '@/components/VoyageIcon.vue'
import Assistant from '@/components/Assistant.vue'
import MapCanvas from '@/components/MapCanvas.vue'
import Editor from '@/components/Editor.vue'
import Modal from '@/components/Modal.vue'
const assistant = ref<InstanceType<typeof Assistant>>()
const section = ref<Section>('plan')
const frozen = ref(false)
const mapCanvas = ref<InstanceType<typeof MapCanvas>>()
const dayMenu = ref<{ left: number; top: number; bottom: number }>()
const pageInstance = getCurrentInstance()?.proxy
const owner = ref('')
const planMounted = ref(false)
const overviewMounted = ref(false)
onLoad((opt) => {
  section.value = opt?.item ? 'plan' : initialSection(opt?.section)
  if (section.value === 'attachments') owner.value = String(opt?.owner || '')
  planMounted.value = section.value === 'plan'
  overviewMounted.value = section.value === 'overview'
})
const {
  trip,
  error,
  canEdit,
  busy,
  offline,
  reload,
  editing,
  saving,
  conflict,
  tab,
  items,
  days,
  date,
  active,
  visible,
  current,
  pending,
  choose,
  selectDay,
  start,
  cancel,
  closeCleanEditor,
  save,
  leave,
  add,
  remove,
  move,
  reschedule,
  reconcile,
  write,
} = useItinerary(() => frozen.value)
const calendarDay = computed(() => !!date.value && date.value !== 'later')
const leftClosed = ref(false),
  rightClosed = ref(false)
const slotTime = ref<number>()
const { legs, lines, refreshLegs, readLegs } = useLegs(
  trip,
  visible,
  computed(() => (section.value === 'plan' ? date.value : '')),
)
const agenda = computed(() => {
  const saved = trip.value?.itinerary_items || []
  const list = [...days.value]
  if (saved.some((i) => i.status === 'unscheduled')) list.push('later')
  return list.map((day) => {
    const entries = itemsForDay(saved, day)
    return { day, entries, legs: readLegs(entries, day) }
  })
})
const onward = computed(() => legs.value.find((l) => l.from === active.value))
const overviewStops = computed(() => {
  const links = new Map(legs.value.filter((l) => l.duration !== 0).map((l) => [l.from, l]))
  return visible.value.map((item) => ({ item, leg: links.get(item.id) }))
})
const selectedLink = ref<LegKey>()
const viewedLeg = computed(() => {
  const link = selectedLink.value
  const leg = onward.value
  return link && leg && link.from === leg.from && link.to === leg.to ? leg : undefined
})
watch(
  [active, date],
  () => {
    selectedLink.value = undefined
  },
  { flush: 'sync' },
)
function overview() {
  selectedLink.value = undefined
  choose('')
  tab.value = 'timeline'
  mapCanvas.value?.overview()
}
function pickLeg(link: LegKey) {
  if (!legs.value.some((l) => l.from === link.from && l.to === link.to)) return
  if (viewedLeg.value?.from === link.from && viewedLeg.value.to === link.to) return overview()
  rightClosed.value = false
  choose(link.from, true)
  selectedLink.value = { from: link.from, to: link.to }
}
const selectedIndex = computed(() => visible.value.findIndex((i) => i.id === active.value) + 1)
const nextStop = computed(() => visible.value.find((i) => i.id === onward.value?.to))
function changeLeg(l: Leg) {
  const to = visible.value.find((i) => i.id === l.to)
  if (!canEdit.value || saving.value || uploading.value || busy.value) {
    toast(l.description)
    return
  }
  uni.showActionSheet({
    title: '前往' + (to?.title || '下一站') + ' · 选择后保存行程生效',
    itemList: modes.map((m) => modeNames[m] + (l.mode === m ? ' · 当前' : '')),
    success: ({ tapIndex }) => {
      const mode = modes[tapIndex]
      if (!mode || mode === l.mode || !legs.value.some((x) => x.from === l.from && x.to === l.to)) return
      if (!editing.value) start()
      if (!editing.value) return
      const item = items.value.find((i) => i.id === l.from)
      if (item) {
        item.onward_mode = mode
        choose(l.from)
        rightClosed.value = false
      }
    },
  })
}
function adjust(id: string, time: string, end: string) {
  if (!editing.value || saving.value) return
  const item = items.value.find((i) => i.id === id)
  if (!item) return
  choose(id)
  item.time = time
  item.end_time = end
  reschedule()
}
function pickItem(id: string) {
  if (active.value === id && !viewedLeg.value && !editing.value) return overview()
  selectedLink.value = undefined
  rightClosed.value = false
  choose(id, true)
}
function focusSegment(id: string) {
  selectedLink.value = undefined
  rightClosed.value = false
  choose(id)
}
const addingInside = ref('')
const canNest = computed(() => {
  const item = current.value
  return (
    canEdit.value &&
    item &&
    itemType(item) === 'activity' &&
    item.status !== 'cancelled' &&
    item.date &&
    item.date === item.end_date &&
    item.timezone === item.end_timezone &&
    minute(item.end_time) - minute(item.time) > 1
  )
})
function createAt(at?: number, inside = '') {
  if (!canEdit.value || saving.value || uploading.value || busy.value) return
  addingInside.value = inside
  slotTime.value = at
  addMenu.value = true
}
provide(writerKey, write)
const gallery = ref<InstanceType<typeof ItemPhotos>>()
const showReferences = ref(false)
const { selectFile, uploading } = useFileUpload(async (file) => {
  await reload()
  await nextTick()
  if (file.owner_id === active.value) gallery.value?.showPhoto(file.id)
})
function addPhoto() {
  if (trip.value && current.value && !editing.value && canEdit.value && !busy.value && !offline.value)
    selectFile(trip.value, { type: 'itinerary_item', id: current.value.id }, 'photo')
}
const drag = ref(''),
  addMenu = ref(false)
const windowInfo = uni.getWindowInfo()
const width = ref(windowInfo.windowWidth)
const height = ref(windowInfo.windowHeight)
onResize(({ size }) => {
  width.value = size?.windowWidth ?? uni.getWindowInfo().windowWidth
  height.value = size?.windowHeight ?? uni.getWindowInfo().windowHeight
})
const phone = computed(() => width.value <= 920)
const parent = computed(() => items.value.find((i) => i.id === current.value?.parent_item_id))
const children = computed(() =>
  active.value ? items.value.filter((i) => i.parent_item_id === active.value) : [],
)
function showDayMenu() {
  if (Date.now() - movedAt < 300) return
  uni
    .createSelectorQuery()
    .in(pageInstance)
    .select('#choose-day')
    .boundingClientRect()
    .exec(([rect]) => {
      if (rect) dayMenu.value = { left: rect.left, top: rect.top, bottom: rect.bottom }
    })
}
watch([width, height, section], () => {
  dayMenu.value = undefined
})
function openDay(day: string) {
  dayMenu.value = undefined
  if (date.value === day) return
  selectDay(day)
  tab.value = 'timeline'
}
function expand() {
  if (current.value) tab.value = 'detail'
}
function toggleSheet() {
  if (tab.value === 'detail') overview()
  else expand()
}
let origin = 0,
  movedAt = 0
function touchSheet(e: any) {
  origin = e.touches[0]?.clientY
}
function releaseSheet(e: any) {
  const distance = e.changedTouches[0]?.clientY - origin
  if (Math.abs(distance) < 16) return
  movedAt = Date.now()
  if (distance > 0) overview()
  else expand()
}
function tapSheet() {
  if (Date.now() - movedAt > 300) toggleSheet()
}
watch(editing, (v) => {
  if (!v && phone.value) tab.value = 'timeline'
})

const dateLabel = (d: string) => (d ? dayjs(d).format('M月D日') : '日期待定')
const dayIndex = computed(() => days.value.indexOf(date.value) + 1)
const stripTarget = ref('')
// Apply the target after the desktop scroll-view has been laid out, including
// when returning from another section or rotating out of the phone layout.
watch(
  [width, section, leftClosed, date, dayIndex],
  async () => {
    stripTarget.value = ''
    await nextTick()
    if (!phone.value && section.value === 'plan' && !leftClosed.value) {
      stripTarget.value = date.value === 'later' ? 'day-later' : 'day-' + dayIndex.value
    }
  },
  { immediate: true, flush: 'post' },
)
const hasLater = computed(() => editing.value || items.value.some((i) => i.status === 'unscheduled'))
function jumpTo(item: { id: string; date: string }) {
  selectDay(item.date)
  choose(item.id, true)
}
const routeSummary = computed(() => {
  const i = current.value
  if (!i?.routes.length) return ''
  const count = i.details.mode === 'flight' ? displayedStops(i).length : i.stops.length
  const approx = i.routes.some((r) => r.approximate)
  const km = (i.routes.reduce((sum, r) => sum + r.distance_m, 0) / 1000).toFixed(1)
  const minutes = i.routes.every((r) => r.duration_s)
    ? Math.round(i.routes.reduce((sum, r) => sum + (r.duration_s || 0), 0) / 60)
    : 0
  return (
    (approx ? '估算距离' : '路线距离') +
    ' ' +
    km +
    ' 公里' +
    (minutes ? ' · 路线耗时 ' + minutes + ' 分钟' : '') +
    (i.routes.length < count - 1 ? ' · 部分区间' : '')
  )
})
const selectedCost = computed(() =>
  trip.value?.expenses.expenses.find((x) => x.item_id === active.value),
)
const attachments = computed(
  () =>
    trip.value?.attachments.filter(
      (x) =>
        x.purpose === 'attachment' && x.owner_type === 'itinerary_item' && x.owner_id === active.value,
    ) || [],
)
const title = computed(() =>
  date.value === 'later'
    ? '灵感待排'
    : date.value
      ? '第 ' + dayIndex.value + ' 天 · ' + dateLabel(date.value)
      : '全部行程',
)
const dayChoices = computed(() => [
  { value: '', label: '全部日期', hint: '' },
  ...days.value.map((d, i) => ({
    value: d,
    label: '第 ' + (i + 1) + ' 天',
    hint: dateLabel(d) + ' · 周' + '日一二三四五六'[dayjs(d).day()],
  })),
  ...(hasLater.value ? [{ value: 'later', label: '待安排', hint: '' }] : []),
])
const travelMinutes = computed(() => legs.value.reduce((total, leg) => total + (leg.duration || 0), 0))
function selected(i: number) {
  const day = dayChoices.value[i]
  if (day) openDay(day.value)
}
function switchSection(next: Section, filter = '') {
  if (next === 'plan') planMounted.value = true
  if (next === 'overview') overviewMounted.value = true
  owner.value = next === 'attachments' ? filter : ''
  section.value = next
  uni.pageScrollTo({ scrollTop: 0, duration: 0 })
  // #ifdef H5
  if (location.hash.startsWith('#/pages-trip/workspace?')) {
    history.replaceState(history.state, '', workspacePath(location.hash, next, owner.value))
  }
  // #endif
}
function openInPlan(day: string, id?: string, to?: string) {
  selectSection('plan')
  if (section.value !== 'plan') return
  leftClosed.value = rightClosed.value = false
  selectedLink.value = undefined
  selectDay(day)
  if (id && to) pickLeg({ from: id, to })
  else if (id) choose(id, true)
  else nextTick(() => mapCanvas.value?.overview())
}
function selectSection(next: Section) {
  if (next === section.value || frozen.value || saving.value || busy.value || uploading.value) return
  if (!closeCleanEditor()) return toast('请先保存行程或取消修改')
  switchSection(next)
}
watch(editing, (value) => {
  if (value && section.value !== 'plan') switchSection('plan')
})
function editExpenseItem(id: string) {
  const item = items.value.find((i) => i.id === id)
  if (!item || busy.value || !canEdit.value) return
  switchSection('plan')
  selectDay(item.date || 'later')
  choose(id)
  editSelected()
}
async function routes() {
  if (
    trip.value &&
    (await confirm(
      '重新计算交通路线',
      '使用' + labels[trip.value.map_provider] + '重新查询路线，可能使用地图配额。',
      '重新计算',
    ))
  ) {
    await write('/routes', 'POST', {}, ({ updated, approximate, missing, retained }) => {
      refreshLegs()
      const report = [
        updated && '已更新 ' + updated + ' 段',
        approximate && '示意线 ' + approximate + ' 段',
        retained && '保留原路线 ' + retained + ' 段',
        missing && '缺坐标 ' + missing + ' 段',
      ].filter(Boolean)
      if (report.length > 1)
        uni.showModal({
          title: '路线计算结果',
          content: report.join('，') + '。未查到路线时会显示示意线或保留原路线。',
          showCancel: false,
        })
      else toast(report[0] || '暂无交通路线')
    })
  }
}
function addOne(k: string) {
  addMenu.value = false
  const group = items.value.find((i) => i.id === addingInside.value)
  if (addingInside.value && (!group || group.id !== active.value || !canNest.value)) return
  const slot = group && insideSlot(group, items.value)
  if (group && !slot) return toast('活动期间已排满，可在编辑中手动指定归属')
  if (!editing.value) start()
  if (!editing.value) return
  rightClosed.value = false
  if (group && slot) {
    const { at, duration } = slot
    selectDay(group.date)
    add(k, at)
    if (current.value?.id.startsWith('local-')) {
      current.value.parent_item_id = group.id
      current.value.end_time = clock(at + duration)
      current.value.timezone = group.timezone
      current.value.end_timezone = group.end_timezone
    }
  } else add(k, slotTime.value)
  slotTime.value = undefined
}
function shift(n: number) {
  move(active.value, visible.value.findIndex((i) => i.id === active.value) + n)
}
const timeText = (s: string) => s || '待定'
function editSelected() {
  if (section.value !== 'plan') switchSection('plan')
  rightClosed.value = false
  selectedLink.value = undefined
  start()
  tab.value = current.value ? 'detail' : 'timeline'
}
function addFirst() {
  createAt()
}
function dropItem(i: number) {
  move(drag.value, i)
  drag.value = ''
}
</script>
<template>
  <view class="trip-shell">
    <view class="trip-header">
      <TripNavigation
        :trip="trip"
        :section="section"
        :editing="editing"
        :can-edit="canEdit"
        :busy="busy || uploading || frozen"
        :pending="pending.length"
        :saving="saving"
        :conflict="conflict"
        @leave="leave"
        @assistant="assistant?.show()"
        @references="showReferences = true"
        @edit="editSelected"
        @select="selectSection"
        @routes="routes"
        @refresh="reload()"
        @save="save"
        @cancel="cancel"
      />
    </view>
    <view v-if="error" class="error spread">
      {{ error }}
      <button v-if="conflict" :disabled="saving" class="mini outline" @tap="reconcile">对比更新</button>
      <button v-else-if="!editing" class="mini outline" @tap="reload()">重试</button>
    </view>
    <TripOverview
      v-if="trip && overviewMounted"
      :shown="section === 'overview'"
      :agenda="agenda"
      :count="trip.itinerary_items.length"
      :width="width"
      @open="openInPlan"
    />
    <view v-if="trip && section !== 'plan' && section !== 'overview'" class="container resources">
      <Expenses
        v-if="section === 'expenses'"
        :trip="trip"
        :can-edit="canEdit"
        :busy="busy"
        @freeze="frozen = $event"
        @edit-item="editExpenseItem"
      />
      <Checklist
        v-if="section === 'checklist'"
        :trip="trip"
        :can-edit="canEdit"
        :busy="busy"
        @freeze="frozen = $event"
      />
      <Attachments
        v-if="section === 'attachments'"
        :trip="trip"
        :can-edit="canEdit"
        :busy="busy"
        :initial-owner="owner"
        @freeze="frozen = $event"
        @refresh="reload()"
      />
    </view>
    <view
      v-if="trip && planMounted"
      v-show="section === 'plan'"
      class="workspace"
      :class="{ editing, saving }"
    >
      <view
        class="panels"
        :class="[
          'show-' + tab,
          { 'hide-left': leftClosed, 'hide-right': rightClosed, 'single-day': calendarDay },
        ]"
      >
        <button
          class="desktop toggle left-toggle"
          :aria-label="leftClosed ? '展开时间轴' : '收起时间轴'"
          @tap="leftClosed = !leftClosed"
        >
          <VoyageIcon :name="leftClosed ? 'chevron-right' : 'chevron-left'" :size="17" />
        </button>
        <button
          class="desktop toggle right-toggle"
          :aria-label="rightClosed ? '展开详情' : '收起详情'"
          @tap="rightClosed = !rightClosed"
        >
          <VoyageIcon :name="rightClosed ? 'chevron-left' : 'chevron-right'" :size="17" />
        </button>
        <view v-if="phone" class="sheet-head" @touchstart="touchSheet" @touchend="releaseSheet">
          <button
            class="grip"
            :aria-label="tab === 'detail' ? '收起面板' : '展开安排详情'"
            :disabled="!current && tab !== 'detail'"
            @tap="tapSheet"
          >
            <view />
          </button>
          <view class="day-row">
            <button
              id="choose-day"
              class="day-picker"
              aria-haspopup="menu"
              :aria-expanded="!!dayMenu"
              @tap="showDayMenu"
              :aria-label="title + '，选择日期'"
            >
              <text>{{ calendarDay ? '第 ' + dayIndex + ' 天' : title }}</text>
              <text v-if="calendarDay" class="day-date">{{ dateLabel(date) }}</text>
              <VoyageIcon :name="dayMenu ? 'chevron-up' : 'chevron-down'" :size="15" />
            </button>
            <view class="day-meta grow truncate">
              {{ visible.length }} 项
              <text v-if="calendarDay && travelMinutes">· 交通约 {{ travelMinutes }} 分</text>
            </view>
            <button
              v-if="tab === 'detail'"
              class="sheet-action"
              aria-label="收起详情"
              @tap="toggleSheet"
              role="button"
              tabindex="0"
              @keydown.enter.space.prevent="toggleSheet"
            >
              <VoyageIcon name="x" :size="18" />
            </button>
            <button
              v-else-if="canEdit"
              class="sheet-action add-event"
              :disabled="busy || saving || uploading"
              aria-label="添加安排"
              @tap="createAt()"
            >
              <VoyageIcon name="plus" :size="19" />
              <text>添加</text>
            </button>
          </view>
        </view>
        <view class="block timeline panel" :class="{ daily: calendarDay }">
          <view v-if="!phone" class="spread panel-head">
            <button
              id="choose-day"
              class="dayselect"
              aria-haspopup="menu"
              :aria-expanded="!!dayMenu"
              :aria-label="title + '，选择日期'"
              @tap="showDayMenu"
            >
              {{ title }}
              <VoyageIcon :name="dayMenu ? 'chevron-up' : 'chevron-down'" :size="16" />
            </button>
            <view class="line">
              <button
                class="icon-btn"
                aria-label="前一天"
                :disabled="dayIndex < 2"
                @tap="selected(dayIndex - 1)"
              >
                <VoyageIcon name="chevron-left" />
              </button>
              <button
                class="icon-btn"
                aria-label="后一天"
                :disabled="dayIndex === days.length"
                @tap="selected(dayIndex + 1)"
              >
                <VoyageIcon name="chevron-right" />
              </button>
            </view>
          </view>
          <scroll-view v-if="!phone" scroll-x class="strip" :scroll-into-view="stripTarget">
            <button id="day-0" :class="{ active: !date }" @tap="selectDay('')">全部</button>
            <button
              v-for="(d, i) in days"
              :id="'day-' + (i + 1)"
              :key="d"
              :class="{ active: d === date }"
              @tap="selectDay(d)"
            >
              D{{ i + 1 }}
            </button>
            <button
              id="day-later"
              v-if="hasLater"
              :class="{ active: date === 'later' }"
              @tap="selectDay('later')"
            >
              待排
            </button>
          </scroll-view>
          <MobileCalendar
            v-if="phone && calendarDay"
            :day="date"
            :shown="tab === 'timeline' && section === 'plan'"
            :width="width"
            :short="height < 740"
            :items="visible"
            :active="active"
            :legs="legs"
            :can-edit="canEdit"
            :parent="parent"
            :inside="children.length"
            @pick="pickItem"
            @expand="expand"
            @leg="pickLeg"
            @add="createAt"
          />
          <DayCalendar
            v-else-if="calendarDay"
            :day="date"
            :items="visible"
            :active="active"
            :zone="trip.timezone"
            :editing="editing"
            :can-edit="canEdit"
            :shown="section === 'plan' && !leftClosed"
            :tab="tab"
            :legs="legs"
            @pick="pickItem"
            @adjust="adjust"
            @leg="pickLeg"
            @add="createAt"
          />
          <template v-else>
            <view v-if="!phone" class="spread section">
              <text class="bold">
                {{ date === 'later' ? '灵感' : date ? '当天安排' : '行程概览' }} · {{ visible.length }}
              </text>
              <button class="flat mini" v-if="editing" @tap="createAt()">
                <VoyageIcon name="plus" :size="15" />
                添加安排
              </button>
              <text v-else class="small">{{ labels[trip.role] }}</text>
            </view>
            <scroll-view
              scroll-y
              class="body grow"
              :scroll-into-view="editing ? '' : 'row-' + active"
              :scroll-with-animation="true"
            >
              <view v-if="!visible.length" class="empty">
                <VoyageIcon name="sun" :size="29" />
                {{ date === 'later' ? '暂时没有待安排的灵感' : '今天还没有安排' }}
                <button v-if="canEdit" class="outline" @tap="addFirst">添加第一项</button>
              </view>
              <view v-for="(item, i) in visible" :key="item.id" :id="'row-' + item.id">
                <view
                  v-if="!date && (i === 0 || item.date !== visible[i - 1].date)"
                  class="small section"
                >
                  {{ dateLabel(item.date) }}
                </view>
                <view
                  class="timeline-item row click"
                  :class="{ picked: item.id === active }"
                  :draggable="editing"
                  @dragstart="drag = item.id"
                  @dragover.prevent
                  @drop.prevent="dropItem(i)"
                  role="button"
                  tabindex="0"
                  @keydown.enter="pickItem(item.id)"
                  @tap="pickItem(item.id)"
                >
                  <view class="time">
                    {{ date && date !== 'later' && item.date < date ? '跨日' : timeText(item.time) }}
                    <view class="small">
                      {{
                        item.end_date > item.date ? dayjs(item.end_date).format('MM.DD') : item.end_time
                      }}
                    </view>
                  </view>
                  <view :class="['type-dot', itemType(item)]">
                    <VoyageIcon :name="itemIcon(item)" :size="17" />
                  </view>
                  <view class="grow">
                    <view class="bold break">{{ item.title || '未命名安排' }}</view>
                    <view class="small truncate">
                      {{
                        item.stops[0]?.name && item.stops[0]?.name !== item.title
                          ? item.stops[0].name
                          : item.stops[0]?.city || labels[itemType(item)]
                      }}
                    </view>
                  </view>
                  <view v-if="editing" class="muted desktop">
                    <VoyageIcon name="grip-vertical" :size="16" />
                  </view>
                  <view v-else-if="item.id === active" class="mobile" @tap.stop="choose(item.id, true)">
                    <VoyageIcon name="chevron-right" />
                  </view>
                </view>
              </view>
            </scroll-view>
          </template>
        </view>
        <view class="panel map-area">
          <MapCanvas
            ref="mapCanvas"
            :phone="phone"
            :compact="phone && tab === 'detail'"
            :trip="trip"
            :items="visible"
            :active="active"
            :day="date"
            :connections="lines"
            :leg="viewedLeg"
            @select="pickItem"
            @leg="pickLeg"
            @clear="overview"
            @focus-segment="focusSegment"
          />
        </view>
        <view class="block panel detail">
          <scroll-view :key="active" scroll-y class="detail-scroll">
            <view class="detail-in">
              <view v-if="conflict" class="error">
                其他设备已更新，请保留需要的内容后取消草稿并刷新。
              </view>
              <view v-if="viewedLeg && current && nextStop" class="flex-col fact link-detail">
                <view class="spread">
                  <text class="subhead">路线详情</text>
                  <button class="flat mini" @tap="overview">返回全程</button>
                </view>
                <button class="route-end" @tap="pickItem(current.id)">
                  <text>起</text>
                  <view class="grow break">{{ current.title }}</view>
                  <VoyageIcon name="chevron-right" :size="15" />
                </button>
                <button class="route-end leg-mode" @tap="changeLeg(viewedLeg)">
                  <VoyageIcon :name="modeIcons[viewedLeg.mode]" :size="18" />
                  <view class="grow">
                    <view>{{ viewedLeg.description }}</view>
                    <view v-if="canEdit" class="small">更改交通方式</view>
                  </view>
                  <VoyageIcon v-if="canEdit" name="chevron-down" :size="15" />
                </button>
                <button class="route-end" @tap="pickItem(nextStop.id)">
                  <text>终</text>
                  <view class="grow break">{{ nextStop.title }}</view>
                  <VoyageIcon name="chevron-right" :size="15" />
                </button>
              </view>
              <template v-else-if="editing">
                <Editor
                  :timed="calendarDay"
                  :items="items"
                  v-if="current"
                  :key="current.id"
                  :item="current"
                  :trip="trip"
                  @move="shift"
                  @reschedule="reschedule"
                  @review="jumpTo"
                  @remove="remove"
                />
                <view v-else class="empty">选择时间轴上的安排，或添加一项。</view>
                <button class="outline add-more" @tap="createAt()">
                  <VoyageIcon name="plus" />
                  添加安排
                </button>
              </template>
              <template v-else>
                <view v-if="!phone" class="spread">
                  <text class="subhead">
                    {{ current ? '安排详情' : calendarDay ? '当天全程' : '行程概览' }}
                  </text>
                  <view class="row small">
                    {{ title
                    }}{{ calendarDay && current ? ' · ' + selectedIndex + '/' + visible.length : '' }}
                    <button
                      v-if="current"
                      class="icon-btn mini"
                      aria-label="取消聚焦"
                      role="button"
                      tabindex="0"
                      @tap="overview"
                      @keydown.enter.space.prevent="overview"
                    >
                      <VoyageIcon name="x" :size="17" />
                    </button>
                  </view>
                </view>
                <view v-if="current" class="flex-col fact">
                  <view v-if="!phone || !current.photos?.length" class="row">
                    <view :class="['tag line', itemType(current)]">
                      <VoyageIcon :name="itemIcon(current)" :size="14" />
                      {{ labels[itemType(current)] }}
                    </view>
                    <text v-if="current.details.mode" class="small">
                      {{ labels[current.details.mode] }}
                    </text>
                    <view class="grow" />
                    <button
                      v-if="canEdit && !current.photos?.length"
                      class="mini flat add-photo"
                      :disabled="busy || uploading || offline"
                      @tap="addPhoto"
                    >
                      <VoyageIcon name="image" :size="16" />
                      {{ uploading ? '上传中…' : '添加展示图' }}
                    </button>
                  </view>
                  <view class="spread wrap">
                    <view class="heading break">{{ current.title }}</view>
                    <button
                      v-if="canNest"
                      class="flat mini add-child"
                      :disabled="busy || uploading"
                      @tap="createAt(undefined, current.id)"
                    >
                      <VoyageIcon name="plus" :size="15" />
                      添加期间安排
                    </button>
                  </view>
                  <TransportTicket
                    v-if="current.type === 'transport'"
                    :item="current"
                    :key="current.id"
                  />
                  <ItemPhotos
                    v-if="current.photos?.length"
                    ref="gallery"
                    :key="current.id"
                    :photos="current.photos"
                    :title="current.title"
                    :can-edit="canEdit"
                    :is-owner="trip.role === 'owner'"
                    :busy="busy || uploading || offline"
                    @add="addPhoto"
                  />
                  <view v-if="current.type !== 'transport'" class="spread wrap schedule">
                    <view v-if="current.status === 'unscheduled'" class="small">日期待定</view>
                    <view v-else class="line">
                      <VoyageIcon name="clock-3" :size="16" />
                      {{ dateLabel(current.date) }} {{ current.time }} –
                      {{ current.end_date !== current.date ? dateLabel(current.end_date) : '' }}
                      {{ current.end_time }}
                    </view>
                    <view class="small">
                      {{ current.timezone
                      }}{{
                        current.timezone !== current.end_timezone ? ' → ' + current.end_timezone : ''
                      }}
                    </view>
                  </view>
                  <button v-if="parent" class="nested" @tap="jumpTo(parent)">
                    <VoyageIcon name="chevron-up" :size="15" />
                    <text class="truncate">归属 · {{ parent.title }}</text>
                  </button>
                  <view v-if="children.length" class="nested-list">
                    <text class="small">期间安排 · {{ children.length }}</text>
                    <button
                      v-for="child in children"
                      :key="child.id"
                      class="nested"
                      @tap="jumpTo(child)"
                    >
                      <VoyageIcon :name="itemIcon(child)" :size="15" />
                      <text class="truncate grow">{{ child.time }} · {{ child.title }}</text>
                      <VoyageIcon name="chevron-right" :size="15" />
                    </button>
                  </view>
                  <view class="divider" />
                  <template v-if="current.type !== 'transport'">
                    <view v-for="(s, n) in current.stops" :key="n" class="row stop">
                      <VoyageIcon name="map-pin" color="#28705b" />
                      <view class="grow">
                        <view class="bold">{{ s.name || s.city || '待补充地点' }}</view>
                        <view class="small">{{ s.address }}</view>
                        <text class="small">{{ s.terminal }} {{ s.platform }}</text>
                      </view>
                    </view>
                  </template>
                  <view
                    v-if="
                      routeSummary || (phone && current.type === 'transport' && mapCanvas?.showScope)
                    "
                    class="spread"
                  >
                    <text class="small">{{ routeSummary }}</text>
                    <button
                      v-if="phone && current.type === 'transport' && mapCanvas?.showScope"
                      class="mini flat"
                      @tap="mapCanvas?.pickScope()"
                    >
                      <VoyageIcon name="map" :size="15" />
                      地图范围
                    </button>
                  </view>
                  <view v-if="current.description" class="notes">{{ current.description }}</view>
                  <view v-if="current.details.room_type" class="bold">
                    {{ current.details.carrier }} {{ current.details.service_number }}
                    {{ current.details.seat }} {{ current.details.room_type }}
                  </view>
                  <view v-if="current.details.booking_no" class="small">
                    预订号　{{ current.details.booking_no }}
                  </view>
                  <view v-if="selectedCost" class="spread">
                    <text>{{ selectedCost.category }}</text>
                    <text class="bold">{{ money(selectedCost.base_amount) }}</text>
                  </view>

                  <button
                    v-if="attachments.length"
                    class="outline"
                    @tap="switchSection('attachments', current.id)"
                  >
                    <VoyageIcon name="paperclip" />
                    {{ attachments.length }} 份附件
                  </button>
                </view>
                <view v-else-if="calendarDay && visible.length" class="day-overview">
                  <view class="small">
                    {{ visible.length }} 项安排
                    <text v-if="travelMinutes">· 接驳约 {{ travelMinutes }} 分钟</text>
                  </view>
                  <view v-for="(row, i) in overviewStops" :key="row.item.id">
                    <button class="route-end" @tap="pickItem(row.item.id)">
                      <text>{{ i + 1 }}</text>
                      <view class="grow break">{{ row.item.title || '未命名安排' }}</view>
                      <VoyageIcon name="chevron-right" :size="14" />
                    </button>
                    <button v-if="row.leg" class="overview-leg" @tap="pickLeg(row.leg)">
                      <VoyageIcon :name="modeIcons[row.leg.mode]" :size="14" />
                      {{ row.leg.description }}
                    </button>
                  </view>
                </view>
                <view v-else class="empty">在时间轴或地图上选择安排</view>
              </template>
              <view
                v-if="!viewedLeg && onward && nextStop"
                class="next-stop line"
                :class="onward.status"
              >
                <button class="grow" aria-label="选择前往下一站的交通方式" @tap="changeLeg(onward)">
                  <VoyageIcon :name="modeIcons[onward.mode]" />
                  <view class="grow">
                    <view class="truncate bold">下一站 · {{ nextStop.title || '新安排' }}</view>
                    <view class="small">{{ onward.description }}</view>
                  </view>
                  <VoyageIcon v-if="canEdit" name="chevron-down" :size="14" />
                </button>
                <button class="jump" aria-label="查看下一站详情" @tap="pickItem(nextStop.id)">
                  <VoyageIcon name="chevron-right" :size="17" />
                </button>
              </view>
            </view>
          </scroll-view>
          <view v-if="!phone && !editing && current && !viewedLeg && canEdit" class="detail-actions">
            <button class="tinted grow" :disabled="busy || uploading" @tap="start">
              <VoyageIcon name="pencil" :size="16" />
              编辑此安排
            </button>
          </view>
        </view>
      </view>
    </view>
    <DayMenu
      v-if="dayMenu"
      :anchor="dayMenu"
      :choices="dayChoices"
      :current="date"
      @select="openDay"
      @close="dayMenu = undefined"
    />
    <Modal
      v-if="addMenu"
      :title="
        addingInside
          ? '添加期间安排'
          : slotTime === undefined
            ? '添加安排'
            : clock(slotTime) + ' 添加安排'
      "
      @close="addMenu = false"
    >
      <view class="cols">
        <button
          v-for="k in addingInside
            ? ['activity', 'meal', 'transport']
            : ['activity', 'meal', 'transport', 'lodging']"
          :key="k"
          class="tinted"
          @tap="addOne(k)"
        >
          <VoyageIcon :name="typeIcon[k]" />
          {{ labels[k] }}
        </button>
      </view>
    </Modal>
    <Modal v-if="trip && showReferences" title="参考图片" @close="showReferences = false">
      <view v-if="trip.reference_images?.length" class="flex-col">
        <ItemPhotos
          :photos="trip.reference_images"
          title="参考图片"
          :can-edit="canEdit"
          :is-owner="trip.role === 'owner'"
          :busy="busy"
        />
        <view class="small">这些图片仅供参考。实际安排以旅行总览为准。</view>
      </view>
      <view v-else class="empty">没有参考图片</view>
    </Modal>
    <Assistant
      ref="assistant"
      v-if="trip"
      :trip="trip"
      :editing="editing || frozen"
      @refresh="reload()"
    />
  </view>
</template>
<style scoped lang="scss">
.trip-shell {
  --trip-bottom: 0px;
  --trip-top: calc(var(--nav) + 1px + var(--status-bar-height, 0px));
  /* #ifdef MP-WEIXIN */
  --trip-top: calc(var(--nav) + 40px + var(--status-bar-height, 0px));
  /* #endif */
}
.trip-header {
  position: sticky;
  top: 0;
  z-index: 80;
}
.resources {
  padding: 26px 0 110px;
}
.panels {
  --edge: 18px;
  --timeline: clamp(314px, 25.5vw, 400px);
  --details: clamp(310px, 24vw, 384px);
  --west: calc(var(--edge) + var(--timeline));
  --east: calc(var(--edge) + var(--details));
  position: relative;
  isolation: isolate;
  height: calc(100vh - var(--trip-top));
  min-height: 520px;
  overflow: hidden;
}
.toggle {
  display: none;
}
.next-stop button {
  height: auto;
  text-align: left;
  min-width: 0;
  padding: 0;
  gap: 9px;
  color: inherit;
}
.next-stop .jump {
  border-left: 1px solid #23493922;
  width: 30px;
  border-radius: 0;
  height: 34px;
  padding-left: 6px;
}
.next-stop {
  margin-top: 16px;
  background: #ffffffb8;
  border-radius: 15px;
  text-align: left;
  height: auto;
  padding: 12px 13px;
}
.next-stop.tight {
  background: #fff0dc;
  color: #a54709;
}
.saving .panels {
  pointer-events: none;
  opacity: 0.72;
}
.panel {
  height: 100%;
  overflow: hidden;
  min-width: 0;
  min-height: 0;
  position: relative;
  padding: 0;
}
.timeline {
  display: flex;
  flex-direction: column;
}
.panel-head {
  padding: 14px 14px 10px 19px;
  gap: 5px;
}
.panel-head .icon-btn {
  width: 31px;
  height: 34px;
}
.dayselect {
  font-size: 16px;
  padding: 0;
  gap: 6px;
  height: 36px;
  font-weight: 650;
}
.strip {
  white-space: nowrap;
  padding: 0 16px 14px;
  border-bottom: 1px solid var(--line);
}
.strip button {
  height: 33px;
  font-size: 13px;
  padding: 0 11px;
  margin-right: 4px;
  border-radius: 10px;
}
.strip button.active {
  background: var(--teal);
  color: white;
}
.section {
  padding: 14px 18px 9px;
}
.body {
  height: 0;
  padding-bottom: 14px;
}
.timeline-item {
  margin: 2px 10px;
  padding: 12px 8px;
  min-height: 81px;
  border-radius: 13px;
  position: relative;
  border: 1px solid transparent;
}
.timeline-item:before {
  content: '';
  position: absolute;
  top: 50%;
  left: 76px;
  border-left: 1px dashed #cddad1;
  height: calc(100% + 14px);
}
.body > view:last-child .timeline-item:before {
  display: none;
}
.picked {
  background: #eff7f2;
  border-color: #c6e1d2;
}
.time {
  text-align: center;
  font-size: 13px;
  font-weight: 600;
  width: 40px;
  flex-shrink: 0;
  font-variant-numeric: tabular-nums;
}
.time .small {
  font-size: 11px;
  font-weight: 400;
}
.type-dot {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 35px;
  height: 35px;
  border-radius: 13px;
  flex-shrink: 0;
  position: relative;
}
.lodging {
  background: #f0e8fb;
  color: #7a4a9e;
}
.transport {
  background: #dcecf7;
  color: #306b93;
}
.meal {
  background: #fae8dc;
  color: #ac522b;
}
.activity {
  background: #f7ebc8;
  color: #896110;
}
.break {
  overflow-wrap: anywhere;
}
.timeline-item .bold {
  font-size: 14px;
}
.map-area {
  isolation: isolate;
  position: relative;
  border-radius: 16px;
  background: #e1ebe4;
}
.detail {
  display: flex;
  flex-direction: column;
}
.detail-scroll {
  flex: 1;
  min-height: 0;
  height: 0;
}
.detail-in {
  padding: 22px 20px 16px;
}
.editing .detail-in {
  padding-bottom: 85px;
}
.detail-actions {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 14px 16px;
  border-top: 1px solid var(--line);
}
.detail-actions button {
  padding: 0 6px;
}
.schedule {
  row-gap: 4px;
}
.stop {
  align-items: flex-start;
}
.fact {
  padding-top: 16px;
  gap: 12px;
  font-size: 14px;
  overflow-wrap: anywhere;
}
.add-photo {
  padding: 0 4px;
  height: 30px;
  gap: 5px;
}
.notes {
  white-space: pre-line;
  line-height: 1.8;
  color: #52645d;
}
.add-more {
  width: 100%;
  margin: 15px 0;
}
@media (min-width: 921px) {
  .panels.hide-left {
    --west: 0px;
  }
  .panels.hide-right {
    --east: 0px;
  }
  .hide-left .timeline,
  .hide-right .detail {
    display: none;
  }
  .panel.map-area {
    position: absolute;
    inset: 0;
    border-radius: 0;
  }
  .panel.block,
  .toggle {
    border: 1px solid rgba(255, 255, 255, 0.94);
    background: linear-gradient(
      145deg,
      rgba(255, 255, 255, 0.82),
      rgba(249, 254, 253, 0.61) 52%,
      rgba(248, 254, 255, 0.72)
    );
    backdrop-filter: blur(23px) saturate(145%);
    -webkit-backdrop-filter: blur(23px) saturate(145%);
    box-shadow:
      inset 1px 1px 1px #ffffffdb,
      inset -1px -1px 2px #ffffffab,
      0 8px 32px #22454921,
      0 1px 4px #26494319;
    border-radius: 28px;
  }
  .panel.block {
    position: absolute;
    z-index: 6;
    top: var(--edge);
    bottom: 22px;
    height: auto;
  }
  .timeline {
    left: var(--edge);
    width: var(--timeline);
  }
  .panel.detail {
    bottom: 84px;
    right: var(--edge);
    width: var(--details);
  }
  .toggle {
    display: flex;
    height: 38px;
    width: 28px;
    position: absolute;
    z-index: 7;
    top: calc(50% - 19px);
    color: #1c554a;
    padding: 0;
  }
  .left-toggle {
    left: calc(var(--west) + 6px);
  }
  .right-toggle {
    right: calc(var(--east) + 6px);
  }
  .detail-actions button,
  .strip button {
    border-radius: 22px;
  }
  .detail-actions .tinted {
    background: #ffffffba;
  }
  .panel-head {
    padding: 17px 18px 11px;
  }
  .dayselect {
    font-size: 18px;
  }
  .panel-head .icon-btn {
    background: #ffffffad;
    height: 31px;
  }
  .strip {
    padding-bottom: 12px;
  }
}
@media (min-width: 921px) and (max-width: 1149px) {
  .panels {
    --edge: 10px;
    --timeline: 304px;
    --details: 290px;
  }
}
@media (max-width: 1200px) {
  .detail-in {
    padding: 16px 14px;
  }
}
.day-overview {
  margin-top: 12px;
}
.route-end,
.overview-leg {
  width: 100%;
  justify-content: flex-start;
  height: auto;
  min-height: 44px;
  padding: 9px 0;
  text-align: left;
  white-space: normal;
  gap: 10px;
  font-size: 14px;
  background: transparent;
}
.route-end > text {
  border-radius: 50%;
  background: var(--teal);
  color: white;
  width: 25px;
  line-height: 25px;
  text-align: center;
  font-size: 12px;
}
.overview-leg,
.leg-mode {
  color: var(--teal);
  font-size: 13px;
  padding: 8px 12px;
  background: #eef6f2;
  border-radius: 10px;
}
.overview-leg {
  width: auto;
  margin-left: 12px;
  min-height: 32px;
}
.add-child {
  padding: 0 3px;
  height: 30px;
}
.nested {
  width: 100%;
  justify-content: flex-start;
  text-align: left;
  padding: 0 10px;
  color: var(--teal);
  background: #ecf6f1;
  font-size: 13px;
}
.nested-list button {
  margin-top: 5px;
}
@media (max-width: 920px) {
  .trip-shell {
    --trip-bottom: calc(62px + env(safe-area-inset-bottom, 0px));
  }
  .resources {
    padding: 16px 0 calc(var(--trip-bottom) + 18px);
  }
  .desktop,
  .panels:not(.show-detail) .detail,
  .show-detail .timeline {
    display: none !important;
  }
  .workspace {
    padding-bottom: var(--trip-bottom);
  }
  .panels {
    display: flex;
    flex-direction: column;
    height: calc(100vh - var(--trip-top) - var(--trip-bottom));
    height: calc(100dvh - var(--trip-top) - var(--trip-bottom));
    min-height: 420px;
    background: white;
  }
  .panel.block {
    flex: none;
    height: auto;
    border: 0;
    border-radius: 0;
    padding: 0;
  }
  .map-area {
    order: -2;
    flex: 1;
    min-height: 156px;
    height: auto;
    border-radius: 0 0 18px 18px;
  }
  .sheet-head {
    order: -1;
    flex: none;
    touch-action: none;
    background: white;
  }
  .grip {
    display: flex;
    width: 100%;
    height: 16px;
    padding: 0;
  }
  .grip view {
    height: 4px;
    width: 36px;
    border-radius: 5px;
    background: #c2d0ca;
  }
  .day-row {
    display: flex;
    align-items: center;
    padding: 0 14px 5px 16px;
    gap: 11px;
  }
  .day-picker {
    height: 40px;
    padding: 0;
    font-size: 17px;
    font-weight: 680;
    letter-spacing: -0.2px;
    gap: 5px;
  }
  .day-date {
    font-weight: 500;
    font-size: 13px;
    color: var(--teal);
    margin-left: 2px;
  }
  .day-meta {
    font-size: 12px;
    color: var(--soft);
  }
  .sheet-action {
    width: 38px;
    height: 38px;
    padding: 0;
    border-radius: 22px;
    background: #eff4f1;
    color: var(--teal);
  }
  .add-event {
    width: auto;
    padding: 0 13px 0 9px;
    gap: 3px;
    font-size: 13px;
    background: var(--light);
  }
  .body {
    height: 28vh;
    flex: none;
  }
  .panel.detail {
    height: min(49vh, 440px, max(160px, 100dvh - var(--trip-top) - var(--trip-bottom) - 312px));
    flex-shrink: 1;
  }
  .editing .detail {
    height: 60vh;
  }
  .detail-in,
  .editing .detail-in {
    padding: 4px 17px 14px;
  }
  .fact {
    padding-top: 0;
    gap: 10px;
  }
  .fact .heading {
    font-size: 20px;
  }
  .next-stop {
    background: #eef5f1;
  }
}
@media (max-width: 375px) {
  .day-row {
    gap: 8px;
    padding-left: 12px;
    padding-right: 12px;
  }
  .day-picker {
    font-size: 15px;
    gap: 3px;
  }
  .add-event {
    width: 38px;
    padding: 0;
  }
  .add-event text {
    display: none;
  }
}

/* #ifdef H5 */
@media (min-width: 921px) {
  .resources {
    padding-top: 24px;
  }
  .dayselect {
    letter-spacing: -0.02em;
  }
  .dayselect:hover {
    background: transparent;
    color: var(--teal);
  }
  .panel-head .icon-btn {
    box-shadow: 0 1px 3px #1729220a;
  }
  .panel-head .icon-btn:hover {
    background: white;
  }
  .strip button {
    font-variant-numeric: tabular-nums;
  }
  .strip button.active {
    box-shadow: 0 2px 4px #0b483617;
  }
  .next-stop,
  .nested {
    border-radius: 16px;
  }
  .detail-actions .tinted {
    box-shadow: 0 1px 4px #102e2409;
  }
}
/* #endif */
</style>
