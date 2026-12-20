<script setup lang="ts">
import { displayedStops } from '@/map/journey'
import { computed } from 'vue'
import dayjs from 'dayjs'
import { useTrip } from '@/stores/trip'
import { formatDateRange } from '@/utils/format'
import { back, labels, itemType } from '@/utils/ui'
import { API_BASE } from '@/api/request'
import VoyageIcon from '@/components/VoyageIcon.vue'
const { trip, slug, error } = useTrip()
const titles = computed(() =>
  Object.fromEntries((trip.value?.itinerary_items || []).map((i) => [i.id, i.title])),
)
const sections = computed(() => {
  const items = trip.value?.itinerary_items || []
  return ['transport', 'lodging'].map((kind) => ({ kind, rows: items.filter((i) => i.type === kind) }))
})
const days = computed(() =>
  Array.from({ length: trip.value?.day_count || 0 }, (_, index) => {
    const date = dayjs(trip.value!.start_date).add(index, 'day').format('YYYY-MM-DD')
    return {
      date,
      items: trip.value!.itinerary_items.filter(
        (i) => i.date <= date && date <= i.end_date && i.status !== 'cancelled',
      ),
    }
  }),
)
function print() {
  // #ifdef H5
  window.print()
  // #endif
  // #ifndef H5
  uni.setClipboardData({
    data: API_BASE + '/#/pages-trip/pdf?slug=' + encodeURIComponent(slug.value),
    success: () =>
      uni.showModal({
        title: '已复制打印页链接',
        content: '请在浏览器打开链接，使用本账号登录后打印。',
        showCancel: false,
      }),
  })
  // #endif
}
</script>
<template>
  <view class="printable">
    <view class="spread no-print">
      <button class="flat" @tap="back">
        <VoyageIcon name="arrow-left" />
        返回
      </button>
      <button class="primary" @tap="print">
        <VoyageIcon name="printer" />
        打印 / 保存 PDF
      </button>
    </view>
    <view v-if="error" class="error">{{ error }}</view>
    <view v-if="trip" class="sheet">
      <view class="kicker">VOYAGE PLANNER　 /　 TRAVEL ITINERARY</view>
      <view class="heading serif">{{ trip.title }}</view>
      <view>
        {{ formatDateRange(trip.start_date, trip.end_date) }} · {{ trip.day_count }} 天 ·
        {{ trip.travelers }} 人 · {{ trip.origin || '出发地待定' }}
      </view>
      <view class="paragraph">{{ trip.summary }}</view>
      <view v-for="s in sections" :key="s.kind">
        <view v-if="s.kind === 'lodging' && trip.car && trip.car !== '待补充'">
          <view class="subtitle">租车信息</view>
          {{ trip.car }}
        </view>
        <view v-if="s.rows.length" class="subtitle">{{ labels[s.kind] }}安排</view>
        <view v-for="i in s.rows" :key="i.id" class="printed">
          <view class="bold">
            {{ i.title }}　{{ i.details.carrier }} {{ i.details.service_number }}
            {{ i.details.room_type }}
          </view>
          <view>
            {{ i.date }} {{ i.time }} {{ i.timezone }} → {{ i.end_date }} {{ i.end_time }}
            {{ i.end_timezone }}
          </view>
          <view>
            {{
              displayedStops(i)
                .map(({ stop }) => stop.name || stop.address)
                .filter(Boolean)
                .join(' → ')
            }}
          </view>
        </view>
      </view>
      <view class="subtitle">每日行程</view>
      <view v-for="(day, i) in days" :key="day.date" class="printed">
        <view class="bold">Day {{ i + 1 }}　{{ day.date }}</view>
        <view v-for="item in day.items" :key="item.id" class="schedule">
          <text>{{ item.date === day.date ? item.time : '跨日' }}</text>
          <text>{{ labels[itemType(item)] }}</text>
          <view>
            {{ item.title }}
            <view v-if="item.parent_item_id" class="small">
              归属 · {{ titles[item.parent_item_id] }}
            </view>
            <view class="small">{{ item.stops[0]?.address }}</view>
          </view>
        </view>
        <view v-if="!day.items.length" class="small">自由活动</view>
      </view>
    </view>
  </view>
</template>
<style>
.printable {
  margin: 18px auto 100px;
  width: calc(100% - 28px);
  max-width: 850px;
}
.sheet {
  padding: 6%;
  background: white;
  margin-top: 18px;
  line-height: 1.8;
  font-size: 14px;
  overflow-wrap: anywhere;
}
.sheet .heading {
  margin: 14px 0;
}
.sheet .paragraph {
  margin-top: 16px;
}
.sheet .subtitle {
  margin: 20px 0 8px;
  color: var(--teal);
  font-size: 18px;
  font-weight: 600;
  border-bottom: 1px solid var(--teal);
  break-after: avoid;
}
.printed {
  border-bottom: 1px solid var(--line);
  padding: 9px 0;
  break-inside: avoid;
}
.schedule {
  display: grid;
  grid-template-columns: 62px 60px 1fr;
}
@media print {
  @page {
    size: A4;
    margin: 16mm;
  }
  .no-print,
  uni-page-head,
  uni-toast {
    display: none !important;
  }
  body,
  html,
  uni-app,
  uni-page,
  uni-page-wrapper,
  uni-page-body {
    overflow: visible !important;
    height: auto !important;
    position: static !important;
    background: white !important;
  }
  .printable,
  .sheet {
    margin: 0;
    width: 100%;
    padding: 0;
  }
}
</style>
