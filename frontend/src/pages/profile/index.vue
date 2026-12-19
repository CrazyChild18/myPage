<script setup lang="ts">
import { ref } from 'vue'
import { onShow } from '@dcloudio/uni-app'
import { useAuthStore } from '@/stores/auth'

const auth = useAuthStore()
const notice = ref('')

onShow(async () => {
  await auth.restore()
  if (!auth.isLoggedIn) {
    uni.reLaunch({ url: '/pages/login/index' })
  }
})

function openAdmin() {
  if (!auth.isAdmin) {
    notice.value = '只有管理员可以进入账号管理'
    return
  }
  uni.showToast({ title: '账号管理将在管理端接入', icon: 'none' })
}

function editProfile() {
  uni.showToast({ title: '个人资料编辑将在后续接入', icon: 'none' })
}

function about() {
  uni.showToast({ title: '版本 0.1.0（开发中）', icon: 'none' })
}

function logout() {
  uni.showModal({
    title: '退出登录',
    content: '退出后需要重新输入账号密码。',
    confirmText: '退出',
    confirmColor: '#B14A3A',
    success: async (res) => {
      if (!res.confirm) return
      await auth.logout()
      uni.reLaunch({ url: '/pages/login/index' })
    },
  })
}
</script>

<template>
  <view class="page profile-page">
    <view class="page-inner">
      <text class="page-title vp-title">我的</text>

      <view class="vp-card profile-card">
        <view class="avatar">
          <image v-if="auth.user?.avatar_url" class="avatar-img" :src="auth.user.avatar_url" mode="aspectFill" />
          <text v-else>{{ (auth.displayName || '旅').slice(0, 1) }}</text>
        </view>
        <view class="profile-main">
          <view class="profile-name-row">
            <text class="profile-name vp-title">{{ auth.displayName || '旅行者' }}</text>
            <text v-if="auth.isAdmin" class="badge badge--admin">管理员</text>
          </view>
          <text class="profile-id">@{{ auth.user?.username || '—' }}</text>
          <text class="profile-state">{{ auth.user?.status === 'active' ? '账号正常' : '账号待激活' }}</text>
        </view>
      </view>

      <view class="vp-card menu-card">
        <view class="menu-item" @click="openAdmin">
          <view>
            <text class="menu-title">账号管理</text>
            <text class="menu-sub">创建账号、重置密码、停用账号</text>
          </view>
          <text class="menu-arrow">›</text>
        </view>
        <view class="menu-item" @click="editProfile">
          <view>
            <text class="menu-title">个人资料</text>
            <text class="menu-sub">昵称、头像</text>
          </view>
          <text class="menu-arrow">›</text>
        </view>
        <view class="menu-item" @click="about">
          <view>
            <text class="menu-title">关于</text>
            <text class="menu-sub">旅途收藏夹 · VoyagePlanner</text>
          </view>
          <text class="menu-arrow">›</text>
        </view>
      </view>

      <text v-if="notice" class="notice">{{ notice }}</text>

      <button class="vp-btn vp-btn--ghost logout-btn" @click="logout">退出登录</button>
    </view>
  </view>
</template>

<style lang="scss" scoped>
.profile-page {
  padding-bottom: 80rpx;
}

.page-title {
  display: block;
  margin: 18rpx 0 30rpx;
  font-size: 50rpx;
}

.profile-card {
  display: flex;
  align-items: center;
  padding: 36rpx;
}

.avatar {
  width: 116rpx;
  height: 116rpx;
  border-radius: 50%;
  background: $vp-moss;
  color: #fff;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 44rpx;
  font-weight: 700;
  overflow: hidden;
  flex-shrink: 0;
}

.avatar-img {
  width: 100%;
  height: 100%;
}

.profile-main {
  margin-left: 28rpx;
  min-width: 0;
}

.profile-name-row {
  display: flex;
  align-items: center;
  gap: 12rpx;
}

.profile-name {
  font-size: 38rpx;
}

.badge {
  padding: 4rpx 14rpx;
  border-radius: 999rpx;
  font-size: 20rpx;
}

.badge--admin {
  background: rgba(232, 184, 74, 0.22);
  color: #805b10;
}

.profile-id {
  display: block;
  margin-top: 6rpx;
  color: $vp-muted;
  font-size: 24rpx;
}

.profile-state {
  display: block;
  margin-top: 12rpx;
  color: $vp-moss;
  font-size: 22rpx;
}

.menu-card {
  margin-top: 24rpx;
  padding: 4rpx 24rpx;
}

.menu-item {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 28rpx 0;
  border-bottom: 1px solid $vp-line;
}

.menu-item:last-child {
  border-bottom: none;
}

.menu-title {
  display: block;
  font-size: 28rpx;
  font-weight: 600;
}

.menu-sub {
  display: block;
  margin-top: 6rpx;
  color: $vp-muted;
  font-size: 22rpx;
}

.menu-arrow {
  color: $vp-muted;
  font-size: 36rpx;
}

.notice {
  display: block;
  margin-top: 20rpx;
  color: $vp-terracotta;
  font-size: 24rpx;
}

.logout-btn {
  margin-top: 36rpx;
  width: 100%;
}

@media (min-width: 1024px) {
  .profile-page .page-inner {
    max-width: 720px;
  }

  .page-title {
    font-size: 40px;
  }
}
</style>
