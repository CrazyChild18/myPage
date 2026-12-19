<script setup lang="ts">
import { computed, ref } from 'vue'
import { onPullDownRefresh, onShow } from '@dcloudio/uni-app'
import { useAuthStore } from '@/stores/auth'
import { tripsApi, type TripSummary } from '@/api/trips'
import { ApiError } from '@/api/request'
import { mediaUrl } from '@/utils/media'
import { daysUntil, formatDateRange, greeting, statusLabel, statusTone, tripDays } from '@/utils/format'

const auth = useAuthStore()
const trips = ref<TripSummary[]>([])
const loading = ref(true)
const error = ref('')
const hello = ref(greeting())
const filter = ref<'all' | 'planning' | 'completed'>('all')

const filters: Array<{ key: 'all' | 'planning' | 'completed'; label: string }> = [
  { key: 'all', label: '全部' },
  { key: 'planning', label: '计划中' },
  { key: 'completed', label: '已完成' },
]

const visibleTrips = computed(() => {
  if (filter.value === 'all') return trips.value
  if (filter.value === 'completed') return trips.value.filter((trip) => trip.status === 'completed')
  return trips.value.filter((trip) => trip.status === 'planning' || trip.status === 'upcoming' || trip.status === 'ongoing')
})

const heroTrip = computed(() => {
  const active = trips.value.filter((trip) => ['planning', 'upcoming', 'ongoing'].includes(trip.status))
  const upcoming = active
    .filter((trip) => trip.start_date && (daysUntil(trip.start_date) ?? -1) >= 0)
    .sort((a, b) => a.start_date.localeCompare(b.start_date))
  return upcoming[0] || active[0] || null
})

const heroCover = computed(() => mediaUrl(heroTrip.value?.cover_image_url || heroTrip.value?.car_image_url))
const heroCountdown = computed(() => {
  const trip = heroTrip.value
  if (!trip) return ''
  if (trip.status === 'ongoing') return '正在路上'
  const days = daysUntil(trip.start_date)
  if (days === null) return ''
  if (days === 0) return '今天出发'
  if (days > 0) return `还有 ${days} 天`
  return '已出发'
})
const heroStyle = computed(() => {
  if (!heroCover.value) return ''
  return `background-image: linear-gradient(180deg, rgba(31,42,46,0.08), rgba(31,42,46,0.72)), url('${heroCover.value}')`
})

function tripMeta(trip: TripSummary): string {
  const parts = [formatDateRange(trip.start_date, trip.end_date)]
  const days = tripDays(trip.start_date, trip.end_date)
  if (days) parts.push(`${days} 天`)
  if (trip.cities?.length) parts.push(trip.cities.slice(0, 2).join(' · '))
  return parts.join(' · ')
}

