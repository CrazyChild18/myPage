<script setup lang="ts">
import { computed, ref } from 'vue'
import { onLoad, onShow } from '@dcloudio/uni-app'
import { useAuthStore } from '@/stores/auth'
import { tripsApi, type TripDetail } from '@/api/trips'
import { ApiError } from '@/api/request'
import { mediaUrl } from '@/utils/media'
import { formatDateRange, statusLabel, tripDays } from '@/utils/format'

const auth = useAuthStore()
const slug = ref('')
const trip = ref<TripDetail | null>(null)
const loading = ref(true)
const error = ref('')

const cover = computed(() => mediaUrl(trip.value?.cover_image_url || trip.value?.car_image_url))
const days = computed(() => tripDays(trip.value?.start_date, trip.value?.end_date))
const nodeCount = computed(() => trip.value?.node_count ?? trip.value?.nodes?.length ?? 0)
const heroStyle = computed(() => {
  if (!cover.value) return ''
  return `background-image: linear-gradient(180deg, rgba(31,42,46,0.1), rgba(31,42,46,0.72)), url('${cover.value}')`
})

onLoad((query) => {
  slug.value = String(query?.slug || '')
  if (!slug.value) {
    uni.showToast({ title: '缺少行程标识', icon: 'none' })
    setTimeout(() => uni.navigateBack(), 800)
  }
})

onShow(async () => {
  await auth.restore()
  if (!auth.isLoggedIn) {
    uni.reLaunch({ url: '/pages/login/index' })
    return
  }
  if (slug.value) await load()
})

async function load() {
  loading.value = true
  error.value = ''
  try {
    trip.value = await tripsApi.detail(slug.value)
  } catch (err) {
    if (err instanceof ApiError && err.status === 401) {
      await auth.logout()
      uni.reLaunch({ url: '/pages/login/index' })
      return
    }
    error.value = err instanceof Error ? err.message : '加载失败'
  } finally {
    loading.value = false
  }
}

const sections = [
  { key: 'details', title: '每日行程', hint: '按天查看、编辑和排序', mark: '日' },
  { key: 'expenses', title: '费用', hint: '花费汇总与分摊', mark: '¥' },
  { key: 'checklist', title: '清单', hint: '行李与待办', mark: '✓' },
  { key: 'attachment', title: '附件', hint: '票据、证件和照片', mark: '◎' },
  { key: 'place-search', title: '搜索地点', hint: '腾讯地图 / Google', mark: '⌖' },
  { key: 'settings', title: '行程设置', hint: '成员、权限和基本信息', mark: '⚙' },
]

function openSection(key: string) {
  const url = `/pages-trip/${key}?slug=${encodeURIComponent(slug.value)}`
  uni.navigateTo({ url })
}

function openPdf() {
  uni.navigateTo({ url: `/pages-trip/pdf?slug=${encodeURIComponent(slug.value)}` })
}
</script>

<template>
  <view class="page workspace-page">
    <view class="page-inner">
      <view v-if="loading" class="workspace-loading">
        <view class="skeleton skeleton--cover" />
        <view class="skeleton skeleton--title" />
        <view class="skeleton skeleton--line" />
      </view>

      <template v-else-if="trip">
        <view class="workspace-hero" :style="heroStyle">
          <text class="workspace-kicker">行程工作区</text>
          <text class="workspace-title vp-title">{{ trip.title }}</text>
          <view class="workspace-meta">
            <text>{{ formatDateRange(trip.start_date, trip.end_date) }}</text>
            <text v-if="days">· {{ days }} 天</text>
            <text v-if="trip.cities?.length">· {{ trip.cities.slice(0, 2).join(' · ') }}</text>
          </view>
          <view class="workspace-chips">
            <text class="chip">{{ statusLabel(trip.status) }}</text>
            <text class="chip">{{ trip.trip_region === 'domestic' ? '国内' : '境外' }}</text>
            <text class="chip">{{ trip.travelers }} 人</text>
          </view>
        </view>

        <view class="map-placeholder vp-card">
          <view class="map-grid" />
          <view class="map-pin map-pin--one" />
          <view class="map-pin map-pin--two" />
          <view class="map-pin map-pin--three" />
          <view class="map-copy">
            <text class="map-title vp-title">地图工作区</text>
            <text class="map-text">定位、路线和每日动线将在这里展开。</text>
          </view>
        </view>

        <view class="stats-row">
          <view class="stat">
            <text class="stat-number">{{ nodeCount }}</text>
            <text class="stat-label">个目的地</text>
          </view>
          <view class="stat">
            <text class="stat-number">{{ trip.day_count || days }}</text>
            <text class="stat-label">天行程</text>
          </view>
          <view class="stat">
            <text class="stat-number">{{ trip.travelers }}</text>
            <text class="stat-label">位同行</text>
          </view>
        </view>

        <view class="section-title-row">
          <text class="section-title">规划工具</text>
          <text class="section-link" @click="openPdf">导出 PDF →</text>
        </view>

        <view class="tool-grid">
          <view v-for="item in sections" :key="item.key" class="vp-card tool-card" @click="openSection(item.key)">
            <text class="tool-mark">{{ item.mark }}</text>
            <text class="tool-title">{{ item.title }}</text>
            <text class="tool-hint">{{ item.hint }}</text>
          </view>
        </view>

        <view class="vp-card next-card">
          <text class="next-kicker">下一步</text>
          <text class="next-title vp-title">把想去的地方放进来</text>
          <text class="next-text">地图、每日行程和费用会共用同一份行程数据，先在地图上标一个点也可以。</text>
          <button class="vp-btn next-btn" @click="openSection('place-search')">搜索地点</button>
        </view>
      </template>

      <view v-else class="error-state">
        <text class="error-title">{{ error || '行程不存在' }}</text>
        <button class="vp-btn vp-btn--ghost" @click="load">重新加载</button>
      </view>
    </view>
  </view>
