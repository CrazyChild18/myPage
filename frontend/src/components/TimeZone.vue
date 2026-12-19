<script setup lang="ts">
import { computed, ref } from 'vue'
import VoyageIcon from './VoyageIcon.vue'
const props = defineProps<{ modelValue: string; disabled?: boolean }>()
const emit = defineEmits<{ (e: 'update:modelValue', value: string): void }>()
const custom = computed({
  get: () => props.modelValue,
  set: (v: string) => emit('update:modelValue', v),
})
const zones = [
  ['北京 / 上海', 'Asia/Shanghai'],
  ['香港', 'Asia/Hong_Kong'],
  ['台北', 'Asia/Taipei'],
  ['东京', 'Asia/Tokyo'],
  ['首尔', 'Asia/Seoul'],
  ['曼谷', 'Asia/Bangkok'],
  ['新加坡', 'Asia/Singapore'],
  ['吉隆坡', 'Asia/Kuala_Lumpur'],
  ['河内', 'Asia/Ho_Chi_Minh'],
  ['巴厘岛', 'Asia/Makassar'],
  ['迪拜', 'Asia/Dubai'],
  ['马累', 'Indian/Maldives'],
  ['雷克雅未克', 'Atlantic/Reykjavik'],
  ['伦敦', 'Europe/London'],
  ['巴黎', 'Europe/Paris'],
  ['罗马', 'Europe/Rome'],
  ['柏林', 'Europe/Berlin'],
  ['苏黎世', 'Europe/Zurich'],
  ['马德里', 'Europe/Madrid'],
  ['赫尔辛基', 'Europe/Helsinki'],
  ['伊斯坦布尔', 'Europe/Istanbul'],
  ['莫斯科', 'Europe/Moscow'],
  ['开罗', 'Africa/Cairo'],
  ['内罗毕', 'Africa/Nairobi'],
  ['纽约', 'America/New_York'],
  ['洛杉矶', 'America/Los_Angeles'],
  ['芝加哥', 'America/Chicago'],
  ['温哥华', 'America/Vancouver'],
  ['多伦多', 'America/Toronto'],
  ['利马', 'America/Lima'],
  ['圣保罗', 'America/Sao_Paulo'],
  ['悉尼', 'Australia/Sydney'],
  ['墨尔本', 'Australia/Melbourne'],
  ['奥克兰', 'Pacific/Auckland'],
  ['夏威夷', 'Pacific/Honolulu'],
  ['协调世界时', 'UTC'],
]
const index = computed(() => zones.findIndex((z) => z[1] === props.modelValue))
const options = [...zones.map((z) => z[0]), '手动填写']
const manual = ref(false)
function choose(i: number) {
  manual.value = i === zones.length
  if (!manual.value) emit('update:modelValue', zones[i][1])
}
</script>
<template>
  <view>
    <picker
      :range="options"
      :value="index < 0 ? zones.length : index"
      :disabled="!!disabled"
      @change="choose(Number($event.detail.value))"
    >
      <view class="field spread">
        <text class="truncate">{{ manual || index < 0 ? '手动填写' : options[index] }}</text>
        <VoyageIcon name="chevron-down" :size="15" />
      </view>
    </picker>
    <input
      v-if="manual || index < 0"
      style="margin-top: 6px"
      type="text"
      class="field"
      :disabled="disabled"
      v-model="custom"
      placeholder="Asia/Tokyo"
    />
  </view>
</template>
