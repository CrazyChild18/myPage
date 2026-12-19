<script setup lang="ts">
import TimeZone from '@/components/TimeZone.vue'
import DateField from '@/components/DateField.vue'
import { computed, ref, watch } from 'vue'
import { api, tripsApi, type Member, type TripDetail, type MapsConfig } from '@/api/trips'
import { useTrip } from '@/stores/trip'
import { back, clone, confirm, labels, toast, home } from '@/utils/ui'
import VoyageIcon from '@/components/VoyageIcon.vue'
import Topbar from '@/components/Topbar.vue'
import Modal from '@/components/Modal.vue'
interface Account {
  id: string
  nickname: string
  username: string
}
const draft = ref<TripDetail>(),
  form = ref<Partial<Member>>(),
  users = ref<Account[]>([]),
  maps = ref<MapsConfig>(),
  query = ref('')
const { trip, canEdit, error, busy, write, reload } = useTrip(() => !!form.value || !!draft.value)
const transferable = computed(() =>
  trip.value?.members.some((m) => m.id === form.value?.id && m.user_id && m.state === 'active'),
)
const owner = computed(() => trip.value?.role === 'owner')
watch(trip, async (t, previous) => {
  if (!t) return
  if (form.value && previous && draft.value && t.role === previous.role) {
    const { title, origin, summary, car, start_date, end_date, timezone, map_provider } = draft.value
    draft.value = {
      ...clone(t),
      title,
      origin,
      summary,
      car,
      start_date,
      end_date,
      timezone,
      map_provider,
    }
  } else draft.value = clone(t)
  try {
    maps.value = await tripsApi.maps()
  } catch (e) {
    toast(e)
  }
})
async function settings() {
  const t = draft.value!
  if (!trip.value) return
  if (
    t.map_provider !== trip.value.map_provider &&
    !(await confirm('切换地图？', '切换后会清除旧路线。请在行程的更多菜单重新计算路线。'))
  )
    return
  if (
    t.start_date !== trip.value.start_date &&
    !(await confirm('平移行程？', '所有安排和项目费用将按新的出发日期平移。'))
  )
    return
  if (
    await write('', 'PUT', {
      title: t.title,
      origin: t.origin,
      summary: t.summary,
      car: t.car,
      start_date: t.start_date,
      end_date: t.end_date,
      timezone: t.timezone,
      ...(owner.value ? { map_provider: t.map_provider } : {}),
    })
  )
    toast('已保存')
}
async function search() {
  try {
    const data = await api('/users?q=' + encodeURIComponent(query.value))
    users.value = data.users.filter((u: Account) => !trip.value?.members.some((m) => m.user_id === u.id))
  } catch (e) {
    toast(e)
  }
}
async function member(m?: Member) {
  form.value = m ? clone(m) : { role: 'viewer', name: '', user_id: '' }
  query.value = ''
  users.value = []
  if (!m?.user_id) await search()
}
function pick(u: Account) {
  if (!form.value) return
  form.value.user_id = u.id
  if (!form.value.id) form.value.name = u.nickname || u.username
}
async function save(remove = false) {
  const m = form.value!
  if (remove && !(await confirm('移除成员？', m.name || '此成员', '移除'))) return
  if (!remove && (!m.name?.trim() || (!m.id && !m.user_id)))
    return toast('请先选择已有账号或填写成员昵称')
  if (
    await write(
      '/members' + (m.id ? '/' + m.id : ''),
      remove ? 'DELETE' : m.id ? 'PUT' : 'POST',
      remove ? {} : { ...m, state: 'active' },
    )
  )
    form.value = undefined
}
async function transfer() {
  const m = trip.value?.members.find((v) => v.id === form.value?.id)
  if (!m?.user_id || m.state !== 'active' || busy.value) return
  if (
    !(await confirm(
      '转移行程所有权？',
      '「' + m.name + '」将能管理共享和删除整个行程。你将变为编辑者，无法自行收回所有权。',
      '确认转移',
    ))
  )
    return
  if (await write('/members/' + m.id + '/transfer-owner', 'POST')) {
    form.value = undefined
    toast('已转移所有权')
  }
}
async function destroy() {
  if (
    !trip.value ||
    !(await confirm(
      '删除整个行程？',
      '「' + trip.value.title + '」和关联资料将从所有成员的列表中移除。',
      '确认删除',
    ))
  )
    return
  try {
    await tripsApi.write(trip.value, '', 'DELETE')
    home()
  } catch (e) {
    toast(e)
  }
}
</script>
<template>
  <view>
    <Topbar no-chat compact>
      <button class="flat" @tap="back">
        <VoyageIcon name="arrow-left" />
        返回行程
      </button>
    </Topbar>
    <view class="page-narrow flex-col">
      <view v-if="error" class="error spread">
        {{ error }}
        <button class="mini outline" @tap="reload()">重新加载</button>
      </view>
      <template v-if="trip && draft">
        <view class="block flex-col">
          <view class="spread">
            <text class="subhead">同行成员</text>
            <button v-if="owner" class="mini tinted" @tap="member()">
              <VoyageIcon name="plus" />
              共享行程
            </button>
          </view>
          <view v-for="m in trip.members" :key="m.id" class="row">
            <view class="avatar" :style="{ background: m.avatar_color, color: 'white' }">
              {{ m.name.slice(-1) }}
            </view>
            <view class="grow">
              {{ m.name }}
              <text v-if="!m.user_id" class="small">· 未绑定账号</text>
            </view>
            <text class="tag tinted">{{ labels[m.role] }}</text>
            <button v-if="owner && m.role !== 'owner'" class="mini outline" @tap="member(m)">
              管理
            </button>
          </view>
        </view>
        <view class="block form">
          <view class="subhead">行程设置</view>
          <view>
            <text class="label">旅行名称</text>
            <input v-model="draft.title" class="field" :disabled="!canEdit" />
          </view>
          <view class="cols">
            <view>
              <text class="label">出发日期</text>
              <DateField
                :value="draft.start_date"
                :disabled="!canEdit"
                @change="draft.start_date = $event"
              >
                <view class="field">{{ draft.start_date }}</view>
              </DateField>
            </view>
            <view>
              <text class="label">返回日期</text>
              <DateField :value="draft.end_date" :disabled="!canEdit" @change="draft.end_date = $event">
                <view class="field">{{ draft.end_date }}</view>
              </DateField>
            </view>
            <view>
              <text class="label">出发地</text>
              <input v-model="draft.origin" class="field" :disabled="!canEdit" />
            </view>
            <view>
              <text class="label">时区</text>
              <TimeZone v-model="draft.timezone" :disabled="!canEdit" />
            </view>
          </view>
          <view>
            <text class="label">地图服务</text>
            <view class="row wrap">
              <button
                v-for="m in maps?.providers"
                :key="m.id"
                :disabled="!owner"
                :class="m.id === draft.map_provider ? 'tinted' : 'outline'"
                @tap="draft.map_provider = m.id"
              >
                {{ m.label }}
              </button>
            </view>
          </view>
          <view>
            <text class="label">行程概况</text>
            <textarea v-model="draft.summary" class="field" :maxlength="2000" :disabled="!canEdit" />
          </view>
          <view>
            <text class="label">租车信息</text>
            <textarea v-model="draft.car" class="field" :maxlength="2000" :disabled="!canEdit" />
          </view>
          <button class="primary" v-if="canEdit" :disabled="busy" @tap="settings">保存设置</button>
        </view>
        <button v-if="owner" class="danger" :disabled="busy" @tap="destroy">删除行程</button>
      </template>
    </view>
    <Modal v-if="form" :title="form.id ? '成员管理' : '共享给已有账号'" @close="form = undefined">
      <view class="form">
        <template v-if="!form.user_id">
          <view class="row">
            <input class="field grow" v-model="query" placeholder="搜索用户名或昵称" @confirm="search" />
            <button class="outline" @tap="search">查找</button>
          </view>
          <scroll-view scroll-y style="max-height: 180px">
            <view class="small" v-if="!users.length">没有找到可添加的账号</view>
            <view v-for="u in users" :key="u.id" class="spread">
              {{ u.nickname }} · {{ u.username }}
              <button class="flat mini" @tap="pick(u)">选择</button>
            </view>
          </scroll-view>
        </template>
        <view>
          <text class="label">行程内称呼</text>
          <input class="field" v-model="form.name" placeholder="成员昵称" />
        </view>
        <view class="segments">
          <button :class="{ chosen: form.role === 'viewer' }" @tap="form.role = 'viewer'">只读</button>
          <button :class="{ chosen: form.role === 'editor' }" @tap="form.role = 'editor'">可编辑</button>
        </view>
        <button v-if="transferable" class="flat mini" :disabled="busy" @tap="transfer">
          转移行程所有权
        </button>
        <view class="small">同行成员可以查看费用、清单和附件，只有所有者可以管理共享。</view>
        <view class="actions">
          <button v-if="form.id" class="danger" :disabled="busy" @tap="save(true)">移除</button>
          <button class="primary" :disabled="busy" @tap="save()">保存</button>
        </view>
      </view>
    </Modal>
  </view>
</template>