</template>

<style lang="scss" scoped>
.workspace-page {
  padding-bottom: 80rpx;
}

.workspace-loading {
  padding-top: 20rpx;
}

.workspace-hero {
  min-height: 360rpx;
  padding: 36rpx;
  border-radius: 30rpx;
  background: linear-gradient(135deg, $vp-moss, $vp-moss-dark);
  background-size: cover;
  background-position: center;
  color: #fff;
  display: flex;
  flex-direction: column;
  justify-content: flex-end;
  box-shadow: $vp-shadow;
}

.workspace-kicker {
  font-size: 22rpx;
  letter-spacing: 3rpx;
  opacity: 0.9;
}

.workspace-title {
  margin-top: 10rpx;
  font-size: 50rpx;
  line-height: 1.2;
}

.workspace-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 8rpx;
  margin-top: 14rpx;
  font-size: 24rpx;
  opacity: 0.92;
}

.workspace-chips {
  display: flex;
  gap: 10rpx;
  margin-top: 20rpx;
}

.chip {
  padding: 6rpx 16rpx;
  border-radius: 999rpx;
  background: rgba(255, 255, 255, 0.18);
  font-size: 20rpx;
}

.map-placeholder {
  position: relative;
  height: 340rpx;
  margin-top: 24rpx;
  overflow: hidden;
  background: #e9e2d2;
}

.map-grid {
  position: absolute;
  inset: -20%;
  background-image:
    linear-gradient(rgba(91, 111, 78, 0.12) 1px, transparent 1px),
    linear-gradient(90deg, rgba(91, 111, 78, 0.12) 1px, transparent 1px);
  background-size: 80rpx 80rpx;
  transform: rotate(-8deg);
}

.map-pin {
  position: absolute;
  width: 22rpx;
  height: 22rpx;
  border-radius: 50% 50% 50% 0;
  background: $vp-terracotta;
  transform: rotate(-45deg);
  box-shadow: 0 4rpx 10rpx rgba(201, 107, 74, 0.35);
}

.map-pin--one {
  top: 80rpx;
  left: 22%;
}

.map-pin--two {
  top: 150rpx;
  right: 26%;
  background: $vp-moss;
}

.map-pin--three {
  bottom: 90rpx;
  left: 48%;
  background: $vp-sun;
}

.map-copy {
  position: absolute;
  left: 30rpx;
  bottom: 28rpx;
  padding: 18rpx 22rpx;
  border-radius: 16rpx;
  background: rgba(255, 252, 244, 0.9);
}

.map-title {
  display: block;
  font-size: 30rpx;
}

.map-text {
  display: block;
  margin-top: 4rpx;
  color: $vp-muted;
  font-size: 22rpx;
}

.stats-row {
  display: flex;
  margin-top: 24rpx;
  padding: 26rpx 12rpx;
  border-radius: 20rpx;
  background: $vp-paper-deep;
}

.stat {
  flex: 1;
  text-align: center;
}

.stat-number {
  display: block;
  font-size: 42rpx;
  font-weight: 700;
  color: $vp-moss-dark;
}

.stat-label {
  display: block;
  margin-top: 4rpx;
  color: $vp-muted;
  font-size: 22rpx;
}

.section-title-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin: 36rpx 0 18rpx;
}

.section-title {
  font-size: 30rpx;
  font-weight: 700;
}

.section-link {
  color: $vp-moss;
  font-size: 24rpx;
  font-weight: 600;
}

.tool-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16rpx;
}

.tool-card {
  padding: 24rpx;
}

.tool-mark {
  display: block;
  color: $vp-terracotta;
  font-size: 30rpx;
  font-weight: 700;
}

.tool-title {
  display: block;
  margin-top: 16rpx;
  font-size: 28rpx;
  font-weight: 700;
}

.tool-hint {
  display: block;
  margin-top: 4rpx;
  color: $vp-muted;
  font-size: 22rpx;
}

.next-card {
  margin-top: 28rpx;
  padding: 32rpx;
}

.next-kicker {
  color: $vp-moss;
  font-size: 22rpx;
  letter-spacing: 2rpx;
}

.next-title {
  display: block;
  margin-top: 10rpx;
  font-size: 38rpx;
}

.next-text {
  display: block;
  margin-top: 10rpx;
  color: $vp-muted;
  font-size: 24rpx;
}

.next-btn {
  margin-top: 24rpx;
  align-self: flex-start;
}

.error-state {
  padding: 120rpx 0;
  text-align: center;
}

.error-title {
  display: block;
  margin-bottom: 28rpx;
  color: $vp-muted;
}

.skeleton {
  border-radius: 999rpx;
  background: $vp-paper-deep;
}

.skeleton--cover {
  width: 100%;
  height: 360rpx;
  border-radius: 20rpx;
}

.skeleton--title {
  width: 50%;
  height: 40rpx;
  margin-top: 28rpx;
}

.skeleton--line {
  width: 70%;
  height: 26rpx;
  margin-top: 16rpx;
}

@media (min-width: 1024px) {
  .workspace-hero {
    min-height: 280px;
    padding: 40px;
  }

  .workspace-title {
    font-size: 44px;
  }

  .tool-grid {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}
</style>
