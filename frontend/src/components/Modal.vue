<script setup lang="ts">
import { onMounted, onUnmounted } from 'vue'
import VoyageIcon from './VoyageIcon.vue'
defineProps<{ title: string }>()
const emit = defineEmits(['close'])
// #ifdef H5
function escape(e: KeyboardEvent) {
  if (e.key === 'Escape' && !document.querySelector('uni-modal,.uni-picker-toggle')) emit('close')
}
onMounted(() => document.addEventListener('keydown', escape))
onUnmounted(() => document.removeEventListener('keydown', escape))
// #endif
</script>
<template>
  <view class="modal-shade" @tap.self="$emit('close')">
    <view class="modal-sheet" role="dialog" aria-modal="true" :aria-label="title" @tap.stop>
      <view class="spread modal-head">
        <text class="heading">{{ title }}</text>
        <button class="icon-btn" aria-label="关闭" @tap="$emit('close')">
          <VoyageIcon name="x" :size="22" />
        </button>
      </view>
      <slot />
    </view>
  </view>
</template>
