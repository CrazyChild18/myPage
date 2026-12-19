<script setup lang="ts">
import { onShow } from '@dcloudio/uni-app'
import { ref, reactive } from 'vue'
import { api } from '@/api/trips'
import type { User } from '@/api/auth'
import { useAuthStore } from '@/stores/auth'
import { login, home, toast, confirm, message } from '@/utils/ui'
import Topbar from '@/components/Topbar.vue'
import Modal from '@/components/Modal.vue'
import VoyageIcon from '@/components/VoyageIcon.vue'
const auth = useAuthStore()
const profile = reactive({ nickname: '', current_password: '', password: '' })
const users = ref<User[]>([]),
  selected = ref<User>(),
  modal = ref(false),
  busy = ref(false),
  error = ref('')
const form = reactive({ username: '', nickname: '', password: '' })
async function refresh() {
  await auth.restore(true)
  if (!auth.user) {
    login()
    return
  }
  profile.nickname = auth.displayName
  if (auth.isAdmin) users.value = (await api('/admin/users')).users
}
onShow(() => refresh().catch(toast))
async function logout() {
  if (!(await confirm('退出登录', '确认退出当前账号？', '退出'))) return
  try {
    await auth.logout()
    login()
  } catch (e) {
    toast(e)
  }
}
async function save() {
  busy.value = true
  try {
    await api('/auth/me', 'PUT', profile)
    if (profile.password) {
      await auth.logout(true)
      login()
      return
    }
    await refresh()
    toast('个人资料已保存')
  } catch (e) {
    toast(e)
  } finally {
    busy.value = false
  }
}
function edit(u?: User) {
  selected.value = u
  Object.assign(form, { username: u?.username || '', nickname: u?.nickname || '', password: '' })
  modal.value = true
  error.value = ''
}
async function manage(disable = false) {
  const u = selected.value
  busy.value = true
  try {
    if (u) {
      const data = disable
        ? { status: u.status === 'active' ? 'disabled' : 'active' }
        : { nickname: form.nickname, ...(form.password ? { password: form.password } : {}) }
      await api('/admin/users/' + u.id, 'PUT', data)
    } else await api('/admin/users', 'POST', form)
    modal.value = false
    await refresh()
    toast('账号已更新')
  } catch (e) {
    error.value = message(e)
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <view>
    <Topbar profile no-chat><button class="flat mobile" @tap="home">我的行程</button></Topbar>
    <view class="page-narrow flex-col">
      <view class="block form">
        <view class="spread">
          <view class="row">
            <view class="avatar">{{ auth.displayName.slice(0, 1) }}</view>
            <view>
              <view class="subhead">{{ auth.displayName }}</view>
              <view class="small">
                {{ auth.user?.username }} · {{ auth.isAdmin ? '管理员' : '旅行者' }}
              </view>
            </view>
          </view>
          <button class="danger mini" @tap="logout">
            <VoyageIcon name="log-out" :size="16" />
            退出登录
          </button>
        </view>
        <view class="divider" />
        <view>
          <text class="label">昵称</text>
          <input v-model="profile.nickname" class="field" :maxlength="40" />
        </view>
        <view class="cols">
          <view>
            <text class="label">当前密码</text>
            <input
              v-model="profile.current_password"
              password
              class="field"
              placeholder="改密码时填写"
            />
          </view>
          <view>
            <text class="label">新密码</text>
            <input v-model="profile.password" password class="field" placeholder="最少 8 位" />
          </view>
        </view>
        <button class="primary" :disabled="busy" @tap="save">保存个人资料</button>
      </view>
      <view v-if="auth.isAdmin" class="block flex-col">
        <view class="spread">
          <text class="subhead">账号管理</text>
          <button class="tinted mini" @tap="edit()">
            <VoyageIcon name="plus" :size="16" />
            创建账号
          </button>
        </view>
        <view v-for="u in users" :key="u.id" class="spread">
          <view class="grow">
            <view class="bold">{{ u.nickname }}</view>
            <view class="small">{{ u.username }} · {{ u.status === 'active' ? '正常' : '已停用' }}</view>
          </view>
          <button class="outline mini" v-if="u.id !== auth.user?.id" @tap="edit(u)">管理</button>
        </view>
      </view>
    </view>
    <Modal v-if="modal" :title="selected ? '管理账号' : '创建账号'" @close="modal = false">
      <view class="form">
        <input
          v-model="form.username"
          class="field"
          :disabled="!!selected"
          placeholder="用户名，3 至 32 位"
        />
        <input v-model="form.nickname" class="field" placeholder="昵称" />
        <input
          v-model="form.password"
          class="field"
          password
          :placeholder="selected ? '重置密码，留空不更改' : '初始密码，至少 8 位'"
        />
        <view v-if="error" class="error">{{ error }}</view>
        <view class="spread">
          <button class="mini danger" v-if="selected" :disabled="busy" @tap="manage(true)">
            {{ selected.status === 'active' ? '停用账号' : '启用账号' }}
          </button>
          <button class="primary" :disabled="busy" @tap="manage()">保存</button>
        </view>
      </view>
    </Modal>
  </view>
</template>
