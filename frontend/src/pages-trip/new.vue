<script setup lang="ts">
import { ref } from 'vue'
import { onShow } from '@dcloudio/uni-app'
import dayjs from 'dayjs'
import { useAuthStore } from '@/stores/auth'
import { tripsApi } from '@/api/trips'
import { ApiError } from '@/api/request'

const auth = useAuthStore()
const title = ref('')
const startDate = ref(dayjs().format('YYYY-MM-DD'))
const endDate = ref(dayjs().add(5, 'day').format('YYYY-MM-DD'))
const travelers = ref(2)
const region = ref<'domestic' | 'overseas'>('domestic')
const creating = ref(false)
const error = ref('')

onShow(async () => {
  await auth.restore()
  if (!auth.isLoggedIn) {
    uni.reLaunch({ url: '/pages/login/index' })
  }
})

function onDateChange(event: { detail: { value: string } }, key: 'start' | 'end') {
  if (key === 'start') {
    startDate.value = event.detail.value
    if (endDate.value < startDate.value) endDate.value = startDate.value
  } else {
    endDate.value = event.detail.value
  }
}

function setRegion(value: 'domestic' | 'overseas') {
  region.value = value
}

function changeTravelers(delta: number) {
  travelers.value = Math.min(20, Math.max(1, travelers.value + delta))
}

async function submit() {
  error.value = ''
  if (!title.value.trim()) {
    error.value = '给这次旅行起个名字'
    return
  }
  if (endDate.value < startDate.value) {
    error.value = '结束日期不能早于开始日期'
    return
  }
  creating.value = true
  try {
    const trip = await tripsApi.create({
      title: title.value.trim(),
      start_date: startDate.value,
      end_date: endDate.value,
      travelers: Math.max(1, Number(travelers.value) || 1),
      trip_region: region.value,
    })
    uni.redirectTo({ url: `/pages-trip/workspace?slug=${encodeURIComponent(trip.slug)}` })
  } catch (err) {
    if (err instanceof ApiError && err.status === 401) {
      await auth.logout()
      uni.reLaunch({ url: '/pages/login/index' })
      return
    }
    error.value = err instanceof Error ? err.message : '创建失败，请稍后再试'
  } finally {
    creating.value = false
  }
}
</script>

<template>
  <view class="page new-page">
    <view class="page-inner">
      <view class="form-card vp-card">
        <text class="form-title vp-title">新的旅程</text>
        <text class="form-sub">先定下时间和大概范围，细节可以慢慢排。</text>

        <view class="field">
          <text class="field-label">旅行名称</text>
          <input
            v-model="title"
            class="field-input"
            maxlength="60"
            placeholder="例如：冰岛环线自驾 · 2026"
            placeholder-class="field-placeholder"
          />
        </view>

        <view class="date-row">
          <view class="field date-field">
            <text class="field-label">开始日期</text>
            <picker mode="date" :value="startDate" @change="onDateChange($event, 'start')">
              <view class="picker-value">{{ startDate }}</view>
            </picker>
          </view>
          <view class="date-line">→</view>
          <view class="field date-field">
            <text class="field-label">结束日期</text>
            <picker mode="date" :value="endDate" :start="startDate" @change="onDateChange($event, 'end')">
              <view class="picker-value">{{ endDate }}</view>
            </picker>
          </view>
        </view>

        <view class="field">
          <text class="field-label">计划同行人数</text>
          <view class="stepper">
            <text class="stepper-btn" @click="changeTravelers(-1)">−</text>
            <text class="stepper-value">{{ travelers }} 人</text>
            <text class="stepper-btn" @click="changeTravelers(1)">＋</text>
          </view>
        </view>

        <view class="field">
          <text class="field-label">行程范围</text>
          <view class="region-row">
            <view class="region-option" :class="{ 'region-option--active': region === 'domestic' }" @click="setRegion('domestic')">
              <text class="region-name">国内</text>
              <text class="region-hint">高德 / 腾讯地图</text>
            </view>
            <view class="region-option" :class="{ 'region-option--active': region === 'overseas' }" @click="setRegion('overseas')">
              <text class="region-name">境外</text>
              <text class="region-hint">Google Maps</text>
            </view>
          </view>
        </view>

        <text v-if="error" class="form-error">{{ error }}</text>
      </view>

      <button class="vp-btn submit-btn" :disabled="creating" :loading="creating" @click="submit">
        {{ creating ? '正在创建…' : '创建并开始规划' }}
      </button>
    </view>
  </view>
</template>

<style lang="scss" scoped>
.new-page {
  padding-bottom: 80rpx;
}

.form-card {
  padding: 36rpx 30rpx;
}

.form-title {
  display: block;
  font-size: 44rpx;
}

.form-sub {
  display: block;
  margin: 8rpx 0 34rpx;
  color: $vp-muted;
  font-size: 24rpx;
}

.field {
  margin-bottom: 28rpx;
}

.field-label {
  display: block;
  margin-bottom: 12rpx;
  color: $vp-muted;
  font-size: 24rpx;
}

.field-input,
.picker-value {
  width: 100%;
  height: 88rpx;
  line-height: 88rpx;
  padding: 0 24rpx;
  border: 1px solid $vp-line;
  border-radius: 16rpx;
  background: rgba(255, 255, 255, 0.55);
  font-size: 28rpx;
}

.field-placeholder {
  color: #a9a092;
}

.date-row {
  display: flex;
  align-items: center;
  gap: 12rpx;
}

.date-field {
  flex: 1;
  min-width: 0;
}

.date-line {
  color: $vp-muted;
  padding-top: 30rpx;
}

.stepper {
  display: flex;
  align-items: center;
  width: 100%;
  height: 88rpx;
  border: 1px solid $vp-line;
  border-radius: 16rpx;
  background: rgba(255, 255, 255, 0.55);
}

.stepper-btn {
  width: 88rpx;
  text-align: center;
  font-size: 36rpx;
  color: $vp-moss;
}

.stepper-value {
  flex: 1;
  text-align: center;
  font-size: 28rpx;
}

.region-row {
  display: flex;
  gap: 16rpx;
}

.region-option {
  flex: 1;
  padding: 20rpx 22rpx;
  border: 1px solid $vp-line;
  border-radius: 16rpx;
  background: rgba(255, 255, 255, 0.45);
}

.region-option--active {
  border-color: $vp-moss;
  background: rgba(91, 111, 78, 0.1);
}

.region-name {
  display: block;
  font-size: 28rpx;
  font-weight: 600;
}

.region-hint {
  display: block;
  margin-top: 4rpx;
  color: $vp-muted;
  font-size: 20rpx;
}

.form-error {
  display: block;
  color: $vp-danger;
  font-size: 24rpx;
}

.submit-btn {
  width: 100%;
  margin-top: 28rpx;
}

@media (min-width: 1024px) {
  .new-page .page-inner {
    max-width: 720px;
  }

  .form-card {
    padding: 40px 36px;
  }
}
</style>
