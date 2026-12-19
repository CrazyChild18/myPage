<script setup lang="ts">
import { onLaunch } from '@dcloudio/uni-app'
import { useAuthStore } from '@/stores/auth'

onLaunch(() => {
  const auth = useAuthStore()
  auth.restore()
})
</script>

<style lang="scss">
page {
  background: $vp-paper;
  color: $vp-ink;
  font-family: 'PingFang SC', 'HarmonyOS Sans', 'Microsoft YaHei', sans-serif;
  font-size: 28rpx;
  line-height: 1.6;
}

view,
text,
scroll-view,
button,
input,
textarea {
  box-sizing: border-box;
}

button::after {
  border: none;
}

.page {
  min-height: 100vh;
  background: $vp-paper;
}

.page-inner {
  max-width: 1440px;
  margin: 0 auto;
  padding: 24rpx;
}

@media (min-width: 1024px) {
  .page-inner {
    padding: 32px 48px;
  }
}

.vp-card {
  background: $vp-card;
  border: 1px solid $vp-line;
  border-radius: 20rpx;
  box-shadow: $vp-shadow;
}

.vp-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-height: 80rpx;
  padding: 0 32rpx;
  border-radius: 16rpx;
  background: $vp-moss;
  color: #fff;
  font-weight: 600;
}

.vp-btn--ghost {
  background: transparent;
  color: $vp-moss;
  border: 1px solid $vp-moss;
}

.vp-btn--muted {
  background: $vp-line;
  color: $vp-ink;
}

.vp-btn[disabled] {
  opacity: 0.5;
}

.vp-muted {
  color: $vp-muted;
}

.vp-title {
  font-family: 'Songti SC', 'Noto Serif SC', 'STSong', serif;
  font-weight: 700;
  letter-spacing: 0.02em;
}
</style>
