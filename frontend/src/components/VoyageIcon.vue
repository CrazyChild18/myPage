<script setup lang="ts">
import { computed } from 'vue'
import { icons } from './icons'
const props = withDefaults(defineProps<{ name: string; size?: number; color?: string }>(), {
  size: 18,
  color: '',
})
const css = computed(() => {
  const svg =
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="black" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round">' +
    (icons[props.name] || '') +
    '</svg>'
  const mask = 'url("data:image/svg+xml,' + encodeURIComponent(svg) + '") center/contain no-repeat'
  return {
    width: props.size + 'px',
    height: props.size + 'px',
    color: props.color || 'inherit',
    backgroundColor: 'currentColor',
    WebkitMask: mask,
    mask,
    flexShrink: 0,
    display: 'inline-block',
    verticalAlign: 'middle',
  }
})
</script>
<template><view aria-hidden="true" :style="css" /></template>
