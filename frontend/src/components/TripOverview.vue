<script setup lang="ts">
import { computed, getCurrentInstance, nextTick, onMounted, ref, watch } from 'vue'
import dayjs from 'dayjs'
import type { Item } from '@/api/trips'
import { agendaTime, modeIcons, type Leg } from '@/stores/calendar'
import { itemIcon, itemType } from '@/utils/ui'
import VoyageIcon from './VoyageIcon.vue'

const props = defineProps<{
  agenda: { day: string; entries: Item[]; legs: Leg[] }[]
  shown: boolean
  count: number
  width: number
}>()
const emit = defineEmits<{ (e: 'open', day: string, id?: string, to?: string): void }>()
const phone = computed(() => props.width <= 920)
const compact = ref(false)
const current = ref(0)
const target = ref('')
const owner = getCurrentInstance()?.proxy

function subtitle(item: Item) {
  const { stops, title } = item
  if (item.type === 'transport') {
    const end = stops[stops.length - 1]
    const route = stops.length > 1 ? [stops[0].name, end.name].filter(Boolean).join(' → ') : ''
    return [item.details.service_number, route].filter((s) => s && !title.includes(s)).join(' · ')
  }
  const place = stops[0]?.name || ''
  return place && !title.includes(place) ? place : ''
}
const groups = computed(() =>
  props.agenda.map(({ day, entries, legs }, index) => {
    const later = day === 'later'
    const date = dayjs(day)
    const links = new Map(legs.filter((l) => l.duration && l.duration > 0).map((l) => [l.from, l]))
    const titles = new Map(entries.map((i) => [i.id, i.title]))
    return {
      day,
      later,
      label: later ? '灵感待排' : '第 ' + (index + 1) + ' 天',
      date: later ? '' : date.format('M月D日'),
      week: later ? '' : '周' + '日一二三四五六'[date.day()],
      rows: entries.map((item, row) => {
        const leg = links.get(item.id)
        return {
          item,
          leg,
          ...agendaTime(item, day),
          context: item.parent_item_id ? titles.get(item.parent_item_id) : '',
          note: subtitle(item),
          next: leg && titles.get(leg.to),
          indirect: leg && entries[row + 1]?.id !== leg.to,
        }
      }),
    }
  }),
)

// Measure only on layout changes. The independent scroll area keeps the reader's place
// when opening a stop on the map and switching back to the overview.
let offsets: number[] = []
let bottom = 0
let position = 0
function track(top: number) {
  if (!props.shown) return
  position = top
  if (!offsets.length) return
  // Short final days can share the same maximum scroll position. Keep the day
  // picked in the index as long as its heading is visible there.
  if (top >= bottom - 2 && offsets[current.value] >= top - 2) return
  let n = offsets.length - 1
  while (n && offsets[n] > top + 24) n--
  if (top >= bottom - 2 && n + 1 < offsets.length && offsets[n] < top - 24) n++
  current.value = n
}
function measure() {
  if (!props.shown) return
  uni
    .createSelectorQuery()
    .in(owner)
    .select('.agenda')
    .boundingClientRect()
    .selectAll('.agenda-day')
    .boundingClientRect()
    .exec(([box, rects]) => {
      if (!box?.height || !rects?.length) return
      offsets = rects.map((rect: { top: number }) => rect.top - rects[0].top)
      bottom = rects[rects.length - 1].bottom - rects[0].top - box.height
      track(position)
    })
}
onMounted(measure)
watch([groups, () => props.shown, () => props.width], measure, { flush: 'post' })
async function jump(index: number) {
  target.value = ''
  await nextTick()
  current.value = index
  target.value = 'agenda-day-' + index
}
async function toggleDensity() {
  const index = current.value
  compact.value = !compact.value
  await nextTick()
  measure()
  jump(index)
}
</script>

