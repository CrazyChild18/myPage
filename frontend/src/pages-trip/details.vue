<script setup lang="ts">
// Keep bookmarked links and earlier shared attachment URLs working.
import { onLoad } from '@dcloudio/uni-app'
import { legacySection } from '@/stores/sections'
import { open } from '@/utils/ui'
onLoad((opt) => {
  const section = legacySection(opt?.tab)
  const owner = section === 'attachments' && opt?.owner ? '&owner=' + encodeURIComponent(opt.owner) : ''
  open('workspace', decodeURIComponent(String(opt?.slug || '')), '&section=' + section + owner, true)
})
</script>
<template><view class="empty">正在打开行程…</view></template>
