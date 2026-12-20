<script setup lang="ts">
import { computed } from 'vue'
import type { Item } from '@/api/trips'
import { labels, itemIcon } from '@/utils/ui'
import { colorFor, displayedStops } from '@/map/journey'
import VoyageIcon from './VoyageIcon.vue'
const props = defineProps<{ item: Item }>()
const transfers = computed(() => displayedStops(props.item).slice(1, -1))
const mode = computed(() => props.item.details.mode || 'other')
const isFlight = computed(() => mode.value === 'flight')
const rail = computed(() => ['train', 'high_speed_rail'].includes(mode.value))
const ends = computed(() => [props.item.stops[0], props.item.stops[props.item.stops.length - 1]])
const localDate = (d: string) => d?.slice(5).replace('-', '.')
const dayChange = computed(() =>
  Math.round((Date.parse(props.item.end_date) - Date.parse(props.item.date)) / 86400000),
)
const duration = computed(() => {
  const n = props.item.elapsed_minutes
  if (!n || n < 0) return ''
  const h = Math.floor(n / 60),
    m = n % 60
  return (h ? h + ' 小时' : '') + (m ? ' ' + m + ' 分' : '')
})
const fields = computed(() => {
  const d = props.item.details
  return [
    [isFlight.value ? '舱位' : '席别', d.travel_class],
    ['车厢', rail.value ? d.carriage : ''],
    ['座位', d.seat],
    ['检票口', rail.value ? d.check_in_gate : ''],
    ['行李额度', isFlight.value ? d.baggage : ''],
  ].filter((a) => a[1])
})
</script>
<template>
  <view class="ticket" :style="{ color: colorFor(mode) }">
    <view class="top">
      <view class="row">
        <VoyageIcon :name="itemIcon(item)" :size="18" />
        <text class="service break grow">
          {{ item.details.service_number || labels[mode] || '交通' }}
        </text>
        <text class="date">{{ item.date ? localDate(item.date) + ' · 当地时间' : '日期待定' }}</text>
      </view>
      <view v-if="item.details.carrier" class="carrier break">{{ item.details.carrier }}</view>
      <view class="travel">
        <view v-for="(s, i) in ends" :key="i" class="endpoint" :class="{ arrival: i }">
          <view class="time">{{ (i ? item.end_time : item.time) || '待定' }}</view>
          <view v-if="i && dayChange" class="offset">
            {{ localDate(item.end_date) }} · {{ dayChange > 0 ? '+' : '' }}{{ dayChange }} 天
          </view>
          <view class="station break">
            {{ s?.name || s?.city || (i ? '抵达地待定' : '出发地待定') }}
          </view>
          <view v-if="s?.terminal || s?.platform" class="secondary break">
            {{ s?.terminal }} {{ s?.platform ? (isFlight ? '登机口 ' : '站台 ') + s.platform : '' }}
          </view>
          <view v-if="s?.address && s.address !== s.name" class="secondary break">{{ s.address }}</view>
          <view v-if="item.timezone !== item.end_timezone" class="secondary break">
            {{ i ? item.end_timezone : item.timezone }}
          </view>
        </view>
        <view class="between">
          <view class="direction"><VoyageIcon :name="itemIcon(item)" :size="16" /></view>
          <text>{{ duration || (isFlight ? '航班' : labels[mode]) }}</text>
        </view>
      </view>
    </view>
    <view v-for="entry in transfers" :key="entry.index" class="transfer">
      <VoyageIcon name="plane" :size="15" />
      <text>转机</text>
      <view class="grow strong break">
        {{ entry.stop.name }} {{ entry.stop.terminal }} {{ entry.stop.platform }}
        <text v-if="entry.stop.lat == null || entry.stop.lng == null" class="secondary">· 未定位</text>
      </view>
    </view>
    <view v-if="fields.length" class="values" :class="{ four: fields.length === 4 }">
      <view v-for="f in fields" :key="f[0]" class="value">
        <view class="secondary">{{ f[0] }}</view>
        <view class="break strong">{{ f[1] }}</view>
      </view>
    </view>
  </view>
</template>
<style scoped>
.ticket {
  border-radius: 18px;
  background: #fff;
  overflow: hidden;
  box-shadow:
    0 4px 18px #1426570b,
    inset 0 0 0 1px #213e8012;
  font-size: 13px;
}
.top {
  padding: 14px 14px 16px;
  background: linear-gradient(130deg, #e4ecff91, #f7f7ff40);
}
.service {
  font-size: 17px;
  font-weight: 750;
  letter-spacing: 0.3px;
}
.date,
.secondary,
.carrier {
  font-size: 11px;
  color: #536075;
}
.carrier {
  margin-top: 3px;
}
.travel {
  margin-top: 14px;
  display: grid;
  grid-template-columns: minmax(0, 1fr) 72px minmax(0, 1fr);
  gap: 3px;
}
.endpoint {
  grid-row: 1;
  grid-column: 1;
  min-width: 0;
}
.arrival {
  grid-column: 3;
  text-align: right;
}
.time {
  font-size: 25px;
  font-weight: 720;
  line-height: 1.18;
  letter-spacing: -0.6px;
  font-variant-numeric: tabular-nums;
  color: #162e38;
}
.offset {
  font-size: 11px;
  font-weight: 600;
  margin-top: 3px;
}
.station {
  color: #172f38;
  font-weight: 650;
  line-height: 1.42;
  font-size: 14px;
  margin: 5px 0 3px;
}
.between {
  grid-row: 1;
  grid-column: 2;
  text-align: center;
  font-size: 10px;
  margin-top: 6px;
}
.direction {
  display: flex;
  align-items: center;
  gap: 4px;
  margin-bottom: 4px;
}
.direction:before,
.direction:after {
  content: '';
  flex: 1;
  border-top: 1px dashed;
  opacity: 0.55;
}
.values {
  display: grid;
  gap: 10px;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  padding: 12px 14px;
  border-top: 1px dashed #c6cfdf;
}
.strong {
  color: #203542;
  font-weight: 650;
  margin-top: 2px;
}
.transfer {
  padding: 10px 14px;
  border-top: 1px dashed #c6cfdf;
  display: flex;
  gap: 8px;
  align-items: center;
}
.values.four {
  grid-template-columns: repeat(4, minmax(0, 1fr));
}
</style>