async function loadTrips() {
  loading.value = true
  error.value = ''
  try {
    trips.value = await tripsApi.list()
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

onShow(async () => {
  hello.value = greeting()
  await auth.restore()
  if (!auth.isLoggedIn) {
    uni.reLaunch({ url: '/pages/login/index' })
    return
  }
  await loadTrips()
})

onPullDownRefresh(async () => {
  await loadTrips()
  uni.stopPullDownRefresh()
})

function openTrip(trip: TripSummary) {
  uni.navigateTo({ url: `/pages-trip/workspace?slug=${encodeURIComponent(trip.slug)}` })
}

function newTrip() {
  uni.navigateTo({ url: '/pages-trip/new' })
}

function goProfile() {
  uni.switchTab({ url: '/pages/profile/index' })
}

function setFilter(key: 'all' | 'planning' | 'completed') {
  filter.value = key
}
</script>

<template>
  <view class="page home-page">
    <view class="page-inner">
      <view class="topbar">
        <view>
          <text class="topbar-hello">{{ hello }}，{{ auth.displayName || '旅行者' }}</text>
          <text class="topbar-title vp-title">我的旅行</text>
        </view>
        <view class="topbar-avatar" @click="goProfile">
          <text>{{ (auth.displayName || '旅').slice(0, 1) }}</text>
        </view>
      </view>

      <view v-if="loading" class="hero hero--loading">
        <view class="skeleton skeleton--kicker" />
        <view class="skeleton skeleton--title" />
        <view class="skeleton skeleton--line" />
      </view>

      <view v-else-if="heroTrip" class="hero" :style="heroStyle" @click="openTrip(heroTrip)">
        <view class="hero-top">
          <text class="hero-kicker">下一次出发</text>
          <text class="hero-countdown">{{ heroCountdown }}</text>
        </view>
        <view class="hero-body">
          <text class="hero-title vp-title">{{ heroTrip.title }}</text>
          <text class="hero-meta">{{ tripMeta(heroTrip) }}</text>
          <view class="hero-foot">
            <text>{{ heroTrip.node_count }} 个目的地</text>
            <text class="hero-link">进入行程 →</text>
          </view>
        </view>
      </view>

      <view v-else-if="!loading" class="hero hero--empty">
        <text class="hero-kicker">还没有下一段旅程</text>
        <text class="hero-title vp-title">从一个想去的地方开始</text>
        <button class="vp-btn hero-empty-btn" @click="newTrip">新建旅行</button>
      </view>

      <view v-if="error" class="error-bar">
        <text>{{ error }}</text>
        <text class="error-retry" @click="loadTrips">重试</text>
      </view>

      <view class="section-head">
        <text class="section-title">全部行程</text>
        <view class="filters">
          <text
            v-for="item in filters"
            :key="item.key"
            class="filter"
            :class="{ 'filter--active': filter === item.key }"
            @click="setFilter(item.key)"
          >
            {{ item.label }}
          </text>
        </view>
      </view>

      <view v-if="loading" class="trip-list">
        <view v-for="n in 2" :key="n" class="vp-card trip-card trip-card--loading">
          <view class="skeleton skeleton--cover" />
          <view class="trip-card-main">
            <view class="skeleton skeleton--title" />
            <view class="skeleton skeleton--line" />
          </view>
        </view>
      </view>

      <view v-else-if="visibleTrips.length" class="trip-list">
        <view
          v-for="trip in visibleTrips"
          :key="trip.slug"
          class="vp-card trip-card"
          @click="openTrip(trip)"
        >
          <image
            v-if="trip.cover_image_url || trip.car_image_url"
            class="trip-cover"
            :src="mediaUrl(trip.cover_image_url || trip.car_image_url)"
            mode="aspectFill"
          />
          <view v-else class="trip-cover trip-cover--placeholder">
            <text>{{ trip.cities?.[0] || '旅' }}</text>
          </view>
          <view class="trip-card-main">
            <view class="trip-card-top">
              <text class="trip-title vp-title">{{ trip.title }}</text>
              <text class="trip-chip" :class="`trip-chip--${statusTone(trip.status)}`">{{ statusLabel(trip.status) }}</text>
            </view>
            <text class="trip-meta">{{ tripMeta(trip) }}</text>
            <view class="trip-card-foot">
              <text>{{ trip.node_count }} 个目的地</text>
              <text v-if="trip.travelers > 1">{{ trip.travelers }} 人</text>
            </view>
          </view>
        </view>
      </view>

      <view v-else class="empty">
        <text class="empty-mark">✦</text>
        <text class="empty-title">这里还空着</text>
        <text class="empty-text">新建一段旅行，把想去的地方放进来。</text>
        <button class="vp-btn" @click="newTrip">新建旅行</button>
      </view>

      <view class="fab" @click="newTrip">＋</view>
    </view>
  </view>
</template>

<style lang="scss" scoped>
.home-page {
  padding-bottom: 80rpx;
}

.topbar {
  display: flex;
  justify-content: space-between;
  align-items: flex-end;
  margin-bottom: 30rpx;
}

.topbar-hello {
  display: block;
  color: $vp-muted;
  font-size: 24rpx;
}

.topbar-title {
  display: block;
  margin-top: 6rpx;
  font-size: 50rpx;
  line-height: 1.1;
}

.topbar-avatar {
  width: 76rpx;
  height: 76rpx;
  border-radius: 50%;
  background: $vp-moss;
  color: #fff;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 30rpx;
  font-weight: 700;
  box-shadow: $vp-shadow;
}

.hero {
  position: relative;
  min-height: 420rpx;
  padding: 36rpx;
  border-radius: 30rpx;
  overflow: hidden;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  background-color: $vp-moss;
  background-size: cover;
  background-position: center;
  color: #fff;
  box-shadow: $vp-shadow;
}

.hero--loading {
  background: $vp-paper-deep;
  color: transparent;
}

.hero--empty {
  background: linear-gradient(135deg, $vp-moss, $vp-moss-dark);
}

.hero-top {
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.hero-kicker {
  font-size: 22rpx;
  letter-spacing: 3rpx;
  opacity: 0.9;
}

.hero-countdown {
  padding: 8rpx 18rpx;
  border-radius: 999rpx;
  background: rgba(255, 255, 255, 0.18);
  font-size: 22rpx;
}

.hero-body {
  margin-top: 90rpx;
}

.hero-title {
  display: block;
  font-size: 54rpx;
  line-height: 1.2;
}

.hero-meta {
  display: block;
  margin-top: 16rpx;
  font-size: 24rpx;
  opacity: 0.9;
}

.hero-foot {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-top: 28rpx;
  font-size: 24rpx;
}

.hero-link {
  font-weight: 600;
}

.hero-empty-btn {
  margin-top: 36rpx;
  background: #fff;
  color: $vp-moss;
  align-self: flex-start;
}

.section-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin: 44rpx 0 22rpx;
}

.section-title {
  font-size: 30rpx;
  font-weight: 700;
}

.filters {
  display: flex;
  gap: 8rpx;
}

.filter {
  padding: 8rpx 18rpx;
  border-radius: 999rpx;
  color: $vp-muted;
  font-size: 22rpx;
}

.filter--active {
  background: $vp-moss;
  color: #fff;
}

.trip-list {
  display: flex;
  flex-direction: column;
  gap: 20rpx;
}

.trip-card {
  display: flex;
  overflow: hidden;
}

.trip-cover {
  width: 220rpx;
  height: 180rpx;
  flex-shrink: 0;
  background: $vp-paper-deep;
}

.trip-cover--placeholder {
  display: flex;
  align-items: center;
  justify-content: center;
  background: linear-gradient(135deg, $vp-paper-deep, $vp-line);
  color: $vp-moss;
  font-size: 48rpx;
  font-family: 'Songti SC', serif;
}

.trip-card-main {
  flex: 1;
  min-width: 0;
  padding: 22rpx 24rpx;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
}

.trip-card-top {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12rpx;
}

.trip-title {
  font-size: 32rpx;
  line-height: 1.3;
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.trip-chip {
  flex-shrink: 0;
  padding: 4rpx 12rpx;
  border-radius: 999rpx;
  font-size: 20rpx;
  background: $vp-paper-deep;
  color: $vp-muted;
}

.trip-chip--sun {
  background: rgba(232, 184, 74, 0.2);
  color: #8a6413;
}

.trip-chip--terracotta {
  background: rgba(201, 107, 74, 0.16);
  color: $vp-terracotta;
}

.trip-chip--moss {
  background: rgba(91, 111, 78, 0.16);
  color: $vp-moss-dark;
}

.trip-meta {
  margin-top: 8rpx;
  color: $vp-muted;
  font-size: 22rpx;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.trip-card-foot {
  display: flex;
  gap: 18rpx;
  color: $vp-muted;
  font-size: 22rpx;
  margin-top: 12rpx;
}

.trip-card--loading {
  height: 180rpx;
}

.skeleton {
  border-radius: 999rpx;
  background: linear-gradient(90deg, rgba(216, 205, 184, 0.45), rgba(216, 205, 184, 0.8), rgba(216, 205, 184, 0.45));
  background-size: 200% 100%;
  animation: shimmer 1.4s infinite linear;
}

.skeleton--kicker {
  width: 180rpx;
  height: 24rpx;
}

.skeleton--title {
  width: 60%;
  height: 36rpx;
  margin-top: 20rpx;
}

.skeleton--line {
  width: 40%;
  height: 24rpx;
  margin-top: 18rpx;
}

.skeleton--cover {
  width: 220rpx;
  height: 180rpx;
  border-radius: 0;
}

@keyframes shimmer {
  from {
    background-position: 200% 0;
  }
  to {
    background-position: -200% 0;
  }
}

.error-bar {
  margin-top: 24rpx;
  padding: 18rpx 22rpx;
  border-radius: 16rpx;
  background: rgba(177, 74, 58, 0.1);
  color: $vp-danger;
  display: flex;
  justify-content: space-between;
  font-size: 24rpx;
}

.error-retry {
  font-weight: 700;
}

.empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  padding: 80rpx 0;
  text-align: center;
}

.empty-mark {
  font-size: 56rpx;
  color: $vp-sun;
}

.empty-title {
  margin-top: 16rpx;
  font-size: 32rpx;
  font-weight: 700;
}

.empty-text {
  margin: 10rpx 0 28rpx;
  color: $vp-muted;
  font-size: 24rpx;
}

.fab {
  position: fixed;
  right: 32rpx;
  bottom: 140rpx;
  width: 96rpx;
  height: 96rpx;
  border-radius: 50%;
  background: $vp-terracotta;
  color: #fff;
  font-size: 54rpx;
  line-height: 1;
  display: flex;
  align-items: center;
  justify-content: center;
  box-shadow: 0 12rpx 30rpx rgba(201, 107, 74, 0.35);
  z-index: 5;
}

@media (min-width: 1024px) {
  .topbar-title {
    font-size: 40rpx;
  }

  .hero {
    min-height: 300px;
    padding: 40px;
  }

  .hero-title {
    font-size: 44px;
  }

  .trip-list {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 20px;
  }

  .fab {
    right: 48px;
    bottom: 48px;
  }
}
</style>
