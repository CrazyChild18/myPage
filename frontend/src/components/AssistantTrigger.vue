<script setup lang="ts">
import VoyageIcon from './VoyageIcon.vue'
defineOptions({ options: { virtualHost: true } })
defineEmits(['open'])
</script>
<template>
  <button class="assistant-trigger" aria-label="打开旅行助手" @tap="$emit('open')">
    <VoyageIcon name="sparkles" :size="20" />
  </button>
</template>
<style scoped>
.assistant-trigger {
  display: none;
}
@media (max-width: 920px) {
  .assistant-trigger {
    display: flex;
    width: 38px;
    height: 38px;
    padding: 0;
    border-radius: 50%;
    color: var(--teal);
    background: var(--light);
    margin-left: auto;
  }
}
</style>
