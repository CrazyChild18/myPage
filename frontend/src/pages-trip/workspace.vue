<script setup lang="ts">
import { ref, computed, provide, nextTick } from 'vue'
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
  add(k)
}
function shift(n: number) {
  move(active.value, visible.value.findIndex((i) => i.id === active.value) + n)
}
const timeText = (s: string) => s || '待定'
function editSelected() {
  start()
  tab.value = current.value ? 'detail' : 'timeline'
}
function addFirst() {
  if (!editing.value) start()
  addMenu.value = true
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
        <view v-if="trip" class="grow">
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
      </view>
      <view class="panels" :class="'show-' + tab">
        <view class="block timeline panel">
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
          <view class="spread section">
            <text class="bold">
              {{ date === 'later' ? '灵感' : date ? '当天安排' : '行程概览' }} · {{ visible.length }}
            </text>
            <button class="flat mini" v-if="editing" @tap="addMenu = true">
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
              <view v-if="!date && (i === 0 || item.date !== visible[i - 1].date)" class="small section">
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
        </view>
        <view class="panel map-area">
          <MapCanvas :trip="trip" :items="visible" :active="active" :day="date" @select="choose" />
          <view v-if="current" class="placard">
            <view class="row click" @tap="tab = 'detail'">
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
                  v-if="current"
                  :key="current.id"
                  :item="current"
                  :trip="trip"
                  @move="shift"
                  @reschedule="reschedule"
                  @remove="remove"
                />
                <view v-else class="empty">选择时间轴上的安排，或添加一项。</view>
                <button class="outline add-more" @tap="addMenu = true">
                  <VoyageIcon name="plus" />
                  添加安排
                </button>
              </template>
              <template v-else>
                <view class="spread">
                  <text class="subhead">安排详情</text>
                  <text class="small">{{ title }}</text>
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
    <Modal v-if="addMenu" title="添加安排" @close="addMenu = false">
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
      :docked="!!current && !editing"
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
  padding: 16px;
  display: grid;
  grid-template-columns: minmax(295px, 25%) 1fr minmax(318px, 26%);
  gap: 15px;
  height: calc(100vh - var(--nav) - 56px);
  min-height: 565px;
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
@media (max-width: 1100px) {
  .panels {
    padding: 10px;
    gap: 10px;
    grid-template-columns: 270px 1fr 300px;
  }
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
