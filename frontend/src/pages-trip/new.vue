<script setup lang="ts">
import TimeZone from '@/components/TimeZone.vue'
import DateField from '@/components/DateField.vue'
import { ref, reactive } from 'vue'
import { onLoad } from '@dcloudio/uni-app'
import dayjs from 'dayjs'
import { tripsApi, type TripSummary } from '@/api/trips'
import { back, open, message } from '@/utils/ui'
import VoyageIcon from '@/components/VoyageIcon.vue'
import Topbar from '@/components/Topbar.vue'
import { tripDays } from '@/utils/format'
const trips = ref<TripSummary[]>([]),
  source = ref(''),
  busy = ref(false),
  error = ref('')
const form = reactive({
  title: '',
  origin: '',
  start_date: dayjs().add(7, 'day').format('YYYY-MM-DD'),
  end_date: dayjs().add(10, 'day').format('YYYY-MM-DD'),
  travelers: 2,
  trip_region: 'domestic' as 'domestic' | 'overseas',
  timezone: 'Asia/Shanghai',
})
onLoad(async (opt) => {
  try {
    trips.value = await tripsApi.list()
    if (opt?.slug) select(decodeURIComponent(opt.slug))
  } catch (e) {
    error.value = message(e)
  }
})
function select(slug: string) {
  source.value = slug
  const t = trips.value.find((x) => x.slug === slug)
  if (t) {
    form.title = t.title + ' · 副本'
    form.origin = t.origin
    form.travelers = t.travelers
    setStart(form.start_date)
  } else form.title = ''
}
function setStart(value: string) {
  const t = trips.value.find((x) => x.slug === source.value)
  form.start_date = value
  if (t?.day_count)
    form.end_date = dayjs(value)
      .add(t.day_count - 1, 'day')
      .format('YYYY-MM-DD')
  else if (value > form.end_date) form.end_date = value
}
function region(r: 'domestic' | 'overseas') {
  form.trip_region = r
  form.timezone = r === 'domestic' ? 'Asia/Shanghai' : 'UTC'
}
async function submit() {
  if (busy.value) return
  if (!form.title.trim()) {
    error.value = '请给这次旅行起个名字'
    return
  }
  if (form.end_date < form.start_date) {
    error.value = '请检查出发和返回日期'
    return
  }
  busy.value = true
  try {
    const t = await tripsApi.create(form, source.value)
    open('workspace', t.slug, '', true)
  } catch (e) {
    error.value = message(e)
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <view>
    <Topbar no-chat compact>
      <button class="flat" @tap="back">
        <VoyageIcon name="arrow-left" />
        返回
      </button>
    </Topbar>
    <view class="page-narrow block form">
      <view class="spread">
        <view class="heading serif">{{ source ? '复制行程' : '新建旅行' }}</view>
        <text class="tag tinted">{{ tripDays(form.start_date, form.end_date) }} 天</text>
      </view>
      <picker
        v-if="trips.length"
        :range="['空白行程', ...trips.map((t) => t.title)]"
        @change="select(trips[Number($event.detail.value) - 1]?.slug || '')"
      >
        <view class="field spread">
          <text class="truncate">
            {{ source ? '复制自 ' + trips.find((t) => t.slug === source)?.title : '空白行程' }}
          </text>
          <VoyageIcon name="chevron-down" />
        </view>
      </picker>
      <view v-if="source" class="note">
        按新的出发日期平移全部安排。同行人、费用、清单、附件和预订号不会复制。
      </view>
      <view>
        <text class="label">旅行名称</text>
        <input v-model="form.title" class="field" placeholder="例如，冰岛环岛自驾" :maxlength="60" />
      </view>
      <view v-if="!source" class="cols">
        <view>
          <text class="label">旅行区域</text>
          <view class="segments">
            <button :class="{ chosen: form.trip_region === 'domestic' }" @tap="region('domestic')">
              国内
            </button>
            <button :class="{ chosen: form.trip_region === 'overseas' }" @tap="region('overseas')">
              境外
            </button>
          </view>
        </view>
        <view>
          <text class="label">出发城市</text>
          <input v-model="form.origin" class="field" placeholder="选填" />
        </view>
      </view>
      <view v-if="!source && form.trip_region === 'overseas'">
        <text class="label">目的地时区</text>
        <TimeZone v-model="form.timezone" />
      </view>
      <view class="cols">
        <view>
          <text class="label">出发日期</text>
          <DateField :value="form.start_date" @change="setStart($event)">
            <view class="field line">
              <VoyageIcon name="calendar-days" :size="15" />
              {{ form.start_date }}
            </view>
          </DateField>
        </view>
        <view>
          <text class="label">返回日期</text>
          <DateField
            :disabled="!!source"
            :start="form.start_date"
            :value="form.end_date"
            @change="form.end_date = $event"
          >
            <view class="field line">
              <VoyageIcon name="calendar-days" :size="15" />
              {{ form.end_date }}
            </view>
          </DateField>
        </view>
      </view>
      <view class="spread">
        旅行人数
        <view class="row">
          <button
            class="outline icon-btn"
            aria-label="减少人数"
            :disabled="form.travelers === 1"
            @tap="form.travelers--"
          >
            <VoyageIcon name="minus" />
          </button>
          <text>{{ form.travelers }} 人</text>
          <button
            class="outline icon-btn"
            aria-label="增加人数"
            :disabled="form.travelers >= 100"
            @tap="form.travelers++"
          >
            <VoyageIcon name="plus" />
          </button>
        </view>
      </view>
      <view v-if="error" class="error">{{ error }}</view>
      <button class="primary" :disabled="busy" @tap="submit">
        {{ busy ? '创建中…' : source ? '复制并打开' : '创建并打开' }}
        <VoyageIcon name="arrow-right" />
      </button>
    </view>
  </view>
</template>
