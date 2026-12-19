<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted } from 'vue'
import type { TripSummary } from '@/api/trips'
import { cover } from '@/utils/ui'
import { formatDateRange } from '@/utils/format'
import VoyageIcon from './VoyageIcon.vue'
import type { mountGlobe } from '@/map/globe'
const props = defineProps<{ trips: TripSummary[] }>()
const emit = defineEmits<{ (e: 'close'): void; (e: 'visit', trip: TripSummary): void }>()
const pins = props.trips.flatMap((t) => (t.anchor ? [{ id: t.id, point: t.anchor }] : []))
const id = ref(pins[0]?.id || props.trips[0].id)
const trip = computed(() => props.trips.find((t) => t.id === id.value) || props.trips[0])
const canvasId = 'sphere-' + Date.now()
const label = ref('正在展开地球…')
const coord = computed(() => {
  const [x, y] = trip.value.anchor || []
  if (x == null || y == null) return '还没有地点坐标'
  return (
    Math.abs(y).toFixed(2) +
    '° ' +
    (y < 0 ? 'S' : 'N') +
    '   ' +
    Math.abs(x).toFixed(2) +
    '° ' +
    (x < 0 ? 'W' : 'E')
  )
})
let sphere: ReturnType<typeof mountGlobe> | undefined
function select(next: string) {
  id.value = next
  sphere?.focus(next)
}
function closeOnEscape(e: KeyboardEvent) {
  if (e.key === 'Escape') emit('close')
}
onMounted(async () => {
  document.addEventListener('keydown', closeOnEscape)
  try {
    const { mountGlobe } = await import('@/map/globe')
    const holder = document.getElementById(canvasId)
    if (!holder) return
    sphere = mountGlobe(holder, pins, select)
    sphere.focus(id.value, false)
    label.value = ''
  } catch {
    label.value = '暂时无法显示地球，请在列表选择旅行'
  }
})
onUnmounted(() => {
  document.removeEventListener('keydown', closeOnEscape)
  sphere?.destroy()
})
</script>
<template>
  <view class="backdrop" @tap.self="emit('close')">
    <view role="dialog" aria-label="旅行星球" aria-modal="true" class="atlas">
      <view class="sky">
        <view class="spread mast">
          <view class="row">
            <VoyageIcon name="globe" :size="22" />
            <text class="heading serif">旅行星球</text>
          </view>
          <button class="icon-btn" aria-label="关闭旅行星球" @tap="emit('close')">
            <VoyageIcon name="x" :size="21" />
          </button>
        </view>
        <view :id="canvasId" class="earth" aria-hidden="true" />
        <view v-if="label" class="hint">{{ label }}</view>
        <view class="legend spread">
          <view class="row">
            <button
              class="icon-btn"
              aria-label="重新定位"
              :disabled="!trip.anchor"
              @tap="select(trip.id)"
            >
              <VoyageIcon name="locate-fixed" />
            </button>
            <text>{{ coord }}</text>
          </view>
          <text class="desktop">拖动旋转 · 点选旅程</text>
        </view>
      </view>
      <view class="selection">
        <view class="preview">
          <image mode="aspectFill" :src="cover(trip)" />
          <view class="caption">
            <text class="heading serif truncate">{{ trip.title }}</text>
            <text>{{ formatDateRange(trip.start_date, trip.end_date) }}</text>
          </view>
        </view>
        <view class="small guide">
          已定位 {{ pins.length }} / {{ trips.length }} 趟 · 按首个有坐标的地点标记
        </view>
        <view class="places">
          <button
            v-for="t in trips"
            :key="t.id"
            :class="['place', { active: id === t.id }]"
            @tap="select(t.id)"
          >
            <VoyageIcon :name="t.anchor ? 'map-pin' : 'calendar-days'" :size="16" />
            <text class="grow truncate">{{ t.title }}</text>
            <text class="year">{{ t.start_date?.slice(0, 4) || '待定' }}</text>
          </button>
        </view>
        <button class="primary" @tap="emit('visit', trip)">
          打开行程
          <VoyageIcon name="arrow-right" />
        </button>
      </view>
    </view>
  </view>
</template>
<style scoped lang="scss">
.backdrop {
  position: fixed;
  inset: 0;
  background: #00181099;
  z-index: 150;
  display: grid;
  place-items: center;
  overscroll-behavior: contain;
  overflow: auto;
  backdrop-filter: blur(6px);
}
.atlas {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 327px;
  width: min(95vw, 1010px);
  height: min(86vh, 610px);
  border-radius: 24px;
  overflow: hidden;
  box-shadow: 0 28px 90px #00181442;
  background: white;
}
.sky {
  color: #fff;
  position: relative;
  background: radial-gradient(ellipse at 35% 25%, #1c4a48, #0a252b 74%);
  overflow: hidden;
}
.sky:before {
  content: '';
  position: absolute;
  inset: 0;
  opacity: 0.38;
  background-image:
    radial-gradient(1px 1px at 8% 5%, #fff, transparent),
    radial-gradient(1px 1px at 33% 68%, #fff, transparent),
    radial-gradient(1.5px 1.5px at 81% 31%, #fff, transparent);
  background-size:
    117px 115px,
    137px 209px,
    213px 197px;
}
.earth {
  position: absolute;
  inset: 6% 0;
}
.mast,
.legend {
  position: absolute;
  left: 22px;
  right: 22px;
  z-index: 2;
}
.mast {
  top: 15px;
}
.legend {
  bottom: 15px;
  font-size: 12px;
  color: #d3e9df;
  letter-spacing: 1px;
}
.legend .row {
  font-family: monospace;
  white-space: pre;
}
.hint {
  position: absolute;
  top: 46%;
  left: 10%;
  right: 10%;
  text-align: center;
  font-size: 14px;
}
.icon-btn,
.icon-btn:hover {
  background: #ffffff1f !important;
}
.selection {
  padding: 22px;
  display: flex;
  flex-direction: column;
  min-height: 0;
  gap: 13px;
}
.preview {
  position: relative;
  border-radius: 13px;
  overflow: hidden;
  height: 30%;
  min-height: 95px;
  background: #0d332c;
  color: #fff;
}
.preview image {
  width: 100%;
  height: 100%;
}
.caption {
  position: absolute;
  inset: 0;
  background: linear-gradient(transparent, #051816cb);
  padding: 16px;
  display: flex;
  flex-direction: column;
  justify-content: flex-end;
  font-size: 12px;
}
.guide {
  font-size: 12px;
}
.places {
  overflow: auto;
  overscroll-behavior: contain;
  flex: 1;
}
.place {
  width: 100%;
  text-align: left;
  justify-content: flex-start;
  padding: 0 10px;
  gap: 10px;
  height: 46px;
}
.year {
  font-size: 12px;
  opacity: 0.68;
}
@media (max-width: 760px) {
  .atlas {
    display: flex;
    flex-direction: column;
    height: 94vh;
    height: 94dvh;
    border-radius: 17px;
    width: 94vw;
  }
  .sky {
    height: 49%;
    flex: none;
  }
  .mast,
  .legend {
    left: 14px;
    right: 14px;
  }
  .mast {
    top: 9px;
  }
  .legend {
    bottom: 8px;
  }
  .earth {
    inset: 8% 0;
  }
  .selection {
    padding: 12px 16px;
    gap: 8px;
    flex: 1;
  }
  .preview {
    min-height: 70px;
  }
  .caption {
    padding: 8px 14px;
  }
  .place {
    height: 41px;
  }
}
</style>
