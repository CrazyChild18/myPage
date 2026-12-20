<script setup lang="ts">
import { useAuthStore } from '@/stores/auth'
import VoyageIcon from './VoyageIcon.vue'
import { home } from '@/utils/ui'
defineProps<{ compact?: boolean; profile?: boolean; editing?: boolean }>()
defineEmits(['leave'])
const auth = useAuthStore()
function goProfile() {
  uni.navigateTo({ url: '/pages/profile/index' })
}
</script>
<template>
  <view class="topbar">
    <view class="spread nav-content" :class="compact ? 'wide' : 'container'">
      <button
        class="brand"
        :class="{ desktop: compact }"
        aria-label="VoyagePlanner 首页"
        @tap="editing ? $emit('leave') : home()"
      >
        <view class="symbol center"><VoyageIcon name="navigation" :size="23" /></view>
        <text class="wordmark" :class="compact ? 'desktop' : ''">
          Voyage
          <text class="accent">Planner</text>
        </text>
      </button>
      <view v-if="!compact" class="nav-links desktop">
        <button :class="!profile ? 'on' : ''" @tap="home">我的行程</button>
        <button :class="profile ? 'on' : ''" @tap="goProfile">个人资料</button>
      </view>
      <view class="grow"><slot /></view>
      <view v-if="!editing" class="row user">
        <button class="profile" :class="compact ? 'desktop' : ''" aria-label="个人资料" @tap="goProfile">
          <view class="avatar">{{ auth.displayName.slice(0, 1) }}</view>
          <view class="desktop"><VoyageIcon name="chevron-down" :size="15" /></view>
        </button>
      </view>
    </view>
  </view>
</template>
<style scoped lang="scss">
.topbar {
  padding-top: var(--status-bar-height, 0);
  background: white;
  border-bottom: 1px solid var(--line);
}
.nav-content {
  height: var(--nav);
  gap: 24px;
}
.wide {
  padding: 0 25px;
}
.brand,
.profile {
  padding: 0;
  gap: 9px;
}
.brand:hover,
.profile:hover,
.nav-links button:hover {
  background: none !important;
}
.symbol {
  width: 36px;
  height: 36px;
  background: #166450;
  color: white;
  border-radius: 12px 12px 12px 3px;
}
.wordmark {
  font:
    700 21px/1.1 'Avenir Next',
    'Helvetica Neue',
    sans-serif;
  letter-spacing: -1px;
}
.accent {
  color: var(--teal);
}
.nav-links {
  display: flex;
  margin-left: 26px;
  height: 100%;
  gap: 26px;
}
.nav-links button {
  height: 100%;
  border-radius: 0;
  padding: 0 4px;
  color: var(--soft);
  font-size: 15px;
}
.nav-links .on {
  color: var(--teal);
  border-bottom: 3px solid var(--teal);
  padding-top: 2px;
}
@media (max-width: 700px) {
  .nav-content {
    gap: 6px;
  }
  .wordmark {
    font-size: 18px;
  }
  .symbol {
    width: 32px;
    height: 32px;
  }
  .user {
    gap: 8px;
  }
  .wide {
    padding: 0 12px;
  }
}
@media (min-width: 701px) and (max-width: 920px) {
  .wide .wordmark {
    display: none !important;
  }
  .wide {
    gap: 10px;
    padding: 0 14px;
  }
}
@media (max-width: 350px) {
  .wordmark {
    font-size: 16px;
  }
  .brand,
  .user {
    gap: 5px;
  }
}
/* #ifdef MP-WEIXIN */
.topbar {
  padding-top: calc(var(--status-bar-height) + 39px);
}
/* #endif */
@media (min-width: 921px) and (max-width: 1299px) {
  .wide .wordmark {
    display: none;
  }
}

/* #ifdef H5 */
@media (min-width: 921px) {
  .topbar {
    background: var(--glass);
    backdrop-filter: var(--glass-filter);
    border-color: var(--hairline);
  }
  .nav-links {
    margin-left: 18px;
    align-items: center;
    background: var(--control);
    padding: 3px;
    height: 40px;
    border-radius: var(--pill);
    gap: 1px;
  }
  .nav-links button {
    padding: 0 18px;
    border-radius: var(--pill);
    font-size: 14px;
  }
  .nav-links .on {
    border: none;
    background: white;
    box-shadow: 0 1px 5px #14271c18;
  }
  .profile {
    gap: 6px;
    padding: 0 8px 0 3px;
    border-radius: var(--pill);
  }
  .profile:hover {
    background: var(--control) !important;
  }
  .wide .user {
    gap: 0;
  }
  .wide {
    gap: 16px;
  }
}
/* #endif */
</style>
