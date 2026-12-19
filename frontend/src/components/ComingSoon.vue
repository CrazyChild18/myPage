<script setup lang="ts">
defineProps<{
  mark: string
  title: string
  text: string
  hint?: string
}>()

function back() {
  uni.navigateBack()
}
</script>

<template>
  <view class="page coming-page">
    <view class="page-inner">
      <view class="vp-card coming-card">
        <text class="coming-mark">{{ mark }}</text>
        <text class="coming-title vp-title">{{ title }}</text>
        <text class="coming-text">{{ text }}</text>
        <text v-if="hint" class="coming-hint">{{ hint }}</text>
        <button class="vp-btn vp-btn--ghost coming-btn" @click="back">返回工作区</button>
      </view>
    </view>
  </view>
</template>

<style lang="scss" scoped>
.coming-page {
  padding-bottom: 80rpx;
}

.coming-card {
  margin-top: 40rpx;
  padding: 56rpx 36rpx;
  text-align: center;
}

.coming-mark {
  display: inline-flex;
  width: 108rpx;
  height: 108rpx;
  align-items: center;
  justify-content: center;
  border-radius: 50%;
  background: $vp-paper-deep;
  color: $vp-moss;
  font-size: 44rpx;
  font-weight: 700;
}

.coming-title {
  display: block;
  margin-top: 28rpx;
  font-size: 42rpx;
}

.coming-text {
  display: block;
  margin-top: 14rpx;
  color: $vp-muted;
  font-size: 26rpx;
  line-height: 1.8;
}

.coming-hint {
  display: block;
  margin-top: 16rpx;
  color: $vp-terracotta;
  font-size: 22rpx;
}

.coming-btn {
  margin-top: 36rpx;
  width: 100%;
}

@media (min-width: 1024px) {
  .coming-page .page-inner {
    max-width: 720px;
  }

  .coming-card {
    padding: 56px 48px;
  }
}
</style>
