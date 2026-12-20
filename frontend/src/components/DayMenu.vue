<script setup lang="ts">
import { computed, ref, onMounted, onUnmounted, nextTick } from 'vue'
import VoyageIcon from './VoyageIcon.vue'
import { menuPosition } from '@/utils/menu'

const props = defineProps<{
  anchor: { left: number; top: number; bottom: number }
  choices: { value: string; label: string; hint: string }[]
  current: string
}>()
const emit = defineEmits<{ (e: 'select', value: string): void; (e: 'close'): void }>()
const win = uni.getWindowInfo()
const menu = computed(() => menuPosition(props.anchor, win, props.choices.length))
const keyboardFocus = ref(false)
const cursor = ref(
  Math.max(
    0,
    props.choices.findIndex((d) => d.value === props.current),
  ),
)
const first = Math.max(0, cursor.value - 2)
function pick(i: number) {
  emit('select', props.choices[i].value)
}
// #ifdef H5
const anchor = document.getElementById('choose-day')
function focus() {
  const row = document.getElementById('day-choice-' + cursor.value)
  row?.focus({ preventScroll: true })
  row?.scrollIntoView({ block: 'nearest' })
}
function keyboard(e: KeyboardEvent) {
  keyboardFocus.value = true
  const n = props.choices.length
  switch (e.key) {
    case 'Escape':
    case 'Tab':
      emit('close')
      break
    case 'Enter':
    case ' ':
      pick(cursor.value)
      break
    case 'ArrowDown':
      cursor.value = (cursor.value + 1) % n
      break
    case 'ArrowUp':
      cursor.value = (cursor.value + n - 1) % n
      break
    case 'Home':
      cursor.value = 0
      break
    case 'End':
      cursor.value = n - 1
      break
    default:
      return
  }
  e.preventDefault()
  e.stopPropagation()
  nextTick(focus)
}
onMounted(() => {
  document.addEventListener('keydown', keyboard, true)
  nextTick(focus)
})
onUnmounted(() => {
  document.removeEventListener('keydown', keyboard, true)
  anchor?.focus({ preventScroll: true })
})
// #endif
</script>
<template>
  <view class="dismiss" @tap.self="emit('close')" @touchmove.self.stop.prevent>
    <view
      class="day-menu"
      :class="{ keyboardFocus }"
      role="menu"
      aria-label="选择日期"
      :style="{
        left: menu.left + 'px',
        top: menu.top + 'px',
        width: menu.width + 'px',
        transformOrigin: menu.above ? 'bottom left' : 'top left',
      }"
      @tap.stop
    >
      <scroll-view
        scroll-y
        class="day-list"
        :style="{ height: menu.height + 'px' }"
        :scroll-into-view="'day-choice-' + first"
      >
        <button
          v-for="(d, i) in choices"
          :key="d.value || 'all'"
          :id="'day-choice-' + i"
          class="choice"
          role="menuitemradio"
          :aria-checked="current === d.value"
          :tabindex="cursor === i ? 0 : -1"
          :class="{ selected: current === d.value, special: !d.hint }"
          @focus="cursor = i"
          @tap="pick(i)"
        >
          <VoyageIcon v-if="!d.hint" :name="d.value ? 'clock' : 'calendar-days'" :size="16" />
          <text class="name">{{ d.label }}</text>
          <text class="hint grow">{{ d.hint }}</text>
          <VoyageIcon v-if="current === d.value" name="check" :size="17" />
        </button>
      </scroll-view>
    </view>
  </view>
</template>
<style scoped>
.dismiss {
  position: fixed;
  inset: 0;
  z-index: 165;
}
.day-menu {
  position: absolute;
  padding: 5px;
  border-radius: 20px;
  border: 1px solid #ffffffea;
  background: #fffffff5;
  backdrop-filter: blur(24px) saturate(155%);
  box-shadow:
    0 12px 38px #102b2126,
    0 2px 8px #102b2110,
    0 0 0 1px #173a3012;
  animation: open-menu 0.16s ease-out;
}
.day-list {
  overscroll-behavior: contain;
}
.choice {
  display: flex;
  width: 100%;
  height: 44px;
  padding: 0 12px;
  font-size: 14px;
  text-align: left;
  border-radius: 14px;
  gap: 10px;
}
.name {
  font-weight: 600;
  min-width: 59px;
}
.hint {
  font-size: 13px;
  font-weight: 450;
  color: var(--soft);
}
.special {
  justify-content: flex-start;
  gap: 8px;
  color: var(--soft);
}
.selected {
  background: var(--light);
  color: var(--teal);
}
.selected .hint {
  color: inherit;
}
.choice:focus-visible {
  outline: none;
}
.keyboardFocus .choice:focus-visible {
  outline: 2px solid var(--teal);
  outline-offset: -2px;
}
@keyframes open-menu {
  from {
    opacity: 0;
    transform: scale(0.965);
  }
}
@media (prefers-reduced-motion: reduce) {
  .day-menu {
    animation: none;
  }
}
@media (prefers-reduced-transparency: reduce) {
  .day-menu {
    background: white;
    backdrop-filter: none;
  }
}
</style>
