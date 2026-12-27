<script setup lang="ts">
import { ref, computed, onUnmounted, watch } from 'vue'
import { onHide } from '@dcloudio/uni-app'
import type { TripDetail } from '@/api/trips'
import { sections, type Section } from '@/stores/sections'
import { open } from '@/utils/ui'
import { formatDateRange } from '@/utils/format'
import Topbar from './Topbar.vue'
import AssistantTrigger from './AssistantTrigger.vue'
import VoyageIcon from './VoyageIcon.vue'
defineOptions({ options: { virtualHost: true } })
const props = defineProps<{
  trip?: TripDetail
  section: Section
  editing: boolean
  canEdit: boolean
  pending: number
  busy: boolean
  saving: boolean
  conflict: boolean
}>()
const emit = defineEmits<{
  (e: 'select', section: Section): void
  (e: 'leave' | 'edit' | 'cancel' | 'save' | 'routes' | 'refresh' | 'assistant' | 'references'): void
}>()
const actions = computed(() => [
  { key: 'settings', icon: 'users', label: '成员与行程设置' },
  { key: 'new', icon: 'copy', label: '复制行程' },
  { key: 'pdf', icon: 'file-down', label: '完整行程 PDF' },
  ...(props.trip?.reference_images?.length
    ? [{ key: 'references', icon: 'image', label: '参考图片 · ' + props.trip.reference_images.length }]
    : []),
  ...(props.canEdit ? [{ key: 'routes', icon: 'route', label: '重新计算交通路线' }] : []),
  { key: 'refresh', icon: 'refresh-cw', label: '刷新行程' },
])
const menu = ref(false)
let timer: ReturnType<typeof setTimeout> | undefined
let pinned = false
function close() {
  clearTimeout(timer)
  pinned = false
  menu.value = false
}
function toggle() {
  if (pinned) return close()
  clearTimeout(timer)
  pinned = true
  menu.value = true
}
function hover() {
  // #ifdef H5
  if (!window.matchMedia('(hover: hover) and (min-width:921px)').matches) return
  clearTimeout(timer)
  menu.value = true
  // #endif
}
function depart() {
  if (menu.value && !pinned) timer = setTimeout(close, 160)
}
function run(key: string) {
  close()
  if (!props.trip || props.busy) return
  if (key === 'routes') emit('routes')
  else if (key === 'references') emit('references')
  else if (key === 'refresh') emit('refresh')
  else open(key, props.trip.slug)
}
function openAssistant() {
  close()
  emit('assistant')
}
function select(section: Section) {
  close()
  emit('select', section)
}
watch(() => [props.section, props.editing], close)
onHide(close)
onUnmounted(close)
// #ifdef H5
function outside(e: Event) {
  if (menu.value && !(e.target as Element)?.closest?.('.trip-options')) close()
}
function escape(e: KeyboardEvent) {
  if (e.key === 'Escape') close()
}
document.addEventListener('pointerdown', outside)
document.addEventListener('focusin', outside)
document.addEventListener('keydown', escape)
onUnmounted(() => {
  document.removeEventListener('pointerdown', outside)
  document.removeEventListener('focusin', outside)
  document.removeEventListener('keydown', escape)
})
// #endif
</script>
<template>
  <Topbar compact :editing="editing" @leave="emit('leave')">
    <view class="row header-row">
      <button class="icon-btn back" aria-label="返回我的行程" @tap="emit('leave')">
        <VoyageIcon name="arrow-left" :size="20" />
      </button>
      <view class="grow trip-title">
        <view class="subhead truncate">{{ trip?.title || '行程工作区' }}</view>
        <view v-if="trip" class="small truncate">
          {{ formatDateRange(trip.start_date, trip.end_date) }}
          <text class="trip-length">· {{ trip.day_count }} 天</text>
        </view>
      </view>
      <view v-if="trip" class="row tools">
        <AssistantTrigger @open="openAssistant" />
        <template v-if="editing">
          <text class="small pending">{{ pending }} 项变更</text>
          <button class="outline cancel" :disabled="saving" @tap="emit('cancel')">取消</button>
          <button class="primary save" :disabled="!pending || saving || conflict" @tap="emit('save')">
            <text class="wide-save">{{ saving ? '保存中…' : '保存行程' }}</text>
            <text class="short-save">
              {{ saving ? '保存中' : '保存' }}{{ pending ? ' · ' + pending : '' }}
            </text>
          </button>
        </template>
        <template v-else>
          <button class="members" aria-label="行程成员" :disabled="busy" @tap="run('settings')">
            {{ trip.travelers }} 人
          </button>
          <button
            v-if="canEdit"
            class="primary edit"
            :disabled="busy"
            aria-label="编辑行程"
            @tap="emit('edit')"
          >
            <VoyageIcon name="pencil" :size="16" />
            <text>编辑</text>
          </button>
          <view class="trip-options" @mouseenter="hover" @mouseleave="depart">
            <button class="icon-btn more" aria-label="更多操作" :aria-expanded="menu" @tap="toggle">
              <VoyageIcon name="ellipsis" :size="22" />
            </button>
            <view v-if="menu" class="menu">
              <button
                v-for="action in actions"
                :key="action.key"
                :disabled="busy"
                @tap="run(action.key)"
              >
                <VoyageIcon :name="action.icon" :size="17" />
                {{ action.label }}
              </button>
            </view>
          </view>
        </template>
      </view>
    </view>
  </Topbar>
  <view class="trip-nav" role="navigation" aria-label="行程导航">
    <button
      v-for="s in sections"
      :key="s.id"
      role="button"
      :tabindex="!trip || busy || saving ? -1 : 0"
      :class="{ chosen: section === s.id }"
      :aria-current="section === s.id ? 'page' : 'false'"
      :disabled="!trip || busy || saving"
      @tap="select(s.id)"
      @keydown.enter.space.prevent="select(s.id)"
    >
      <view class="nav-icon"><VoyageIcon :name="s.icon" :size="18" /></view>
      <text>{{ s.label }}</text>
    </button>
  </view>
  <!-- #ifndef H5 -->
  <view v-if="menu" class="dismiss" @tap="close" />
  <!-- #endif -->
