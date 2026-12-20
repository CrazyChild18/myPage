<script setup lang="ts">
import TimeZone from '@/components/TimeZone.vue'
import DateField from '@/components/DateField.vue'
import { ref, computed, watch } from 'vue'
import { api, type Item, type TripDetail, type Stop } from '@/api/trips'
import { itemType, labels, typeIcon, message, confirm } from '@/utils/ui'
import VoyageIcon from './VoyageIcon.vue'
import MoneyInput from './MoneyInput.vue'
import { displayedStops } from '@/map/journey'
import { parentOptions } from '@/stores/calendar'
import dayjs from 'dayjs'
const props = defineProps<{ item: Item; items: Item[]; trip: TripDetail; timed?: boolean }>()
const choices = computed(() => parentOptions(props.item, props.items))
const parent = computed(() => props.items.find((i) => i.id === props.item.parent_item_id))
const options = computed(() => [
  '独立安排',
  ...choices.value.map((i) => i.time + ' – ' + i.end_time + ' ' + (i.title || '未命名活动')),
])
const choice = computed(() => choices.value.findIndex((i) => i.id === props.item.parent_item_id) + 1)
const children = computed(() => props.items.filter((i) => i.parent_item_id === props.item.id))
const hasChildren = computed(() => children.value.length > 0)
const review = computed(() =>
  children.value.filter((child) => !parentOptions(child, [props.item]).length),
)
function assign(index: number) {
  props.item.parent_item_id = choices.value[index - 1]?.id || null
}
const emit = defineEmits(['remove', 'move', 'reschedule', 'review'])
const modes = ['walk', 'car', 'flight', 'train', 'high_speed_rail', 'bus', 'subway', 'ferry', 'other']
const shownStops = computed(() => displayedStops(props.item))
const air = computed(() => props.item.details.mode === 'flight')
const rail = computed(() => ['train', 'high_speed_rail'].includes(props.item.details.mode || ''))
const names = computed(() => modes.map((v) => labels[v]))
const search = ref(-1),
  results = ref<Stop[]>([]),
  error = ref(''),
  loading = ref(false)
