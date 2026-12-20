<script setup lang="ts">
import { onUnmounted, computed, ref, watch } from 'vue'
import { onHide } from '@dcloudio/uni-app'
import { displayedStops } from '@/map/journey'
import type { Item } from '@/api/trips'
import VoyageIcon from './VoyageIcon.vue'
const props = defineProps<{ items: Item[]; active: string; tab: string }>()
const emit = defineEmits<{
  (event: 'select', id: string): void
  (event: 'playing', value: boolean): void
}>()
const stops = computed(() =>
  props.items.filter(
    (item) =>
      item.status !== 'cancelled' &&
      displayedStops(item).some(
        ({ stop: s }) => s.lat != null && s.lng != null && (s.lat !== 0 || s.lng !== 0),
      ),
  ),
)
const index = computed(() => stops.value.findIndex((i) => i.id === props.active))
const playing = ref(false)
watch(playing, (v) => emit('playing', v), { flush: 'sync' })
let timer: ReturnType<typeof setTimeout> | undefined
let target = ''
function pause() {
  clearTimeout(timer)
  playing.value = false
  target = ''
}
function go(n: number) {
  const item = stops.value[n]
  if (!item) {
    pause()
    return
  }
  target = item.id
  emit('select', target)
}
function step(n: number) {
  pause()
  go(index.value + n)
}
function play() {
  if (playing.value) {
    pause()
    return
  }
  playing.value = true
  const start = index.value < 0 || index.value === stops.value.length - 1 ? 0 : index.value
  function visit(n: number) {
    go(n)
    if (!playing.value) return
    timer = setTimeout(() => visit(n + 1), 3200)
  }
  visit(start)
}
watch(
  () => props.active,
  (id) => {
    if (id !== target) pause()
  },
)
watch(() => props.tab, pause)
watch(() => props.items, pause)
onHide(pause)
onUnmounted(() => {
  pause()
  emit('playing', false)
})
// #ifdef H5
function hide() {
  if (document.hidden) pause()
}
document.addEventListener('visibilitychange', hide)
onUnmounted(() => document.removeEventListener('visibilitychange', hide))
// #endif
</script>
<template>
  <view v-if="stops.length > 1" class="player row">
    <button class="flat mini" :aria-label="playing ? '暂停巡览' : '巡览当天地点'" @tap="play">
      <VoyageIcon :name="playing ? 'pause' : 'play'" :size="15" />
      {{ playing ? '暂停' : '巡览' }}
    </button>
    <view class="track grow">
      <view class="fill" :style="{ width: ((index + 1) / stops.length) * 100 + '%' }" />
    </view>
    <text v-if="index >= 0" class="small count">{{ index + 1 }} / {{ stops.length }}</text>
    <button class="icon-btn" :disabled="index <= 0" aria-label="上一站" @tap="step(-1)">
      <VoyageIcon name="chevron-left" :size="16" />
    </button>
    <button class="icon-btn" :disabled="index === stops.length - 1" aria-label="下一站" @tap="step(1)">
      <VoyageIcon name="chevron-right" :size="16" />
    </button>
  </view>
</template>
<style scoped>
.player {
  border-top: 1px solid var(--line);
  padding-top: 5px;
  margin: 10px -4px -7px;
  gap: 3px;
}
.player button {
  width: 36px;
  height: 36px;
}
.player button.flat {
  width: auto;
  padding: 0 7px;
  gap: 5px;
}
.track,
.fill {
  height: 4px;
  border-radius: 3px;
  background: var(--light);
}
.fill {
  background: var(--teal);
  transition: width 0.3s;
}
.count {
  font-variant-numeric: tabular-nums;
  margin-left: 8px;
  font-size: 12px;
}
@media (max-width: 920px) {
  .player {
    margin: 0;
    padding: 0;
    gap: 2px;
    border: none;
  }
  .track,
  .player .icon-btn {
    display: none;
  }
  .player button.flat {
    padding: 0 3px;
    font-size: 13px;
  }
  .count {
    margin: 0 2px 0 6px;
  }
}
@media (min-width: 921px) {
  .player {
    margin: 0;
    border: 0;
    padding: 0;
    gap: 6px;
  }
  .player button.flat {
    background: var(--teal);
    color: white;
    border-radius: 22px;
    padding: 0 13px;
  }
}
@media (prefers-reduced-motion: reduce) {
  .fill {
    transition: none;
  }
}
</style>