</template>
<style scoped lang="scss">
.trip-title {
  max-width: calc(52.5vw - 523px);
  margin-right: auto;
}
.members {
  padding: 0 4px;
}
.short-save {
  display: none;
}
.trip-nav {
  position: absolute;
  top: calc((var(--nav) - 43px) / 2 + var(--status-bar-height, 0px));
  left: 48%;
  transform: translateX(-50%);
  display: flex;
  gap: 1px;
  align-items: center;
  padding: 4px;
  border-radius: 24px;
  background: #edf2ef;
  height: 43px;
}
.trip-nav button {
  height: 100%;
  padding: 0 12px;
  border-radius: 21px;
  color: var(--soft);
  font-size: 13px;
}
.trip-nav .chosen {
  background: white;
  color: var(--teal);
  box-shadow: 0 1px 4px #20493418;
}
.nav-icon {
  display: flex;
}
.trip-options {
  position: relative;
  z-index: 3;
}
.dismiss {
  position: fixed;
  inset: 0;
  z-index: 2;
}
.menu {
  position: absolute;
  top: calc(100% + 5px);
  right: 0;
  width: 214px;
  padding: 6px;
  background: #fff;
  border: 1px solid var(--line);
  border-radius: 18px;
  box-shadow:
    0 14px 40px #18393221,
    0 2px 6px #1839320c;
}
.menu button {
  display: flex;
  width: 100%;
  justify-content: flex-start;
  padding: 0 12px;
  gap: 11px;
  font-weight: 500;
}
.menu button:last-child {
  color: var(--teal);
}
@media (min-width: 1150px) and (max-width: 1299px) {
  .trip-title {
    max-width: calc(48vw - 375px);
  }
}
@media (min-width: 1300px) {
  .trip-nav {
    left: 52.5%;
  }
}
@media (max-width: 1200px) {
  .members,
  .pending {
    display: none;
  }
}
@media (min-width: 921px) and (max-width: 1149px) {
  .trip-title {
    max-width: calc(48vw - 344px);
  }
  .trip-nav button {
    padding: 0 8px;
    gap: 5px;
  }
  .save,
  .cancel,
  .edit {
    padding: 0 11px;
  }
  .tools {
    gap: 5px;
  }
}
@media (min-width: 921px) and (max-width: 1079px) {
  .trip-nav button {
    padding: 0 9px;
  }
  .trip-nav .nav-icon {
    display: none;
  }
  .trip-title {
    max-width: calc(48vw - 286px);
  }
}
@media (max-width: 920px) {
  .trip-title {
    max-width: none;
  }
  .trip-nav {
    position: fixed;
    inset: auto 0 0;
    transform: none;
    height: var(--trip-bottom);
    padding: 5px 10px calc(5px + env(safe-area-inset-bottom, 0px));
    border-radius: 0;
    background: #fff;
    border-top: 1px solid var(--line);
    box-shadow: 0 -3px 16px #12352908;
  }
  .trip-nav button {
    flex: 1;
    min-width: 0;
    flex-direction: column;
    padding: 0;
    gap: 4px;
    font-size: 11px;
    border-radius: 15px;
  }
  .trip-nav .chosen {
    background: var(--light);
    box-shadow: none;
    font-weight: 650;
  }
  .tools,
  .header-row {
    gap: 5px;
  }
  .edit,
  .save,
  .cancel {
    height: 36px;
    padding: 0 11px;
    gap: 5px;
  }
  .back,
  .more {
    width: 36px;
    height: 38px;
  }
  .wide-save {
    display: none;
  }
  .short-save {
    display: inline;
  }
}
@media (max-width: 420px) {
  .edit {
    width: 36px;
    padding: 0;
  }
  .edit text {
    display: none;
  }
  .trip-title .small {
    font-size: 11px;
  }
  .trip-title .subhead {
    font-size: 15px;
  }
}
@media (max-width: 360px) {
  .trip-length {
    display: none;
  }
  .tools,
  .header-row {
    gap: 2px;
  }
  .back,
  .more {
    width: 31px;
  }
  .edit,
  .save,
  .cancel {
    padding: 0 7px;
  }
}

/* #ifdef H5 */
@media (min-width: 921px) {
  .trip-nav {
    background: var(--control);
    padding: 3px;
    height: 42px;
    top: calc((var(--nav) - 42px) / 2);
  }
  .trip-nav .chosen {
    box-shadow: 0 1px 5px #143d2b1c;
  }
  .edit,
  .save,
  .cancel {
    height: 39px;
  }
  .tools {
    gap: 6px;
  }
  .members {
    padding: 0 10px;
    border-radius: var(--pill);
    color: var(--soft);
  }
  .menu {
    padding: 6px;
    border: 1px solid #ffffffde;
    background: var(--glass);
    backdrop-filter: var(--glass-filter);
    box-shadow: var(--floating);
    animation: appear 0.16s ease-out;
  }
  .menu button {
    height: 39px;
  }
  .menu button:last-child {
    margin-top: 4px;
    background: #ebf4f0;
  }
  .menu button:last-child:hover {
    background: #dcefe6;
  }
}
/* #endif */
</style>