<template>
  <view v-show="shown" class="reader" :class="{ compact }">
    <view class="index">
      <view v-if="!phone" class="intro">
        <view class="heading">旅行总览</view>
        <view class="small">{{ count }} 项安排 · 当地时间</view>
      </view>
      <scroll-view
        class="dates"
        :scroll-x="phone"
        :scroll-y="!phone"
        :scroll-into-view="'agenda-key-' + Math.max(0, current - 1)"
        :show-scrollbar="false"
      >
        <button
          v-for="(group, n) in groups"
          :key="group.day"
          :id="'agenda-key-' + n"
          class="key"
          role="button"
          tabindex="0"
          :class="{ selected: n === current }"
          :aria-current="n === current ? 'date' : 'false'"
          @tap="jump(n)"
          @keydown.enter.space.prevent="jump(n)"
        >
          <text>{{ group.label }}</text>
          <text v-if="!phone && !group.later" class="key-date">{{ group.date }} · {{ group.week }}</text>
          <text v-if="!phone" class="amount">{{ group.rows.length }}</text>
        </button>
      </scroll-view>
      <button
        class="density"
        role="button"
        tabindex="0"
        :aria-label="compact ? '详细显示' : '精简显示'"
        @tap="toggleDensity"
        @keydown.enter.space.prevent="toggleDensity"
      >
        <VoyageIcon :name="compact ? 'calendar-days' : 'list-ordered'" :size="16" />
        {{ compact ? '详细' : '精简' }}{{ phone ? '' : '显示' }}
      </button>
    </view>
    <scroll-view
      scroll-y
      class="agenda"
      :scroll-into-view="target"
      @scroll="track($event.detail.scrollTop)"
    >
      <view v-for="(group, n) in groups" :key="group.day" :id="'agenda-day-' + n" class="agenda-day">
        <view class="sheet">
          <view class="day-head">
            <text v-if="!group.later" class="number">D{{ n + 1 }}</text>
            <text class="date">{{ group.date || group.label }}</text>
            <text v-if="group.week" class="weekday">{{ group.week }}</text>
            <text class="amount">{{ group.rows.length }} 项</text>
            <button
              class="route"
              role="button"
              tabindex="0"
              @tap="emit('open', group.day)"
              @keydown.enter.space.prevent="emit('open', group.day)"
              :aria-label="group.label + (group.rows.length && !group.later ? '查看路线' : '查看规划')"
            >
              <VoyageIcon :name="group.rows.length && !group.later ? 'map' : 'route'" :size="16" />
              {{ group.rows.length && !group.later ? '看路线' : '看规划' }}
            </button>
          </view>
          <view v-if="!group.rows.length" class="vacant">这天还没有安排</view>
          <view v-for="row in group.rows" :key="row.item.id" class="stop">
            <button
              class="entry"
              role="button"
              tabindex="0"
              :class="{ cancelled: row.item.status === 'cancelled' }"
              @tap="emit('open', group.day, row.item.id)"
              @keydown.enter.space.prevent="emit('open', group.day, row.item.id)"
            >
              <view class="times">
                <text>{{ row.start }}</text>
                <text v-if="row.end && (!compact || !row.end.includes(':'))" class="end">
                  {{ row.end }}
                </text>
              </view>
              <view :class="['symbol', itemType(row.item)]">
                <VoyageIcon :name="itemIcon(row.item)" :size="compact ? 14 : 16" />
              </view>
              <view class="body">
                <view class="title">
                  <text v-if="row.item.status === 'cancelled'" class="cancel-label">已取消</text>
                  <text class="name">{{ row.item.title || '未命名安排' }}</text>
                </view>
                <view v-if="row.context" class="context">属于 {{ row.context }}</view>
                <view v-if="row.note && !compact" class="context">{{ row.note }}</view>
              </view>
              <view class="chevron"><VoyageIcon name="chevron-right" :size="16" color="#82938b" /></view>
            </button>
            <button
              v-if="!compact && row.leg"
              class="connection"
              role="button"
              tabindex="0"
              :aria-label="'前往' + row.next + '，' + row.leg.label"
              @tap="emit('open', group.day, row.item.id, row.leg.to)"
              @keydown.enter.space.prevent="emit('open', group.day, row.item.id, row.leg.to)"
            >
              <VoyageIcon :name="modeIcons[row.leg.mode]" :size="14" />
              {{ row.leg.label }}
              <text v-if="row.indirect" class="truncate">至 {{ row.next }}</text>
            </button>
          </view>
        </view>
      </view>
    </scroll-view>
  </view>
</template>

