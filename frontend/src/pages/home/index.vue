<script setup lang="ts">
import { ref, computed } from 'vue'
import { onShow, onPullDownRefresh } from '@dcloudio/uni-app'
import dayjs from 'dayjs'
import { useAuthStore } from '@/stores/auth'
import { tripsApi, type TripSummary } from '@/api/trips'
import { cover, open, login, message, toast, confirm } from '@/utils/ui'
import { formatDateRange, statusLabel } from '@/utils/format'
import VoyageIcon from '@/components/VoyageIcon.vue'
import Assistant from '@/components/Assistant.vue'
import Topbar from '@/components/Topbar.vue'
import AssistantTrigger from '@/components/AssistantTrigger.vue'
const assistant = ref<InstanceType<typeof Assistant>>()
// #ifdef H5
import Atlas from '@/components/Atlas.vue'
const atlas = ref(false)
// #endif
// #ifndef H5
import { headers } from '@/api/request'
const temp = ref<Record<string, string>>({})
function loadCovers(items: TripSummary[]) {
  for (const t of items) {
    if (!t.cover_image_url?.startsWith('/uploads/')) continue
    const url = cover(t)
    if (temp.value[url]) continue
    uni.downloadFile({
      url,
      header: headers(),
      success: (r) => {
        if (r.statusCode === 200) temp.value[url] = r.tempFilePath
      },
    })
  }
}
// #endif
function photo(t: TripSummary) {
  // #ifndef H5
  if (t.cover_image_url?.startsWith('/uploads/'))
    return temp.value[cover(t)] || cover({ ...t, cover_image_url: '' })
  // #endif
  return cover(t)
}
const auth = useAuthStore()
const trips = ref<TripSummary[]>([]),
  loading = ref(true),
  error = ref(''),
  q = ref(''),
  filter = ref('all'),
  sort = ref(0)
const filters = ['all', 'planning', 'upcoming', 'ongoing', 'completed', 'archived']
const sorts = ['推荐排序', '出发日期最近', '出发日期最早', '按名称排序']
const when = (t: TripSummary) => t.start_date || '9999'
const rank = (t: TripSummary) =>
  t.status === 'ongoing'
    ? 0
    : t.status === 'archived'
      ? 4
      : t.status === 'completed'
        ? 3
        : t.start_date
          ? 1
          : 2
