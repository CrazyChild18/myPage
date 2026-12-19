<script setup lang="ts">
import { reactive, ref } from 'vue'
import { onShow } from '@dcloudio/uni-app'
import VoyageIcon from '@/components/VoyageIcon.vue'
import { useAuthStore } from '@/stores/auth'
import { home } from '@/utils/ui'
const auth = useAuthStore(),
  form = reactive({ username: '', password: '' }),
  reveal = ref(false)
onShow(async () => {
  await auth.restore(true)
  if (auth.isLoggedIn) home()
})
async function submit() {
  if (auth.loading) return
  if (!form.username.trim() || !form.password) {
    auth.error = '请输入用户名和密码'
    return
  }
  try {
    await auth.login(form.username, form.password)
    home()
  } catch {
    /* Pinia exposes the error inline */
  }
}
</script>
<template>
  <view class="login">
    <view class="landscape">
      <image class="photo" src="/static/iceland.jpg" mode="aspectFill" />
      <view class="shade" />
      <view class="brand row">
        <view class="logo center"><VoyageIcon name="navigation" :size="24" /></view>
        VoyagePlanner
      </view>
      <view class="caption">
        <view class="eyebrow line">
          <VoyageIcon name="map-pin" :size="15" />
          冰岛 · 塞里雅兰瀑布
        </view>
        <view class="serif slogan">
          沿途的每一站，
          <br />
          都值得期待。
        </view>
      </view>
    </view>
    <view class="sign center">
      <view class="form">
        <view class="kicker row">
          <VoyageIcon name="plane" :size="19" />
          VOYAGE PLANNER
        </view>
        <view class="intro">
          <view class="serif">欢迎回来</view>
          <text class="muted">登录后，继续规划你的下一趟旅行。</text>
        </view>
        <view>
          <text class="label">用户名</text>
          <view class="field row">
            <VoyageIcon name="user-round" color="#6b8278" />
            <input v-model="form.username" placeholder="输入用户名" confirm-type="next" />
          </view>
        </view>
        <view>
          <text class="label">密码</text>
          <view class="field row">
            <VoyageIcon name="lock-keyhole" color="#6b8278" />
            <input
              v-model="form.password"
              :password="!reveal"
              placeholder="输入密码"
              confirm-type="done"
              @confirm="submit"
            />
            <button class="icon-btn" aria-label="显示或隐藏密码" @tap="reveal = !reveal">
              <VoyageIcon :name="reveal ? 'eye-off' : 'eye'" />
            </button>
          </view>
        </view>
        <view v-if="auth.error" class="error">{{ auth.error }}</view>
        <button class="primary" :disabled="auth.loading" @tap="submit">
          {{ auth.loading ? '正在登录…' : '登录' }}
          <VoyageIcon name="arrow-right" />
        </button>
        <view class="small center">账号由管理员创建，忘记密码请联系管理员。</view>
      </view>
    </view>
  </view>
</template>
<style scoped lang="scss">
.login {
  display: grid;
  grid-template-columns: 55% 45%;
  min-height: 100vh;
  background: #fff;
}
.landscape {
  position: relative;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  padding: 48px 8% 80px;
  color: white;
}
.photo,
.shade {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
}
.shade {
  background: linear-gradient(#082d2670, transparent 40%, #09241fd6);
}
.brand,
.caption {
  position: relative;
}
.logo {
  border-radius: 13px 13px 13px 3px;
  background: white;
  color: var(--teal);
  width: 42px;
  height: 42px;
}
.brand {
  font-size: 24px;
  letter-spacing: -1px;
  font-weight: 700;
}
.slogan {
  font-size: clamp(34px, 3.8vw, 62px);
  line-height: 1.36;
  margin-top: 20px;
  letter-spacing: 2px;
}
.sign {
  padding: 40px 26px;
}
.form {
  width: 100%;
  max-width: 372px;
  gap: 22px;
}
.intro {
  margin: 4px 0 13px;
}
.intro .serif {
  font-size: 36px;
  margin-bottom: 4px;
}
.primary {
  height: 50px;
  margin-top: 5px;
  font-size: 16px;
}
.field {
  height: 50px;
}
@media (max-width: 800px) {
  .login {
    display: block;
  }
  .landscape {
    height: 32vh;
    min-height: 200px;
    padding: calc(28px + var(--status-bar-height, 0px)) 24px 42px;
  }
  .slogan,
  .kicker {
    display: none;
  }
  .sign {
    margin-top: -24px;
    border-radius: 24px 24px 0 0;
    position: relative;
    background: white;
    padding: 29px 24px;
  }
  .form {
    gap: 18px;
  }
  .intro .serif {
    font-size: 30px;
  }
  .brand {
    font-size: 21px;
  }
}
</style>