<style scoped lang="scss">
.reader {
  --clock: 76px;
  --marker: 32px;
  --gutter: 18px;
  display: flex;
  gap: 40px;
  max-width: 1080px;
  padding: 0 32px;
  margin: auto;
  height: calc(100vh - var(--trip-top) - var(--trip-bottom));
  height: calc(100dvh - var(--trip-top) - var(--trip-bottom));
  font-variant-numeric: tabular-nums;
}
.index {
  flex: none;
  width: 236px;
  display: flex;
  flex-direction: column;
  padding: 32px 0;
}
.intro {
  padding: 0 12px 20px;
}
.heading {
  font-size: 26px;
  font-weight: 700;
  margin-bottom: 3px;
}
.dates {
  min-height: 0;
  flex-shrink: 1;
}
.key {
  width: 100%;
  height: 48px;
  padding: 0 12px;
  justify-content: flex-start;
  gap: 12px;
  color: #394c43;
}
.key-date,
.amount,
.weekday {
  color: #64736b;
  font-weight: 400;
  font-size: 13px;
}
.key .amount {
  margin-left: auto;
}
.selected {
  color: var(--teal);
  background: #dfede5;
  font-weight: 700;
}
.selected text {
  color: inherit;
}
.density {
  align-self: flex-start;
  margin-top: 12px;
  color: var(--teal);
  padding: 0 12px;
  font-size: 13px;
}
.agenda {
  flex: 1;
  min-width: 0;
  height: 100%;
  overscroll-behavior: contain;
}
.agenda-day {
  padding: 22px 4px 0;
}
.agenda-day:last-child {
  padding-bottom: 78px;
}
.sheet {
  background: white;
  border-radius: 20px;
  border: 1px solid var(--line);
  padding: 0 24px 10px;
}
.day-head {
  display: flex;
  align-items: center;
  gap: 10px;
  border-bottom: 1px solid var(--line);
  min-height: 70px;
  margin-bottom: 6px;
}
.number {
  color: var(--teal);
  font-size: 18px;
  font-weight: 750;
  padding-right: 12px;
  border-right: 1px solid #d5e4db;
  line-height: 1;
}
.date {
  font-weight: 680;
  font-size: 19px;
}
.route {
  margin-left: auto;
  font-size: 13px;
  color: var(--teal);
  gap: 5px;
  padding: 0 7px;
}
.stop {
  position: relative;
}
.stop:not(:last-child)::before {
  content: '';
  position: absolute;
  top: 30px;
  height: 100%;
  left: calc(var(--clock) + var(--marker) / 2);
  border-left: 1px dashed #c8d7cf;
}
.entry {
  display: flex;
  align-items: flex-start;
  white-space: normal;
  justify-content: flex-start;
  text-align: left;
  gap: 0;
  border: 0;
  width: 100%;
  height: auto;
  min-height: 48px;
  padding: 12px 4px 10px 0;
  line-height: 1.5;
}
.entry:active {
  transform: none;
  background: #f1f7f3;
}
.times {
  display: flex;
  flex-direction: column;
  width: var(--clock);
  flex: none;
  font-size: 16px;
  font-weight: 650;
  color: #294c40;
  padding-top: 2px;
}
.end,
.context {
  font-size: 13px;
  color: #61736a;
  font-weight: 400;
  margin-top: 2px;
}
.symbol {
  width: var(--marker);
  height: var(--marker);
  border-radius: 50%;
  display: flex;
  flex: none;
  align-items: center;
  justify-content: center;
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
.body {
  flex: 1;
  min-width: 0;
  margin: 2px 10px 0 var(--gutter);
  overflow-wrap: anywhere;
}
.title {
  font-size: 16px;
  font-weight: 600;
}
.chevron {
  display: flex;
  margin-top: 6px;
}
.cancelled .name {
  text-decoration: line-through;
  color: var(--soft);
}
.cancel-label {
  margin-right: 7px;
  font-size: 12px;
  color: var(--rust);
}
.connection {
  display: flex;
  justify-content: flex-start;
  margin: -12px 0 -6px calc(var(--clock) + var(--marker) + var(--gutter) - 8px);
  padding: 0 8px;
  height: 36px;
  gap: 6px;
  font-size: 13px;
  color: #5c7167;
  font-weight: 400;
}
.vacant {
  font-size: 14px;
  color: var(--soft);
  padding: 16px 0;
}
.compact {
  --marker: 24px;
  .entry {
    padding: 10px 4px 10px 0;
    min-height: 44px;
  }
  .body,
  .times {
    margin-top: 0;
    padding-top: 0;
  }
  .stop:not(:last-child)::before {
    top: 22px;
  }
}
@media (hover: hover) {
  .entry:hover,
  .key:not(.selected):hover,
  .connection:hover,
  .route:hover,
  .density:hover {
    background: #f0f6f2;
    color: var(--teal);
  }
}
@media (max-width: 920px) {
  .reader {
    --clock: 57px;
    --marker: 28px;
    --gutter: 11px;
    flex-direction: column;
    gap: 0;
    padding: 0;
  }
  .index {
    width: 100%;
    flex-direction: row;
    align-items: center;
    background: white;
    border-bottom: 1px solid var(--line);
    padding: 0 8px;
  }
  .dates {
    flex: 1;
    min-width: 0;
    white-space: nowrap;
  }
  .key {
    width: auto;
    font-size: 13px;
    border-radius: 0;
    height: 46px;
    justify-content: center;
    padding: 0 13px;
    border-bottom: 2px solid transparent;
  }
  .selected {
    background: none;
    border-bottom-color: var(--teal);
  }
  .density {
    margin: auto 0;
    padding: 0 8px;
    gap: 4px;
  }
  .agenda {
    min-height: 0;
    height: 0;
  }
  .agenda-day {
    padding: 10px 0 0;
  }
  .agenda-day:first-child {
    padding-top: 0;
  }
  .sheet {
    border: 0;
    padding: 0 16px 6px;
    border-radius: 0;
  }
  .day-head {
    min-height: 56px;
    gap: 8px;
  }
  .number {
    font-size: 15px;
    padding-right: 8px;
  }
  .date {
    font-size: 17px;
  }
  .amount,
  .weekday {
    font-size: 12px;
  }
  .route {
    padding: 0;
  }
  .entry {
    padding: 10px 0 8px;
  }
  .title,
  .times {
    font-size: 15px;
  }
  .end,
  .context,
  .connection {
    font-size: 12px;
  }
  .connection {
    margin-top: -10px;
  }
  .agenda-day:last-child {
    padding-bottom: 16px;
  }
  .compact {
    --marker: 23px;
  }
}
@media (max-width: 360px) {
  .sheet {
    padding: 0 12px 6px;
  }
  .key {
    padding: 0 9px;
  }
  .day-head {
    gap: 6px;
  }
}
</style>
