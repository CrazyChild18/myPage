<script setup lang="ts">
import { ref, onUnmounted } from 'vue'
defineProps<{ value: string; disabled?: boolean; start?: string; end?: string }>()
const emit = defineEmits<{ (e: 'change', v: string): void }>()
const desktop = ref(false)
// #ifdef H5
// uni-h5 5.39 changes date controls at this breakpoint. Recreate the picker
// when crossing it so an unstyled native fallback cannot replace the wheel.
const screen = matchMedia('(min-width: 500px) and (min-height: 500px)')
const resize = () => {
  desktop.value = screen.matches
}
resize()
screen.addEventListener('change', resize)
onUnmounted(() => screen.removeEventListener('change', resize))
// #endif
</script>
<template>
  <picker
    :key="desktop ? 1 : 0"
    mode="date"
    :value="value"
    :disabled="!!disabled"
    :start="start || '1900-01-01'"
    :end="end || '2120-12-31'"
    @change="emit('change', $event.detail.value)"
  >
    <slot />
  </picker>
</template>
