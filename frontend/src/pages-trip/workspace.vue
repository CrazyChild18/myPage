<script setup lang="ts">
import { ref, computed, provide, nextTick } from 'vue'
import DayCalendar from '@/components/DayCalendar.vue'
import { clock, modeNames, modeIcons, modes, type Leg } from '@/stores/calendar'
import { useLegs } from '@/stores/legs'
import { writerKey } from '@/stores/trip'
import { useFileUpload } from '@/utils/files'
import ItemPhotos from '@/components/ItemPhotos.vue'
import RoutePlayer from '@/components/RoutePlayer.vue'
import dayjs from 'dayjs'
import { useItinerary } from '@/stores/itinerary'
import { open, labels, itemIcon, itemType, typeIcon, money, toast, confirm } from '@/utils/ui'
import { formatDateRange } from '@/utils/format'
import VoyageIcon from '@/components/VoyageIcon.vue'
import Topbar from '@/components/Topbar.vue'
import Assistant from '@/components/Assistant.vue'
import MapCanvas from '@/components/MapCanvas.vue'
import Editor from '@/components/Editor.vue'
import Modal from '@/components/Modal.vue'
const {
  trip,
  slug,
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
  dirty,
  choose,
  selectDay,
  start,
  cancel,
  save,
  leave,
  add,
  remove,
  move,
  reschedule,
  reconcile,
  write,
} = useItinerary()
const calendarDay = computed(() => !!date.value && date.value !== 'later')
const canPlay = computed(
  () =>
    calendarDay.value &&
    visible.value.filter(
      (i) =>
        i.status !== 'cancelled' &&
        i.stops.some((s) => s.lat != null && s.lng != null && (s.lat || s.lng)),
    ).length >= 2,
)
const leftClosed = ref(false),
  rightClosed = ref(false)