let generation = 0
watch(
  () => props.item.id,
  () => {
    generation++
    results.value = []
    error.value = ''
    search.value = -1
    loading.value = false
  },
)
// A day may span several cities. Don't bias a ticket destination towards the origin.
const localCity = computed(() => {
  if (props.item.type === 'transport' || props.trip.map_provider === 'google') return ''
  const cities = new Set(
    props.items
      .filter(
        (x) =>
          x.type !== 'transport' &&
          x.status !== 'cancelled' &&
          x.date <= props.item.date &&
          x.end_date >= props.item.date,
      )
      .flatMap((x) => x.stops.map((s) => s.city?.trim()).filter(Boolean)),
  )
  return cities.size === 1 ? [...cities][0] || '' : ''
})
async function lookup(i: number, nationwide = false) {
  const q = props.item.stops[i].name || (props.item.type === 'transport' ? '' : props.item.title)
  search.value = i
  error.value = ''
  results.value = []
  if (!q.trim()) {
    error.value = '请先填写地点'
    return
  }
  const id = ++generation
  loading.value = true
  try {
    const r = await api<any[]>(
      '/geocode/search?provider=' +
        props.trip.map_provider +
        '&q=' +
        encodeURIComponent(q) +
        (!nationwide && localCity.value ? '&city=' + encodeURIComponent(localCity.value) : ''),
    )
    if (id !== generation) return
    results.value = r.map((s) => ({ ...s, address: s.display_name }))
    if (!r.length) error.value = '没有找到地点，请换个关键词'
  } catch (e) {
    if (id === generation) error.value = message(e)
  } finally {
    if (id === generation) loading.value = false
  }
}
function setStop(i: number, s: Stop) {
  const original = props.item.stops[i]
  props.item.stops[i] = { ...original, ...s, role: original.role }
  search.value = -1
  if (!props.item.title) props.item.title = s.name
  if (props.item.type === 'transport') props.item.routes = []
}
function clearCoords(i: number) {
  const s = props.item.stops[i]
  s.lat = null
  s.lng = null
  s.provider = ''
  s.provider_place_id = ''
  props.item.routes = []
  generation++
  search.value = -1
  loading.value = false
}
function changeStops(i: number, remove = false) {
  generation++
  search.value = -1
  loading.value = false
  if (remove) props.item.stops.splice(i, 1)
  else
    props.item.stops.splice(i, 0, { name: '', address: '', ...(air.value ? { role: 'transfer' } : {}) })
  props.item.routes = []
}
function unschedule() {
  const item = props.item
  item.date = ''
  item.end_date = ''
  item.time = ''
  item.end_time = ''
  item.parent_item_id = null
  item.status = 'unscheduled'
  emit('reschedule')
}
function moveDate(v: string) {
  const item = props.item
  const offset = item.date ? dayjs(v).diff(dayjs(item.date), 'day') : 0
  if (item.expense?.spent_date === item.date) item.expense.spent_date = v
  item.end_date = item.end_date ? dayjs(item.end_date).add(offset, 'day').format('YYYY-MM-DD') : v
  item.date = v
  emit('reschedule')
}
function time(v: string) {
  const item = props.item
  const minutes = dayjs(item.end_date + 'T' + item.end_time).diff(
    dayjs(item.date + 'T' + item.time),
    'minute',
  )
  item.time = v
  emit('reschedule')
  if (minutes >= 0) {
    const end = dayjs(item.date + 'T' + v).add(minutes, 'minute')
    item.end_date = end.format('YYYY-MM-DD')
    item.end_time = end.format('HH:mm')
  }
}
async function remove() {
  if (
    await confirm(
      '移除安排',
      hasChildren.value
        ? '此项目和关联费用会移除，期间安排将保留并转为独立安排。'
        : '保存行程后，此项目和关联费用将一起移除。',
      '移除',
    )
  )
    emit('remove')
}
async function changeMode(i: number) {
  const item = props.item
  if (item.details.mode === modes[i]) return
  if (air.value && item.stops.some((s) => s.role === 'transfer')) {
    if (
      !(await confirm('更换交通方式？', '已添加的转机机场将从草稿中移除，起点和终点保留。', '更换')) ||
      props.item !== item
    )
      return
    item.stops = item.stops.filter((s) => s.role !== 'transfer')
  }
  generation++
  search.value = -1
  item.details.mode = modes[i]
  item.routes = []
}
function schedule() {
  props.item.status = 'planned'
  props.item.time = '09:00'
  props.item.end_time = '10:00'
  moveDate(props.trip.start_date)
}
</script>
<template>
  <view class="form">
    <view class="spread">
      <view class="row">
        <view :class="['avatar', itemType(item)]"><VoyageIcon :name="typeIcon[itemType(item)]" /></view>
        <text class="subhead">编辑{{ labels[itemType(item)] }}</text>
      </view>
      <view class="line">
        <button v-if="!timed" class="icon-btn" aria-label="上移" @tap="$emit('move', -1)">
          <VoyageIcon name="arrow-up" />
        </button>
        <button v-if="!timed" class="icon-btn" aria-label="下移" @tap="$emit('move', 1)">
          <VoyageIcon name="arrow-down" />
        </button>
      </view>
    </view>
    <view>
      <text class="label">名称</text>
      <input v-model="item.title" class="field" :maxlength="100" placeholder="输入安排名称" />
    </view>
    <view v-if="item.type === 'transport'" class="cols">
      <view>
        <text class="label">交通方式</text>
        <picker
          :value="modes.indexOf(item.details.mode || 'other')"
          :range="names"
          @change="changeMode(Number($event.detail.value))"
        >
          <view class="field spread">
            {{ labels[item.details.mode || 'other'] }}
            <VoyageIcon name="chevron-down" />
          </view>
        </picker>
      </view>
      <view>
        <text class="label">{{ air ? '航班号' : rail ? '车次' : '班次' }}</text>
        <input class="field" v-model="item.details.service_number" placeholder="选填" />
      </view>
    </view>
    <view v-if="item.status === 'unscheduled'" class="note">
      待安排
      <button class="mini flat" @tap="schedule">选定日期</button>
    </view>
    <template v-else>
      <view class="cols">
        <view>
          <text class="label">
            {{ item.type === 'lodging' ? '入住' : item.type === 'transport' ? '出发' : '开始' }}日期
          </text>
          <DateField
            :start="trip.start_date"
            :end="trip.end_date"
            :value="item.date"
            @change="moveDate($event)"
          >
            <view class="field">{{ item.date }}</view>
          </DateField>
        </view>
        <view>
          <text class="label">当地时间</text>
          <picker mode="time" :value="item.time" @change="time($event.detail.value)">
            <view class="field spread">
              {{ item.time }}
              <VoyageIcon name="clock-3" :size="15" />
            </view>
          </picker>
        </view>
        <view>
          <text class="label">
            {{ item.type === 'lodging' ? '退房' : item.type === 'transport' ? '抵达' : '结束' }}日期
          </text>
          <DateField
            :start="trip.start_date"
            :end="trip.end_date"
            :value="item.end_date"
            @change="item.end_date = $event"
          >
            <view class="field">{{ item.end_date }}</view>
          </DateField>
        </view>
        <view>
          <text class="label">当地时间</text>
          <picker mode="time" :value="item.end_time" @change="item.end_time = $event.detail.value">
            <view class="field spread">
              {{ item.end_time }}
              <VoyageIcon name="clock-3" :size="15" />
            </view>
          </picker>
        </view>
      </view>
      <view v-if="choices.length || item.parent_item_id">
        <text class="label">归属安排</text>
        <picker :range="options" :value="choice" @change="assign(Number($event.detail.value))">
          <view class="field spread">
            <text class="truncate">{{ parent?.title || options[choice] }}</text>
            <VoyageIcon name="chevron-down" :size="15" />
          </view>
        </picker>
        <view v-if="item.parent_item_id && !choice" class="review">
          请核对所属活动的时段，调整时间或解除归属。
          <button class="mini flat" @tap="assign(0)">解除归属，保留时间</button>
        </view>
        <view v-else-if="parent" class="small">时间独立保存，所属活动改期时不会跟着移动。</view>
      </view>
      <view v-if="review.length" class="review">
        请核对以下期间安排，时间保持不变
        <button
          v-for="child in review"
          :key="child.id"
          class="flat review-link"
          @tap="emit('review', child)"
        >
          <text class="truncate grow">{{ child.title || '未命名安排' }}</text>
          <text>{{ child.time }} – {{ child.end_time }}</text>
          <VoyageIcon name="chevron-right" :size="15" />
        </button>
      </view>
      <view v-else-if="hasChildren" class="small">
        改期只影响当前活动，{{ children.length }} 项期间安排保留原时间。
      </view>
      <button v-if="!hasChildren" class="flat mini" @tap="unschedule">
        <VoyageIcon name="bookmark" :size="15" />
        移到待安排
      </button>
      <view class="cols" v-if="item.type === 'transport'">
        <view>
          <text class="label">出发时区</text>
          <TimeZone v-model="item.timezone" />
        </view>
        <view>
          <text class="label">抵达时区</text>
          <TimeZone v-model="item.end_timezone" />
        </view>
      </view>
    </template>
    <view v-for="entry in shownStops" :key="entry.index">
      <view class="spread">
        <text class="label">
          {{
            item.type === 'transport'
              ? entry.index === 0
                ? '出发地'
                : entry.index === item.stops.length - 1
                  ? '到达地'
                  : '转机机场'
              : '地点'
          }}
          · {{ labels[trip.map_provider] }}
        </text>
        <button
          v-if="
            item.type === 'transport'
              ? entry.index > 0 && entry.index < item.stops.length - 1
              : entry.index > 0
          "
          class="mini danger"
          @tap="changeStops(entry.index, true)"
        >
          移除
        </button>
      </view>
      <view class="field row">
        <VoyageIcon name="map-pin" :size="16" :color="entry.stop.lat != null ? '#13795b' : '#a2ada8'" />
        <input
          v-model="entry.stop.name"
          @input="clearCoords(entry.index)"
          confirm-type="search"
          @confirm="lookup(entry.index)"
          placeholder="搜索地名或手动填写"
        />
        <button class="mini flat" @tap="lookup(entry.index)">搜索</button>
      </view>
      <view v-if="search === entry.index">
        <text v-if="loading || error" class="small">{{ loading ? '查询中…' : error }}</text>
        <view class="result click" v-for="(r, n) in results" :key="n" @tap="setStop(entry.index, r)">
          <view class="bold">{{ r.name }}</view>
          <view class="small">{{ r.city ? r.city + ' · ' : '' }}{{ r.address }}</view>
        </view>
        <button v-if="localCity && !loading" class="flat mini" @tap="lookup(entry.index, true)">
          不限城市搜索
        </button>
      </view>
      <input class="field address" v-model="entry.stop.address" placeholder="详细地址（选填）" />
      <view v-if="item.type === 'transport'" class="cols address">
        <input class="field" v-model="entry.stop.terminal" :placeholder="air ? '航站楼' : '候车区'" />
        <input class="field" v-model="entry.stop.platform" :placeholder="air ? '登机口' : '站台'" />
      </view>
    </view>
    <button
      v-if="(item.type === 'activity' || air) && item.stops.length < 32"
      class="mini tinted"
      @tap="changeStops(item.stops.length - (item.type === 'transport' ? 1 : 0))"
    >
      <VoyageIcon name="plus" :size="15" />
      添加{{ air ? '转机机场' : '地点' }}
    </button>
    <view v-if="item.type === 'lodging'" class="cols">
      <view>
        <text class="label">房型</text>
        <input class="field" v-model="item.details.room_type" />
      </view>
      <view>
        <text class="label">入住人数</text>
        <input class="field" type="number" v-model="item.details.guests" />
      </view>
    </view>
    <view v-if="item.type === 'transport'" class="cols">
      <view>
        <text class="label">承运人</text>
        <input class="field" v-model="item.details.carrier" />
      </view>
      <view>
        <text class="label">座位</text>
        <input class="field" v-model="item.details.seat" />
      </view>
    </view>
    <view v-if="item.type === 'transport' && (rail || air)" class="cols">
      <view>
        <text class="label">{{ air ? '舱位' : '席别' }}</text>
        <input
          class="field"
          v-model="item.details.travel_class"
          :maxlength="80"
          :placeholder="air ? '经济舱' : '二等座'"
        />
      </view>
      <view v-if="air">
        <text class="label">行李额度</text>
        <input
          class="field"
          v-model="item.details.baggage"
          :maxlength="80"
          placeholder="如 托运 20 kg"
        />
      </view>
      <template v-else>
        <view>
          <text class="label">车厢</text>
          <input class="field" v-model="item.details.carriage" :maxlength="80" placeholder="如 06" />
        </view>
        <view>
          <text class="label">检票口</text>
          <input
            class="field"
            v-model="item.details.check_in_gate"
            :maxlength="80"
            placeholder="如 3B"
          />
        </view>
      </template>
    </view>
    <view>
      <text class="label">预订号</text>
      <input v-model="item.details.booking_no" class="field" placeholder="选填" />
    </view>
    <view>
      <text class="label">备注</text>
      <textarea
        class="field"
        v-model="item.description"
        :maxlength="2000"
        placeholder="营业时间、交通提示或其他信息"
      />
    </view>
    <view class="divider" />
    <MoneyInput
      v-if="item.expense"
      :expense="item.expense"
      :categories="trip.expenses.categories"
      optional
    />
    <button class="danger" @tap="remove">
      <VoyageIcon name="trash-2" :size="17" />
      移除安排
    </button>
  </view>
</template>
<style scoped>
.review {
  background: #fff3df;
  border-radius: 12px;
  color: #824417;
  padding: 10px 12px 4px;
  font-size: 13px;
}
.review button {
  color: inherit;
  padding: 0;
  font-size: 13px;
}
.review-link {
  width: 100%;
  text-align: left;
  gap: 6px;
}
.result {
  padding: 10px 6px;
  border-bottom: 1px solid var(--line);
}
.address {
  margin-top: 7px;
}
.field {
  padding: 0 9px;
  font-size: 13px;
}
</style>
