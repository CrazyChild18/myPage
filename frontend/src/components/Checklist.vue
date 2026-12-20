<script setup lang="ts">
import DateField from '@/components/DateField.vue'
import { computed, ref, watch } from 'vue'
import type { ChecklistItem } from '@/api/trips'
import { type DetailProps, useWriter } from '@/stores/trip'
import { confirm, toast, open } from '@/utils/ui'
import Modal from './Modal.vue'
import VoyageIcon from './VoyageIcon.vue'
const write = useWriter()
const props = defineProps<DetailProps>()
const emit = defineEmits(['freeze'])
const cats: Record<string, string> = {
  documents: '证件',
  bookings: '预订',
  personal: '个人物品',
  shared: '公共物品',
  other: '其他',
}
const form = ref<{
  id?: string
  title: string
  category: string
  due_date: string
  notes: string
  member_ids: string[]
}>()
const pending = ref(false)
const all = computed(() => props.trip.checklist.items)
const counts = (i: ChecklistItem) => i.members.filter((m) => m.confirmed_at).length
const done = (i: ChecklistItem) => i.members.length > 0 && counts(i) === i.members.length
const completed = computed(() => all.value.filter(done).length)
const items = computed(() => all.value.filter((i) => !pending.value || !done(i)))
function status(i: ChecklistItem, id: string) {
  return i.members.find((m) => m.member_id === id)
}
function edit(i?: ChecklistItem) {
  if (!props.canEdit) return
  form.value = {
    id: i?.id,
    title: i?.title || '',
    category: i?.category || 'personal',
    due_date: i?.due_date || '',
    notes: i?.notes || '',
    member_ids: i ? i.members.map((m) => m.member_id) : props.trip.members.map((m) => m.id),
  }
}
watch(form, () => emit('freeze', !!form.value))
async function save(remove = false) {
  const f = form.value!
  if (remove && !(await confirm('删除清单项？', f.title, '删除'))) return
  if (!remove && (!f.title.trim() || !f.member_ids.length)) {
    toast('请填写事项并至少选择一位同行人')
    return
  }
  if (
    await write(
      '/checklist/items' + (f.id ? '/' + f.id : ''),
      remove ? 'DELETE' : f.id ? 'PUT' : 'POST',
      remove ? {} : { ...f },
    )
  )
    form.value = undefined
}
function toggle(i: ChecklistItem, id: string) {
  const m = status(i, id)
  if (m && props.canEdit)
    write('/checklist/items/' + i.id + '/members/' + id, 'PUT', { confirmed: !m.confirmed_at })
}
function assign(id: string) {
  const ids = form.value!.member_ids
  if (ids.includes(id)) ids.splice(ids.indexOf(id), 1)
  else ids.push(id)
}
</script>
<template>
  <view class="block flex-col">
    <view class="spread">
      <view>
        <view class="subhead">出发清单</view>
        <text class="small">已完成 {{ completed }} / {{ all.length }} 项</text>
      </view>
      <button class="primary" v-if="canEdit" @tap="edit()">
        <VoyageIcon name="plus" />
        添加事项
      </button>
    </view>
    <view class="meter">
      <view class="fill" :style="{ width: (completed / Math.max(1, all.length)) * 100 + '%' }" />
    </view>
    <view class="spread">
      <view class="segments">
        <button :class="{ chosen: !pending }" @tap="pending = false">全部</button>
        <button :class="{ chosen: pending }" @tap="pending = true">待完成</button>
      </view>
      <button class="flat" @tap="open('settings', trip.slug)">
        <VoyageIcon name="users" />
        同行成员
      </button>
    </view>
    <scroll-view scroll-x class="table">
      <view class="matrix" :style="{ minWidth: 180 + trip.members.length * 76 + 'px' }">
        <view class="row header">
          <text class="grow">事项 / 负责人</text>
          <view class="person" v-for="m in trip.members" :key="m.id">
            <view class="avatar" :style="{ color: 'white', background: m.avatar_color }">
              {{ m.name.slice(-1) }}
            </view>
            <text class="small truncate">{{ m.name }}</text>
          </view>
        </view>
        <view v-for="item in items" :key="item.id" class="row entry">
          <view class="grow" :class="{ click: canEdit }" @tap="edit(item)">
            <view class="bold line" :class="{ done: done(item) }">
              {{ item.title }}
              <VoyageIcon v-if="canEdit" name="pencil" :size="13" />
            </view>
            <view class="small">
              {{ cats[item.category] }} · {{ counts(item) }}/{{ item.members.length }}
              {{ item.due_date ? ' · ' + item.due_date : '' }}
            </view>
            <view v-if="item.notes" class="small">{{ item.notes }}</view>
          </view>
          <view class="person" v-for="m in trip.members" :key="m.id">
            <button
              class="icon-btn"
              v-if="status(item, m.id)"
              :aria-label="item.title + ' · ' + m.name"
              :disabled="busy || !canEdit"
              @tap="toggle(item, m.id)"
            >
              <view class="box center" :class="{ checked: status(item, m.id)?.confirmed_at }">
                <VoyageIcon v-if="status(item, m.id)?.confirmed_at" name="check" :size="16" />
              </view>
            </button>
            <text v-else class="small">—</text>
          </view>
        </view>
      </view>
    </scroll-view>
    <view v-if="!items.length" class="empty">
      <VoyageIcon name="list-checks" :size="30" />
      {{ pending ? '没有待确认的事项' : '还没有清单项' }}
    </view>
    <Modal v-if="form" :title="form.id ? '编辑事项' : '添加事项'" @close="form = undefined">
      <view class="form">
        <input class="field" v-model="form.title" :maxlength="120" placeholder="需要确认什么？" />
        <view class="cols">
          <picker
            :range="Object.values(cats)"
            @change="form.category = Object.keys(cats)[+$event.detail.value]"
          >
            <view class="field spread">
              {{ cats[form.category] }}
              <VoyageIcon name="chevron-down" />
            </view>
          </picker>
          <DateField :value="form.due_date || trip.start_date" @change="form.due_date = $event">
            <view class="field">{{ form.due_date || '截止日期（选填）' }}</view>
          </DateField>
        </view>
        <textarea class="field" v-model="form.notes" placeholder="备注（选填）" />
        <text class="label">需要确认的成员</text>
        <view class="row wrap">
          <button
            v-for="m in trip.members"
            :key="m.id"
            :class="form.member_ids.includes(m.id) ? 'tinted' : 'outline'"
            @tap="assign(m.id)"
          >
            <VoyageIcon v-if="form.member_ids.includes(m.id)" name="check" :size="16" />
            {{ m.name }}
          </button>
        </view>
        <view class="actions">
          <button v-if="form.id" class="danger" :disabled="busy" @tap="save(true)">删除</button>
          <button class="primary" :disabled="busy" @tap="save()">保存</button>
        </view>
      </view>
    </Modal>
  </view>