const slotTime = ref<number>()
const { legs, lines, refreshLegs } = useLegs(trip, visible, date)
const onward = computed(() => legs.value.find((l) => l.from === active.value))
const selectedIndex = computed(() => visible.value.findIndex((i) => i.id === active.value) + 1)
const nextStop = computed(() => visible.value.find((i) => i.id === onward.value?.to))
function changeLeg(l: Leg) {
  const to = visible.value.find((i) => i.id === l.to)
  if (!canEdit.value || saving.value || uploading.value || busy.value) {
    toast(l.label + ' · ' + l.note)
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
  rightClosed.value = false
  choose(id, true)
}
function fromMap(id: string) {
  rightClosed.value = false
  choose(id)
}
function createAt(at?: number) {
  if (!canEdit.value || saving.value || uploading.value || busy.value) return
  slotTime.value = at
  addMenu.value = true
}
provide(writerKey, write)
const gallery = ref<InstanceType<typeof ItemPhotos>>()
const { selectFile, uploading } = useFileUpload(async (file) => {
  await reload()
  await nextTick()
  if (file.owner_id === active.value) gallery.value?.showPhoto(file.id)
})
function addPhoto() {
  if (trip.value && current.value && !editing.value && canEdit.value && !busy.value && !offline.value)
    selectFile(trip.value, { type: 'itinerary_item', id: current.value.id }, 'photo')
}
const assistant = ref<InstanceType<typeof Assistant>>()
const menu = ref(false),
  drag = ref(''),
  addMenu = ref(false)
const tabs = ['timeline', 'map', 'detail']
const dateLabel = (d: string) => (d ? dayjs(d).format('M月D日') : '日期待定')
const dayIndex = computed(() => days.value.indexOf(date.value) + 1)
const hasLater = computed(() => editing.value || items.value.some((i) => i.status === 'unscheduled'))
const overlap = computed(() =>
  !editing.value && current.value?.overlaps_with
    ? items.value.find((t) => t.id === current.value?.overlaps_with)
    : undefined,
)
function jumpTo(item: { id: string; date: string }) {
  selectDay(item.date)
  choose(item.id, true)
}
const selectedCost = computed(() =>
  trip.value?.expenses.expenses.find((x) => x.item_id === active.value),
)
const attachments = computed(
  () =>
    trip.value?.attachments.filter(
      (x) => x.owner_type === 'itinerary_item' && x.owner_id === active.value,
    ) || [],
)
const title = computed(() =>
  date.value === 'later'
    ? '灵感待排'
    : date.value
      ? '第 ' + dayIndex.value + ' 天 · ' + dateLabel(date.value)
      : '全部行程',
)
const dayOptions = computed(() => [
  '全部日期',
  ...days.value.map((d, i) => '第 ' + (i + 1) + ' 天 · ' + dateLabel(d)),
  ...(hasLater.value ? ['待安排'] : []),
])
function selected(i: number) {
  selectDay(i === 0 ? '' : days.value[i - 1] || 'later')
}
function goto(page: string, extra = '') {
  menu.value = false
  open(page, slug.value, extra)
}
async function routes() {
  menu.value = false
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
  if (!editing.value) start()
  rightClosed.value = false
  add(k, slotTime.value)
  slotTime.value = undefined
}
function shift(n: number) {
  move(active.value, visible.value.findIndex((i) => i.id === active.value) + n)
}
const timeText = (s: string) => s || '待定'
function editSelected() {
  rightClosed.value = false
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
  <view>
    <Topbar compact :editing="editing" @leave="leave" @ask="assistant?.show()">
      <view class="row">
        <button class="icon-btn" aria-label="返回我的行程" @tap="leave">
          <VoyageIcon name="arrow-left" :size="20" />
        </button>
        <view v-if="trip" class="grow trip-title">
          <view class="subhead truncate">{{ trip.title }}</view>
          <view class="small truncate">
            {{ formatDateRange(trip.start_date, trip.end_date) }} · {{ trip.day_count }} 天
          </view>
        </view>
        <view v-if="trip" class="row">
          <template v-if="editing">
            <text class="small desktop">{{ pending.length }} 项变更</text>
            <button class="outline desktop" :disabled="saving" @tap="cancel">取消</button>
            <button class="primary desktop" :disabled="!dirty || saving || conflict" @tap="save">
              {{ saving ? '保存中…' : '保存行程' }}
            </button>
          </template>
          <template v-else>
            <button class="desktop members" @tap="goto('settings')">
              <view class="avatars">
                <view
                  v-for="m in trip.members.slice(0, 4)"
                  :key="m.id"
                  class="avatar"
                  :style="{ background: m.avatar_color }"
                >
                  {{ m.name.slice(-1) }}
                </view>
              </view>
              <text>{{ trip.travelers }} 人</text>
            </button>
            <button
              v-if="canEdit"
              class="primary edit"
              :disabled="busy || uploading"
              @tap="editSelected"
            >
              <VoyageIcon name="pencil" :size="16" />
              编辑
            </button>
            <button class="icon-btn" aria-label="更多操作" @tap="menu = true">
              <VoyageIcon name="ellipsis" :size="22" />
            </button>
          </template>
        </view>
      </view>
    </Topbar>
    <view v-if="error" class="error spread">
      {{ error }}
      <button v-if="conflict" :disabled="saving" class="mini outline" @tap="reconcile">对比更新</button>
      <button v-else-if="!editing" class="mini outline" @tap="reload()">重试</button>
    </view>
    <view v-if="trip" class="workspace" :class="{ editing, saving }">
      <view class="spread navigation">
        <view class="row links">
          <button class="here">
            <VoyageIcon name="route" />
            行程规划
          </button>
          <button
            v-for="(name, i) in ['费用', '清单', '附件']"
            :key="i"
            :disabled="editing"
            @tap="goto('details', '&tab=' + i)"
          >
            <VoyageIcon :name="['wallet', 'list-checks', 'paperclip'][i]" :size="17" />
            {{ name }}
          </button>
        </view>
        <button class="desktop flat" :disabled="editing" @tap="goto('details')">
          总费用 {{ money(trip.total) }}
          <VoyageIcon name="chevron-right" :size="15" />
        </button>
      </view>
      <view class="mobile segments switch">
        <button
          v-for="(name, i) in ['时间轴', '地图', editing ? '编辑' : '安排']"
          :key="i"
          :class="{ chosen: tab === tabs[i] }"
          @tap="tab = tabs[i]"
        >
          {{ name }}
        </button>
        <button class="ask-inline" aria-label="打开旅行助手" @tap="assistant?.show()">
          <VoyageIcon name="sparkles" :size="18" />
        </button>
      </view>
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
        <view class="block timeline panel" :class="{ daily: calendarDay }">
          <view class="spread panel-head">
            <picker
              :range="dayOptions"
              :value="dayIndex"
              @change="selected(Number($event.detail.value))"
            >
              <button class="dayselect">
                {{ title }}
                <VoyageIcon name="chevron-down" :size="16" />
              </button>
            </picker>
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
          <scroll-view scroll-x class="strip" :scroll-into-view="dayIndex ? 'day-' + dayIndex : ''">
            <button :class="{ active: !date }" @tap="selectDay('')">全部</button>
            <button
              v-for="(d, i) in days"
              :id="'day-' + (i + 1)"
              :key="d"
              :class="{ active: d === date }"
              @tap="selectDay(d)"
            >
              D{{ i + 1 }}
            </button>
            <button v-if="hasLater" :class="{ active: date === 'later' }" @tap="selectDay('later')">
              待排
            </button>
          </scroll-view>
          <DayCalendar
            v-if="calendarDay"
            :day="date"
            :items="visible"
            :active="active"
            :zone="trip.timezone"
            :editing="editing"
            :can-edit="canEdit"
            :shown="!leftClosed"
            :tab="tab"
            :legs="legs"
            @pick="pickItem"
            @adjust="adjust"
            @leg="changeLeg"
            @add="createAt"
          />
          <template v-else>
            <view class="spread section">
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
                  @keydown.enter="choose(item.id, true)"
                  @tap="choose(item.id, true)"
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
                  <VoyageIcon
                    v-if="!editing && item.overlaps_with"
                    name="triangle-alert"
                    color="#b65736"
                    :size="16"
                  />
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
            :trip="trip"
            :items="visible"
            :active="active"
            :day="date"
            :connections="lines"
            @select="fromMap"
          />
          <view v-if="current" class="placard" :class="{ inactive: editing || !canPlay }">
            <view class="row click placard-title" @tap="pickItem(current.id)">
              <view :class="['type-dot', itemType(current)]">
                <VoyageIcon :name="itemIcon(current)" />
              </view>
              <view class="grow">
                <view class="bold truncate">{{ current.title || '新安排' }}</view>
                <view class="small truncate">
                  {{ current.time }} ·
                  {{ current.stops[0]?.address || current.stops[0]?.name || '地点待补充' }}
                </view>
              </view>
              <VoyageIcon name="chevron-right" />
            </view>
            <RoutePlayer
              v-if="!editing && date && date !== 'later'"
              :key="date"
              :items="visible"
              :active="active"
              :tab="tab"
              @select="choose"
            />
          </view>
        </view>
        <view class="block panel detail">
          <scroll-view :key="active" scroll-y class="detail-scroll">
            <view class="detail-in">
              <view v-if="conflict" class="error">
                其他设备已更新，请保留需要的内容后取消草稿并刷新。
              </view>
              <template v-if="editing">
                <Editor
                  :timed="calendarDay"
                  v-if="current"
                  :key="current.id"
                  :item="current"
                  :trip="trip"
                  @move="shift"
                  @reschedule="reschedule"
                  @remove="remove"
                />
                <view v-else class="empty">选择时间轴上的安排，或添加一项。</view>
                <button class="outline add-more" @tap="createAt()">
                  <VoyageIcon name="plus" />
                  添加安排
                </button>
              </template>
              <template v-else>
                <view class="spread">
                  <text class="subhead">安排详情</text>
                  <text class="small">
                    {{ title
                    }}{{ calendarDay && current ? ' · ' + selectedIndex + '/' + visible.length : '' }}
                  </text>
                </view>
                <view v-if="current" class="flex-col fact">
                  <view class="row">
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
                  <view class="heading break">{{ current.title }}</view>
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
                  <view class="spread wrap schedule">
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
                  <button v-if="overlap" class="overlap" @tap="jumpTo(overlap)">
                    <VoyageIcon name="triangle-alert" :size="16" />
                    <text class="truncate">与「{{ overlap.title }}」时间重叠</text>
                    <VoyageIcon name="chevron-right" :size="15" />
                  </button>
                  <view class="divider" />
                  <view v-for="(s, n) in current.stops" :key="n" class="row stop">
                    <VoyageIcon name="map-pin" color="#28705b" />
                    <view class="grow">
                      <view class="bold">{{ s.name || s.city || '待补充地点' }}</view>
                      <view class="small">{{ s.address }}</view>
                      <text class="small">{{ s.terminal }} {{ s.platform }}</text>
                    </view>
                  </view>
                  <view v-for="(r, n) in current.routes" :key="n" class="note">
                    {{ r.approximate ? '估算直线距离' : '路线距离' }}
                    {{ (r.distance_m / 1000).toFixed(1) }} 公里
                    {{ r.duration_s ? ' · ' + Math.round(r.duration_s / 60) + ' 分钟' : '' }}
                  </view>
                  <view v-if="current.description" class="notes">{{ current.description }}</view>
                  <view v-if="current.details.service_number || current.details.room_type" class="bold">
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
                    @tap="goto('details', '&tab=2&owner=' + current.id)"
                  >
                    <VoyageIcon name="paperclip" />
                    {{ attachments.length }} 份附件
                  </button>
                </view>
                <view v-else class="empty">在时间轴或地图上选择安排</view>
              </template>
              <view v-if="onward && nextStop" class="next-stop line" :class="onward.status">
                <button class="grow" aria-label="选择前往下一站的交通方式" @tap="changeLeg(onward)">
                  <VoyageIcon :name="modeIcons[onward.mode]" />
                  <view class="grow">
                    <view class="truncate bold">下一站 · {{ nextStop.title || '新安排' }}</view>
                    <view class="small">{{ onward.label }} · {{ onward.note }}</view>
                  </view>
                  <VoyageIcon v-if="canEdit" name="chevron-down" :size="14" />
                </button>
                <button class="jump" aria-label="查看下一站详情" @tap="pickItem(nextStop.id)">
                  <VoyageIcon name="chevron-right" :size="17" />
                </button>
              </view>
            </view>
          </scroll-view>
          <view v-if="!editing && current" class="detail-actions" :class="{ 'read-only': !canEdit }">
            <button v-if="canEdit" class="tinted grow" :disabled="busy || uploading" @tap="start">
              <VoyageIcon name="pencil" :size="16" />
              编辑此安排
            </button>
            <button class="primary desktop grow" aria-label="打开旅行助手" @tap="assistant?.show()">
              <VoyageIcon name="sparkles" :size="18" />
              旅行助手
            </button>
          </view>
        </view>
      </view>
      <view class="mobile editor-footer" v-if="editing">
        <button class="outline" :disabled="saving" @tap="cancel">取消</button>
        <button class="primary grow" :disabled="!dirty || saving || conflict" @tap="save">
          {{ saving ? '正在保存…' : '保存行程 · ' + pending.length }}
        </button>
      </view>
    </view>
    <Modal v-if="menu" title="行程选项" @close="menu = false">
      <view class="flex-col">
        <button class="outline" @tap="goto('settings')">
          <VoyageIcon name="users" />
          成员与行程设置
        </button>
        <button class="outline" @tap="goto('new')">
          <VoyageIcon name="copy" />
          复制行程
        </button>
        <button class="outline" @tap="goto('pdf')">
          <VoyageIcon name="file-down" />
          完整行程 PDF
        </button>
        <button v-if="canEdit" class="outline" @tap="routes">
          <VoyageIcon name="route" />
          重新计算交通路线
        </button>
      </view>
    </Modal>
    <Modal
      v-if="addMenu"
      :title="slotTime === undefined ? '添加安排' : clock(slotTime) + ' 添加安排'"
      @close="addMenu = false"
    >
      <view class="cols">
        <button
          v-for="k in ['activity', 'meal', 'transport', 'lodging']"
          :key="k"
          class="tinted"
          @tap="addOne(k)"
        >
          <VoyageIcon :name="typeIcon[k]" />
          {{ labels[k] }}
        </button>
      </view>
    </Modal>
    <Assistant
      v-if="trip"
      ref="assistant"
      :trip="trip"
      :docked="editing || (!!current && !rightClosed)"
      mobile-docked
      :editing="editing"
      @refresh="reload()"
    />
  </view>
</template>
<style scoped lang="scss">
.navigation {
  padding: 0 24px;
  background: white;
  border-bottom: 1px solid var(--line);
  height: 54px;
}
.links {
  height: 100%;
  gap: 12px;
}
.links button {
  height: 100%;
  border-radius: 0;
  color: var(--soft);
  padding: 0 12px;
}
.links .here {
  border-bottom: 3px solid var(--teal);
  color: var(--teal);
}
.panels {
  --edge: 18px;
  --timeline: clamp(314px, 25.5vw, 400px);
  --details: clamp(310px, 24vw, 384px);
  --west: calc(var(--edge) + var(--timeline));
  --east: calc(var(--edge) + var(--details));
  position: relative;
  isolation: isolate;
  height: calc(100vh - var(--nav) - 55px);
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
.next-stop.conflict {
  background: #fce8e5;
  color: #ae3131;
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
.placard {
  position: absolute;
  z-index: 5;
  bottom: 36px;
  left: 50%;
  transform: translateX(-50%);
  padding: 14px 17px;
  background: white;
  border-radius: 14px;
  width: calc(100% - 56px);
  max-width: 364px;
  box-shadow: 0 6px 30px #1728171f;
}
.overlap {
  color: #994323;
  background: #fff1e7;
  font-size: 13px;
  justify-content: flex-start;
  padding: 0 12px;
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
  .placard,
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
  .detail {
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
  .placard {
    left: calc((100% + var(--west) - var(--east)) / 2);
    bottom: 28px;
    width: calc(100% - var(--west) - var(--east) - 26px);
    max-width: 344px;
    padding: 10px 14px;
  }
  .placard-title {
    display: none;
  }
  .placard.inactive {
    display: none;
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
@media (min-width: 1150px) {
  .panels {
    height: calc(100vh - var(--nav) - 1px);
  }
  .navigation {
    position: absolute;
    top: calc((var(--nav) - 43px) / 2);
    height: 43px;
    left: 48%;
    transform: translateX(-50%);
    padding: 4px;
    background: #edf2ef;
    border: 0;
    border-radius: 24px;
  }
  .links {
    gap: 1px;
  }
  .links button {
    border-radius: 21px;
    font-size: 13px;
  }
  .links .here {
    background: white;
    box-shadow: 0 1px 4px #20493418;
    border: none;
  }
  .navigation > .flat,
  .members .avatars {
    display: none;
  }
  .trip-title {
    max-width: calc(48vw - 481px);
    margin-right: auto;
  }
  .members {
    padding: 0 4px;
  }
}
@media (min-width: 1150px) and (max-width: 1299px) {
  .trip-title {
    max-width: 230px;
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
  .members {
    display: none;
  }
}
@media (max-width: 920px) {
  .placard {
    bottom: 30px;
    width: calc(100% - 26px);
    padding: 11px 13px;
  }
  .editor-footer {
    display: flex;
  }
  .desktop {
    display: none !important;
  }
  .panels {
    display: block;
    height: auto;
    padding: 12px 14px 120px;
    min-height: 0;
  }
  .panel {
    height: auto;
  }
  .switch .ask-inline {
    flex: none;
    width: 42px;
    color: var(--teal);
  }
  .switch {
    display: flex;
    margin: 12px 14px 0;
  }
  .panels:not(.show-map) .map-area {
    position: absolute;
    visibility: hidden;
    left: 14px;
    right: 14px;
    top: 150px;
    pointer-events: none;
  }
  .panels:not(.show-detail) .detail,
  .panels:not(.show-timeline) .timeline {
    display: none;
  }
  .single-day.show-timeline {
    padding-bottom: 0;
  }
  .timeline.daily {
    height: calc(100vh - var(--nav) - 146px - env(safe-area-inset-bottom, 0px));
    min-height: 320px;
  }
  .editing .timeline.daily {
    height: calc(100vh - var(--nav) - 198px - env(safe-area-inset-bottom, 0px));
  }
  .body {
    height: auto;
    flex: none;
  }
  .map-area {
    height: calc(100vh - 280px);
    min-height: 340px;
  }
  .navigation {
    height: 49px;
    padding: 0 12px;
  }
  .links {
    justify-content: space-between;
    width: 100%;
    gap: 2px;
  }
  .links button {
    font-size: 13px;
    padding: 0 4px;
    gap: 4px;
  }
  .edit {
    padding: 0 11px;
    height: 37px;
  }
  .editor-footer {
    position: fixed;
    left: 0;
    bottom: 0;
    right: 0;
    gap: 12px;
    z-index: 20;
    background: white;
    border-top: 1px solid var(--line);
    padding: 12px 18px calc(12px + env(safe-area-inset-bottom));
  }
  .detail-scroll {
    height: auto;
    flex: none;
  }
  .detail-actions {
    border: 0;
    padding: 0 14px 18px;
  }
  .detail-actions.read-only {
    display: none;
  }
}
</style>