const ranked = computed(() =>
  [...trips.value].sort(
    (a, b) => rank(a) - rank(b) || (rank(a) === 3 ? -1 : 1) * when(a).localeCompare(when(b)),
  ),
)
const hero = computed(() => ranked.value.find((t) => t.status !== 'archived'))
const count = (key: string) => trips.value.filter((t) => key === 'all' || t.status === key).length
const visible = computed(() => {
  const items = ranked.value.filter(
    (t) =>
      (filter.value === 'all' || filter.value === t.status) &&
      [t.title, t.origin, ...t.cities].join(' ').toLowerCase().includes(q.value.trim().toLowerCase()),
  )
  if (sort.value === 0)
    return !q.value.trim() && filter.value === 'all'
      ? items.filter((t) => t.id !== hero.value?.id)
      : items
  return items.sort((a, b) =>
    sort.value === 3
      ? a.title.localeCompare(b.title, 'zh')
      : (sort.value === 2 ? 1 : -1) * when(a).localeCompare(when(b)),
  )
})
async function load() {
  await auth.restore()
  if (!auth.isLoggedIn) {
    login()
    return
  }
  try {
    trips.value = await tripsApi.list()
    error.value = ''
    // #ifndef H5
    loadCovers(trips.value)
    // #endif
  } catch (e) {
    error.value = message(e)
  } finally {
    loading.value = false
    uni.stopPullDownRefresh()
  }
}
onShow(load)
onPullDownRefresh(load)
function visit(t: TripSummary) {
  // #ifdef H5
  atlas.value = false
  // #endif
  open('workspace', t.slug)
}
const shortDate = (s: string) => (s ? dayjs(s).format('MM.DD') : '待定')
function more(t: TripSummary) {
  const options = ['复制行程', '查看费用']
  if (t.role === 'owner') options.push(t.status === 'archived' ? '取消归档' : '归档行程', '行程设置')
  uni.showActionSheet({
    itemList: options,
    success: async ({ tapIndex }) => {
      if (tapIndex === 0) open('new', t.slug)
      if (tapIndex === 1) open('workspace', t.slug, '&section=expenses')
      if (tapIndex === 3) open('settings', t.slug)
      if (tapIndex === 2 && (await confirm(options[2], t.title))) {
        try {
          const fresh = await tripsApi.detail(t.slug)
          await tripsApi.write(fresh, '', 'PUT', {
            status: t.status === 'archived' ? 'planning' : 'archived',
          })
          load()
        } catch (e) {
          toast(e)
        }
      }
    },
  })
}
function showAll() {
  filter.value = 'all'
  q.value = ''
}
</script>
<template>
  <view>
    <Topbar>
      <AssistantTrigger @open="assistant?.show()" />
    </Topbar>
    <view class="container dashboard">
      <view class="spread title-row">
        <view class="row">
          <text class="page-title serif">我的行程</text>
          <text v-if="trips.length" class="count">{{ trips.length }}</text>
        </view>
        <view class="row">
          <!-- #ifdef H5 -->
          <button
            v-if="trips.length"
            class="outline atlas-btn"
            aria-label="旅行星球"
            @tap="atlas = true"
          >
            <VoyageIcon name="globe" :size="19" />
            <text class="desktop">旅行星球</text>
          </button>
          <!-- #endif -->
          <button class="primary add" @tap="open('new')">
            <VoyageIcon name="plus" :size="19" />
            新建旅行
          </button>
        </view>
      </view>
      <view v-if="error" class="error spread">
        {{ error }}
        <button class="mini outline" @tap="load">重试</button>
      </view>
      <view v-else-if="loading" class="empty">正在整理行程…</view>
      <view v-else-if="!trips.length" class="empty-start">
        <view class="serif heading">第一站，想去哪里？</view>
        <view>为下一次出发选个日期，再慢慢填上沿途的安排。</view>
        <button class="outline" @tap="open('new')">
          创建第一趟旅行
          <VoyageIcon name="arrow-right" />
        </button>
      </view>
      <view
        v-if="hero && !q.trim() && filter === 'all' && sort === 0"
        class="ticket click"
        role="link"
        tabindex="0"
        :aria-label="'打开行程 · ' + hero.title"
        @keydown.enter.self="visit(hero)"
        @tap="visit(hero)"
      >
        <view class="photo">
          <image mode="aspectFill" class="fill" :src="photo(hero)" />
          <view class="shade fill" />
          <view class="copy">
            <view class="eyebrow">
              <VoyageIcon name="plane" :size="17" />
              {{
                hero.status === 'completed'
                  ? '最近的旅行'
                  : hero.status === 'ongoing'
                    ? '正在旅行'
                    : '下一趟旅行'
              }}
              <text class="rule" />
            </view>
            <view class="hero-title serif">{{ hero.title }}</view>
            <view class="meta row wrap">
              <view class="line">
                <VoyageIcon name="calendar-days" :size="16" />
                {{ formatDateRange(hero.start_date, hero.end_date) }}
              </view>
              <text class="trip-length">· {{ hero.day_count }} 天</text>
              <view v-if="hero.origin" class="line desktop">
                <VoyageIcon name="map-pin" :size="16" />
                {{ hero.origin }}出发
              </view>
            </view>
            <view class="bottom row">
              <button class="enter" @tap.stop="visit(hero)">
                打开行程
                <VoyageIcon name="arrow-right" :size="16" />
              </button>
              <view class="avatars">
                <view
                  v-for="m in hero.members.slice(0, 4)"
                  :key="m.id"
                  class="avatar"
                  :style="{ background: m.avatar_color }"
                >
                  {{ m.name.slice(-1) }}
                </view>
              </view>
              <text class="travelers">{{ hero.travelers }} 人同行</text>
              <text class="desktop sep" />
              <text class="desktop">{{ hero.node_count }} 项安排</text>
            </view>
          </view>
        </view>
        <view class="stub">
          <view class="stub-top spread">
            <text>
              {{
                hero.status === 'completed'
                  ? '旅行时长'
                  : hero.status === 'ongoing'
                    ? '旅行第'
                    : '距离出发'
              }}
            </text>
            <view class="stub-plane"><VoyageIcon name="plane" :size="20" /></view>
          </view>
          <view class="number" :class="{ long: Math.abs(hero.days_left || 0) > 999 }">
            {{
              hero.status === 'completed'
                ? hero.day_count
                : hero.status === 'ongoing'
                  ? 1 - Number(hero.days_left)
                  : (hero.days_left ?? '—')
            }}
            <text>天</text>
          </view>
          <view class="dates spread">
            <view>
              出发
              <text>{{ shortDate(hero.start_date) }}</text>
            </view>
            <view>
              返回
              <text>{{ shortDate(hero.end_date) }}</text>
            </view>
          </view>
          <view class="barcode" />
        </view>
      </view>
      <view v-if="trips.length" class="spread toolbar">
        <scroll-view scroll-x class="filters" :show-scrollbar="false">
          <button
            v-for="key in filters"
            :key="key"
            :class="{ selected: filter === key }"
            @tap="filter = key"
          >
            {{ key === 'all' ? '全部' : statusLabel(key) }}
            <text v-if="count(key)">{{ count(key) }}</text>
          </button>
        </scroll-view>
        <view class="row tools">
          <view class="field row search">
            <VoyageIcon name="search" :size="16" />
            <input v-model="q" placeholder="搜索旅行或城市" confirm-type="search" />
            <view v-if="q" class="click" @tap="q = ''"><VoyageIcon name="x" :size="16" /></view>
          </view>
          <picker :range="sorts" :value="sort" @change="sort = Number($event.detail.value)">
            <button class="outline">
              <VoyageIcon name="arrow-up-down" :size="15" />
              {{ sorts[sort] }}
            </button>
          </picker>
        </view>
      </view>
      <view v-if="trips.length && !visible.length && (q.trim() || filter !== 'all')" class="empty">
        <text>没有符合条件的旅行</text>
        <button class="outline" @tap="showAll">清除筛选</button>
      </view>
      <view class="cards">
        <view
          v-for="trip in visible"
          :key="trip.id"
          class="trip-card click"
          tabindex="0"
          role="link"
          @keydown.enter.self="visit(trip)"
          @tap="visit(trip)"
        >
          <view class="card-image">
            <image mode="aspectFill" :src="photo(trip)" class="fill" lazy-load />
            <view class="spread card-actions">
              <text :class="['tag', 'state', trip.status]">{{ statusLabel(trip.status) }}</text>
              <button class="icon-btn menu" aria-label="行程操作" @tap.stop="more(trip)">
                <VoyageIcon name="ellipsis" :size="19" />
              </button>
            </view>
          </view>
          <view class="card-body">
            <view class="spread">
              <text class="card-title truncate">{{ trip.title }}</text>
              <VoyageIcon name="arrow-up-right" :size="18" color="#819189" />
            </view>
            <view class="small row">
              <text>{{ formatDateRange(trip.start_date, trip.end_date) }}</text>
              <text>·</text>
              <text>{{ trip.day_count }} 天</text>
              <view class="grow" />
              <view class="line">
                <VoyageIcon name="users" :size="14" />
                {{ trip.travelers }} 人
              </view>
            </view>
          </view>
        </view>
      </view>
    </view>
    <!-- #ifdef H5 -->
    <Atlas v-if="atlas && ranked.length" :trips="ranked" @visit="visit" @close="atlas = false" />
    <!-- #endif -->
    <Assistant ref="assistant" @refresh="load" />
  </view>