</template>
<style scoped>
.meter {
  background: #eff3ee;
  border-radius: 10px;
  height: 8px;
  overflow: hidden;
}
.fill {
  height: 100%;
  background: var(--teal);
  transition: width 0.2s;
}
.person {
  width: 66px;
  text-align: center;
}
.entry,
.header {
  padding: 14px 2px;
  border-bottom: 1px solid var(--line);
}
.box {
  height: 23px;
  width: 23px;
  border: 1px solid #cdd9d0;
  border-radius: 7px;
}
.checked {
  background: var(--teal);
  color: white;
  border-color: var(--teal);
}
.done {
  color: var(--soft);
  text-decoration: line-through;
}
.table {
  width: 100%;
}
.entry .grow {
  overflow-wrap: anywhere;
}

/* #ifdef H5 */
@media (min-width: 921px) {
  .meter {
    height: 6px;
    background: var(--control);
  }
  .fill {
    border-radius: 6px;
  }
  .header {
    background: #f6f8f7;
    color: var(--soft);
    border: 0;
    border-radius: 14px;
  }
  .entry,
  .header {
    padding: 14px 12px;
  }
  .entry:last-child {
    border-bottom: none;
  }
  .entry:hover {
    background: #f8faf9;
  }
  .box {
    border-radius: 50%;
    width: 22px;
    height: 22px;
    border-width: 1.5px;
  }
}
/* #endif */
</style>
