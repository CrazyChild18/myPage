<script setup lang="ts">
import { reactive, ref } from 'vue'
import { onLoad, onShow } from '@dcloudio/uni-app'
import { useAuthStore } from '@/stores/auth'

const auth = useAuthStore()
const form = reactive({ username: '', password: '' })
const submitting = ref(false)
const message = ref('')

onLoad((query) => {
  if (query?.username) form.username = String(query.username)
})

onShow(async () => {
  await auth.restore()
  if (auth.isLoggedIn) {
    uni.switchTab({ url: '/pages/home/index' })
  }
})

async function submit() {
  message.value = ''
  if (!form.username.trim() || !form.password) {
    message.value = '请输入用户名和密码'
    return
  }
  submitting.value = true
  try {
    await auth.login(form.username, form.password)
    uni.switchTab({ url: '/pages/home/index' })
  } catch (error) {
    message.value = error instanceof Error ? error.message : '登录失败，请稍后再试'
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <view class="login-page">
    <view class="login-orb login-orb--one" />
    <view class="login-orb login-orb--two" />

    <view class="login-inner">
      <view class="brand">
        <text class="brand-kicker">VOYAGE PLANNER</text>
        <text class="brand-title vp-title">旅途收藏夹</text>
        <text class="brand-sub">把想去的地方，慢慢排成一段旅程。</text>
      </view>

      <view class="vp-card login-card">
        <view class="login-card-head">
          <text class="login-card-title">登录</text>
          <text class="login-card-hint">继续整理你的旅行</text>
        </view>

        <view class="field">
          <text class="field-label">用户名</text>
          <input
            v-model="form.username"
            class="field-input"
            placeholder="请输入用户名"
            placeholder-class="field-placeholder"
            confirm-type="next"
          />
        </view>

        <view class="field">
          <text class="field-label">密码</text>
          <input
            v-model="form.password"
            class="field-input"
            password
            placeholder="请输入密码"
            placeholder-class="field-placeholder"
            confirm-type="done"
            @confirm="submit"
          />
        </view>

        <text v-if="message" class="login-error">{{ message }}</text>

        <button class="vp-btn login-submit" :disabled="submitting" :loading="submitting" @click="submit">
          {{ submitting ? '正在登录…' : '进入旅途' }}
        </button>

        <text class="login-foot">账号由管理员在「账号管理」中创建。</text>
      </view>
    </view>
  </view>
</template>

<style lang="scss" scoped>
.login-page {
  position: relative;
  min-height: 100vh;
  overflow: hidden;
  background:
    radial-gradient(circle at 15% 10%, rgba(232, 184, 74, 0.22), transparent 28%),
    radial-gradient(circle at 88% 82%, rgba(201, 107, 74, 0.18), transparent 30%),
    $vp-paper;
}

.login-orb {
  position: absolute;
  border-radius: 999rpx;
  border: 1px solid rgba(91, 111, 78, 0.18);
}

.login-orb--one {
  width: 420rpx;
  height: 420rpx;
  top: -160rpx;
  right: -120rpx;
}

.login-orb--two {
  width: 300rpx;
  height: 300rpx;
  bottom: -110rpx;
  left: -90rpx;
  border-color: rgba(201, 107, 74, 0.2);
}

.login-inner {
  position: relative;
  z-index: 1;
  min-height: 100vh;
  padding: 140rpx 40rpx 80rpx;
  display: flex;
  flex-direction: column;
  justify-content: center;
}

.brand {
  display: flex;
  flex-direction: column;
  margin-bottom: 56rpx;
}

.brand-kicker {
  font-size: 20rpx;
  letter-spacing: 6rpx;
  color: $vp-moss;
  font-weight: 600;
}

.brand-title {
  margin-top: 14rpx;
  font-size: 68rpx;
  line-height: 1.1;
  color: $vp-ink;
}

.brand-sub {
  margin-top: 18rpx;
  color: $vp-muted;
  font-size: 26rpx;
}

.login-card {
  padding: 44rpx 32rpx 36rpx;
}

.login-card-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  margin-bottom: 34rpx;
}

.login-card-title {
  font-size: 36rpx;
  font-weight: 700;
  color: $vp-ink;
}

.login-card-hint {
  font-size: 22rpx;
  color: $vp-muted;
}

.field {
  margin-bottom: 28rpx;
}

.field-label {
  display: block;
  margin-bottom: 14rpx;
  font-size: 24rpx;
  color: $vp-muted;
}

.field-input {
  width: 100%;
  height: 92rpx;
  padding: 0 26rpx;
  border: 1px solid $vp-line;
  border-radius: 16rpx;
  background: rgba(255, 255, 255, 0.55);
  color: $vp-ink;
  font-size: 30rpx;
}

.field-placeholder {
  color: #a9a092;
}

.login-error {
  display: block;
  margin: -4rpx 0 20rpx;
  color: $vp-danger;
  font-size: 24rpx;
}

.login-submit {
  width: 100%;
  margin-top: 8rpx;
}

.login-foot {
  display: block;
  margin-top: 28rpx;
  text-align: center;
  font-size: 22rpx;
  color: $vp-muted;
}

@media (min-width: 1024px) {
  .login-inner {
    max-width: 480px;
    margin: 0 auto;
    padding-top: 80px;
  }

  .login-card {
    padding: 40px 36px 32px;
  }
}
</style>
