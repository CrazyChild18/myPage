<script setup lang="ts">
import { ref, provide } from 'vue'
import { onLoad } from '@dcloudio/uni-app'
import { useTrip, writerKey } from '@/stores/trip'
import { back, open } from '@/utils/ui'
import Topbar from '@/components/Topbar.vue'
import VoyageIcon from '@/components/VoyageIcon.vue'
import Assistant from '@/components/Assistant.vue'
import Expenses from '@/components/Expenses.vue'
import Checklist from '@/components/Checklist.vue'
import Attachments from '@/components/Attachments.vue'
const tab = ref(0),
  owner = ref(''),
  frozen = ref(false),
  assistant = ref<InstanceType<typeof Assistant>>()
const { trip, slug, error, canEdit, reload, busy, write } = useTrip(() => frozen.value)
onLoad((opt) => {
  tab.value = Number(opt?.tab || 0)
  owner.value = String(opt?.owner || '')
})
provide(writerKey, write)
function selectTab(i: number) {
  tab.value = i
  frozen.value = false
}
</script>
<template>
  <view>
    <Topbar compact @ask="assistant?.show()">
      <view class="row">
        <button class="icon-btn" @tap="back" aria-label="返回行程">
          <VoyageIcon name="arrow-left" />
        </button>
        <text class="subhead grow truncate">{{ trip?.title }}</text>
        <button class="flat desktop" @tap="open('settings', slug)">
          <VoyageIcon name="users" />
          成员
        </button>
      </view>
    </Topbar>
    <view class="container details">
      <view class="spread detail-head">
        <view class="segments">
          <button
            v-for="(label, i) in ['费用', '清单', '附件']"
            :key="i"
            :class="{ chosen: tab === i }"
            @tap="selectTab(i)"
          >
            <VoyageIcon :name="['wallet', 'list-checks', 'paperclip'][i]" :size="16" />
            {{ label }}
          </button>
        </view>
        <button class="icon-btn" :disabled="busy" aria-label="刷新" @tap="reload()">
          <VoyageIcon name="refresh-cw" />
        </button>
      </view>
      <view v-if="error" class="error">{{ error }}</view>
      <template v-if="trip">
        <Expenses
          v-if="tab === 0"
          :trip="trip"
          :can-edit="canEdit"
          :busy="busy"
          @freeze="frozen = $event"
        />
        <Checklist
          v-if="tab === 1"
          :trip="trip"
          :can-edit="canEdit"
          :busy="busy"
          @freeze="frozen = $event"
        />
        <Attachments
          v-if="tab === 2"
          :trip="trip"
          :can-edit="canEdit"
          :busy="busy"
          :initial-owner="owner"
          @refresh="reload()"
          @freeze="frozen = $event"
        />
        <Assistant ref="assistant" :trip="trip" :editing="frozen" @refresh="reload()" />
      </template>
    </view>
  </view>
</template>
<style scoped>
.details {
  padding-bottom: 100px;
}
.detail-head {
  margin: 22px 0;
}
.segments button {
  min-width: 90px;
}
@media (max-width: 700px) {
  .segments button {
    min-width: 0;
  }
  .detail-head {
    margin: 14px 0;
  }
}
</style>