</template>
<style scoped lang="scss">
.dashboard {
  padding: 35px 0 118px;
}
.title-row {
  margin-bottom: 24px;
}
.page-title {
  font-size: 38px;
  letter-spacing: 1px;
  line-height: 1.4;
}
.count {
  font-size: 14px;
  color: #637369;
  background: #e9ede8;
  padding: 2px 10px;
  border-radius: 30px;
}
.atlas-btn {
  height: 46px;
  color: var(--teal);
}
.add {
  height: 46px;
  padding: 0 19px;
}
.ticket {
  position: relative;
  display: flex;
  border-radius: 21px;
  overflow: hidden;
  box-shadow: 0 10px 24px #1230260b;
}
.photo {
  position: relative;
  min-width: 0;
  flex: 1;
  background: #163f38;
}
.fill {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
}
.shade {
  background:
    linear-gradient(90deg, rgba(9, 29, 28, 0.77), rgba(8, 27, 24, 0.42) 43%, rgba(8, 20, 20, 0.02) 88%),
    linear-gradient(0deg, rgba(8, 21, 20, 0.34), transparent 65%);
}
.copy {
  position: relative;
  padding: 37px 44px;
  color: white;
  display: flex;
  flex-direction: column;
  justify-content: center;
  height: 100%;
}
.eyebrow {
  display: flex;
  align-items: center;
  gap: 10px;
  letter-spacing: 2px;
  font-size: 14px;
  color: #f4fff7;
  font-weight: 550;
}
.rule {
  height: 1px;
  width: 42px;
  background: #ffffff8a;
}
.hero-title {
  overflow-wrap: anywhere;
  margin: 21px 0 12px;
  font-size: clamp(32px, 3.4vw, 50px);
  line-height: 1.35;
  text-shadow: 0 2px 7px #16292320;
}
.meta,
.bottom {
  font-size: 14px;
}
.meta {
  gap: 11px;
  color: #fafdfb;
}
.meta .desktop {
  margin-left: 9px;
}
.bottom {
  margin-top: 33px;
  gap: 9px;
}
.enter {
  background: white;
  color: #173d33;
  margin-right: 14px;
  height: 43px;
  padding: 0 18px;
  gap: 16px;
}
.sep {
  height: 14px;
  width: 1px;
  background: #ffffff77;
  margin: 0 6px;
}
.stub {
  position: relative;
  flex: none;
  width: 24%;
  min-width: 236px;
  padding: 32px 3%;
  background: #d7ecdf;
  color: #164c3d;
  display: flex;
  flex-direction: column;
  justify-content: center;
}
.stub:before,
.stub:after {
  content: '';
  position: absolute;
  left: -13px;
  width: 26px;
  height: 26px;
  border-radius: 50%;
  background: var(--bg);
  z-index: 1;
}
.stub:before {
  top: -13px;
}
.stub:after {
  bottom: -13px;
}
.stub-top:before {
  content: '';
  position: absolute;
  top: 16px;
  bottom: 16px;
  left: 0;
  border-left: 2px dashed #6d9988aa;
}
.stub-plane {
  display: flex;
}
.stub-top {
  font-size: 14px;
  letter-spacing: 2px;
  font-weight: 550;
}
.number {
  font-family: Georgia, serif;
  line-height: 1.1;
  font-size: 76px;
  letter-spacing: -3px;
  margin: 5px 0 15px;
}
.number text {
  font: 15px sans-serif;
  margin-left: 12px;
}
.dates {
  font-size: 12px;
  color: #4e7166;
}
.dates text {
  display: block;
  font-size: 20px;
  font-weight: 600;
  color: #183f33;
  line-height: 1.2;
  margin-top: 3px;
}
.barcode {
  margin-top: 24px;
  height: 32px;
  background: repeating-linear-gradient(
    90deg,
    #234f42 0 2px,
    transparent 2px 4px,
    #234f42 4px 5px,
    transparent 5px 8px,
    #234f42 8px 12px,
    transparent 12px 15px,
    #234f42 15px 16px,
    transparent 16px 18px,
    #234f42 18px 21px,
    transparent 21px 24px,
    #234f42 24px 25px,
    transparent 25px 26px,
    #234f42 26px 28px,
    transparent 28px 32px
  );
  opacity: 0.84;
}
.toolbar {
  margin: 33px 0 20px;
  gap: 24px;
}
.filters {
  flex: 1;
  min-width: 0;
  white-space: nowrap;
}
.filters button {
  border-radius: 30px;
  color: var(--soft);
  gap: 6px;
  height: 38px;
  padding: 0 14px;
  font-weight: 500;
}
.filters text {
  font-size: 12px;
  opacity: 0.8;
}
.filters .selected,
.filters .selected:hover {
  background: #1b3c31;
  color: white;
}
.search {
  width: 215px;
  color: var(--soft);
}
.search input {
  color: var(--ink);
}
.tools button,
.search {
  border-radius: 11px;
  height: 41px;
}
.cards {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 23px;
}
.trip-card {
  background: white;
  border-radius: 17px;
  overflow: hidden;
  border: 1px solid var(--line);
  transition:
    box-shadow 0.2s,
    transform 0.2s;
}
.card-image {
  height: clamp(150px, 13.5vw, 195px);
  position: relative;
  background: #cbded7;
}
.card-actions {
  position: relative;
  padding: 15px;
}
.menu {
  width: 32px;
  height: 32px;
  background: #fffc;
}
.state {
  color: #314c40;
  background: #fffffff0;
}
.upcoming {
  background: #fdf2d5;
  color: #834e17;
}
.ongoing {
  color: white;
  background: var(--teal);
}
.completed {
  background: #e3f6e9;
  color: #176146;
}
.card-body {
  padding: 17px 20px 20px;
}
.card-title {
  font-size: 19px;
  font-weight: 650;
}
.card-body .small {
  margin-top: 7px;
  gap: 8px;
}
.empty-start {
  display: flex;
  flex-direction: column;
  justify-content: center;
  align-items: flex-start;
  gap: 15px;
  padding: 52px 32px;
  border-radius: 20px;
  color: white;
  background:
    linear-gradient(90deg, #19352ec9, #19352e22),
    url('../../static/alps.jpg') center/cover;
}
.empty-start button {
  color: var(--teal);
}
@media (hover: hover) {
  .trip-card:hover {
    transform: translateY(-3px);
    box-shadow: 0 10px 30px #092f2111;
  }
}
@media (max-width: 1050px) {
  .cards {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .toolbar {
    align-items: flex-start;
    flex-direction: column;
    gap: 12px;
  }
  .filters {
    flex: auto;
    width: 100%;
  }
  .search {
    flex: 1;
  }
  .tools {
    width: 100%;
  }
}
@media (max-width: 920px) {
  .dashboard {
    padding-bottom: calc(28px + env(safe-area-inset-bottom, 0px));
  }
}
@media (max-width: 700px) {
  .dashboard {
    padding-top: 22px;
  }
  .title-row {
    margin-bottom: 18px;
  }
  .page-title {
    font-size: 28px;
  }
  .count {
    font-size: 12px;
  }
  .atlas-btn {
    padding: 0;
    width: 40px;
    height: 40px;
  }
  .add {
    height: 40px;
    padding: 0 13px;
  }
  .ticket {
    border-radius: 18px;
  }
  .copy {
    padding: clamp(13px, 3.8vw, 24px);
    min-height: clamp(150px, 42vw, 216px);
  }
  .eyebrow {
    font-size: 11px;
    letter-spacing: 1px;
    gap: 6px;
  }
  .rule {
    width: 24px;
  }
  .hero-title {
    font-size: clamp(17px, 5.2vw, 30px);
    line-height: 1.23;
    margin: 10px 0 7px;
    display: -webkit-box;
    -webkit-line-clamp: 2;
    -webkit-box-orient: vertical;
    overflow: hidden;
  }
  .bottom {
    margin-top: 15px;
    font-size: 11px;
    gap: 6px;
    white-space: nowrap;
  }
  .bottom .avatar {
    width: 24px;
    height: 24px;
    border-width: 1.5px;
    font-size: 10px;
  }
  .enter {
    height: 32px;
    padding: 0 10px;
    font-size: 12px;
    gap: 4px;
    border-radius: 18px;
    margin-right: 1px;
  }
  .meta {
    font-size: 11px;
    gap: 5px;
  }
  .meta .line {
    gap: 4px;
  }
  .stub {
    width: 26%;
    min-width: 88px;
    padding: 12px 2.4%;
    text-align: center;
  }
  .stub:before,
  .stub:after {
    width: 14px;
    height: 14px;
    left: -7px;
  }
  .stub:before {
    top: -7px;
  }
  .stub:after {
    bottom: -7px;
  }
  .stub-top {
    font-size: 11px;
    letter-spacing: 0;
    gap: 0;
    justify-content: center;
  }
  .stub-top:before {
    top: 10px;
    bottom: 10px;
    border-width: 1px;
  }
  .stub-plane {
    display: none;
  }
  .number {
    font-size: clamp(29px, 8.6vw, 48px);
    margin: 3px 0 9px;
    white-space: nowrap;
    letter-spacing: -1px;
  }
  .number.long {
    font-size: clamp(21px, 6vw, 34px);
  }
  .number text {
    font-size: 11px;
    margin-left: 3px;
  }
  .dates {
    gap: 3px;
    font-size: 10px;
    justify-content: space-evenly;
  }
  .dates text {
    font-size: 11px;
    font-variant-numeric: tabular-nums;
  }
  .barcode {
    margin-top: 12px;
    height: 16px;
    width: 100%;
  }
  .shade {
    background:
      linear-gradient(90deg, #061b19b5, #0a1b1940), linear-gradient(0deg, #0a1c1a80, transparent);
  }
  .toolbar {
    margin: 21px 0 16px;
  }
  .filters button {
    padding: 0 9px;
    height: 35px;
    font-size: 13px;
  }
  .tools button,
  .search {
    font-size: 13px;
    height: 39px;
  }
  .cards {
    grid-template-columns: 1fr;
    gap: 16px;
  }
  .card-image {
    height: 165px;
  }
  .card-body {
    padding: 14px 16px 16px;
  }
  .card-title {
    font-size: 17px;
  }
  .search {
    width: 0;
  }
}
@media (max-width: 380px) {
  .ticket .avatars,
  .ticket .trip-length {
    display: none;
  }
}
@media (max-width: 350px) {
  .page-title {
    font-size: 24px;
    white-space: nowrap;
  }
  .title-row,
  .title-row .row {
    gap: 6px;
  }
  .add {
    padding: 0 10px;
    gap: 4px;
  }

  .count {
    display: none;
  }
}

/* #ifdef H5 */
@media (min-width: 921px) {
  .page-title {
    font:
      700 34px/1.3 -apple-system,
      BlinkMacSystemFont,
      'PingFang SC',
      sans-serif;
    letter-spacing: -0.8px;
  }
  .count {
    color: var(--teal);
    background: #e4eee8;
    font-size: 13px;
    font-weight: 600;
  }
  .title-row {
    margin-bottom: 20px;
  }
  .dashboard {
    padding-top: 30px;
  }
  .ticket {
    border-radius: 28px;
    box-shadow: var(--raised);
  }
  .hero-title {
    letter-spacing: -0.025em;
  }
  .enter {
    border-radius: var(--pill);
    box-shadow: 0 2px 8px #101f1817;
  }
  .menu,
  .state {
    backdrop-filter: var(--glass-filter);
  }
  .trip-card {
    border-radius: 23px;
    box-shadow: var(--raised);
    border-color: var(--hairline);
  }
  .trip-card:hover {
    box-shadow:
      0 12px 32px #132f2314,
      0 1px 2px #102e2410;
  }
  .card-title {
    letter-spacing: -0.02em;
  }
  .filters button {
    font-size: 14px;
    font-weight: 550;
  }
  .filters .selected {
    background: var(--teal);
  }
  .toolbar {
    margin: 28px 0 19px;
  }
  .tools button,
  .search {
    border-radius: var(--pill);
  }
  .search {
    background: white;
  }
  .number {
    font-family: -apple-system, BlinkMacSystemFont, sans-serif;
    font-weight: 600;
    letter-spacing: -0.06em;
  }
  .stub {
    background: linear-gradient(140deg, #e2f3eb, #cee8dc);
  }
  .add,
  .atlas-btn {
    height: 42px;
  }
}
/* #endif */
</style>
