<script setup lang="ts">
import { ref, computed, nextTick, watch, onUnmounted } from 'vue'
import { api, path, type TripDetail } from '@/api/trips'
import { API_BASE, headers } from '@/api/request'
import { confirm, message, toast, open, labels as uiLabels } from '@/utils/ui'
import VoyageIcon from './VoyageIcon.vue'
const props = defineProps<{
  trip?: TripDetail
  editing?: boolean
}>()
const emit = defineEmits(['refresh'])
const visible = ref(false),
  ready = ref(false),
  demo = ref(false),
  busy = ref(false),
  loading = ref(false)
const input = ref(''),
  status = ref(''),
  error = ref(''),
  thread = ref(''),
  anchor = ref(''),
  showHistory = ref(false)
const threads = ref<{ id: string; title: string }[]>([])
interface Change {
  entity: string
  op: string
  title: string
  fields: Record<string, unknown>
  before: Record<string, unknown>
}
interface Message {
  sources?: { url: string; title: string }[]
  role: string
  content: string
  id?: string
  state?: string
  proposal?: Change[]
  base_revision?: number
  created_slug?: string
  after_revision?: number
}
const messages = ref<Message[]>([])
const endpoint = computed(() => (props.trip ? path(props.trip.slug) : '') + '/assistant')
const suggestions = computed(() =>
  props.trip
    ? props.trip.role === 'viewer'
      ? ['看看第一天的安排', '查大连近期天气', '搜索冰岛黄金圈']
      : [
          '看看第一天的安排',
          '把第一项活动推迟半小时',
          '把护照加入清单',
          '第一天傍晚安排散步',
          '记一笔 55 元消费',
        ]
    : ['新建下周末的杭州两日游', '查大连近期天气', '搜索冰岛黄金圈'],
)
const labels: Record<string, string> = {
  ...uiLabels,
  trip: '旅行',
  traveler: '同行人',
  travelers: '人数',
  start_date: '出发日期',
  trip_region: '区域',
  timezone: '时区',
  end_timezone: '抵达时区',
  domestic: '国内',
  overseas: '海外',
  origin: '出发地',
  summary: '简介',
  expense: '费用',
  category_id: '分类',
  exchange_rate: '汇率',
  member_ids: '负责人',
  personal: '个人物品',
  shared: '公共物品',
  bookings: '预订',
  create: '新增',
  update: '修改',
  delete: '删除',
  itinerary_item: '行程',
  checklist_item: '清单',
  rejected: '已忽略',
  undone: '已撤销',
  applied: '已应用',
  date: '日期',
  time: '开始',
  title: '名称',
  category: '分类',
  amount: '金额',
  currency: '币种',
  notes: '备注',
  end_date: '结束日期',
  end_time: '结束',
  stops: '地点',
  type: '类型',
  description: '说明',
  spent_date: '费用日期',
  details: '详情',
  due_date: '截止日期',
  documents: '证件',
  activity: '活动',
  lodging: '住宿',
  transport: '交通',
}
const tools: Record<string, string> = {
  connecting: '正在阅读你的问题',
  get_trip_context: '正在查看行程',
  search_places: '正在搜索地点',
  search_web: '正在查询资料',
  weather: '正在查看天气',
}
function value(v: unknown, key: string): string {
  if (v == null || v === '') return '未填写'
  if (key === 'category_id')
    return props.trip?.expenses.categories.find((c) => c.id === v)?.name || '未分类'
  if (key === 'member_ids' && Array.isArray(v))
    return v.map((id) => props.trip?.members.find((m) => m.id === id)?.name || '成员').join('、')
  if (key === 'stops' && Array.isArray(v))
    return v
      .map((p) =>
        [p.name, p.address, p.terminal, p.platform, p.lat != null ? p.lat + ', ' + p.lng : '']
          .filter(Boolean)
          .join(' · '),
      )
      .join(' → ')
  if (typeof v === 'object')
    return Object.entries(v)
      .filter(([, val]) => val != null && val !== '')
      .map(([k, val]) => (labels[k] || k) + ' ' + value(val, k))
      .join('，')
  return labels[String(v)] || String(v)
}
function copySource(data: string) {
  uni.setClipboardData({ data })
}
async function scroll() {
  anchor.value = ''
  await nextTick()
  anchor.value = 'last-line'
}
async function read(id: string) {
  showHistory.value = false
  thread.value = id
  messages.value = id ? await api<Message[]>(endpoint.value + '/threads/' + id) : []
  error.value = ''
  await scroll()
}
async function show() {
  visible.value = true
  if (busy.value || loading.value) return
  loading.value = true
  try {
    const info = await api('/assistant/health')
    ready.value = info.ready
    demo.value = info.demo
    threads.value = await api(endpoint.value + '/threads')
    if (!thread.value && threads.value.length) await read(threads.value[0].id)
    await scroll()
  } catch (e) {
    error.value = message(e)
  } finally {
    loading.value = false
  }
}
// #ifdef H5
function escapeChat(e: KeyboardEvent) {
  if (e.key === 'Escape' && !document.querySelector('uni-modal')) visible.value = false
}
watch(visible, (v) =>
  v
    ? document.addEventListener('keydown', escapeChat)
    : document.removeEventListener('keydown', escapeChat),
)
onUnmounted(() => document.removeEventListener('keydown', escapeChat))
// #endif

watch(endpoint, () => {
  messages.value = []
  thread.value = ''
  threads.value = []
})
function receive(event: string, data: any) {
  if (data.thread_id) thread.value = data.thread_id
  if (event === 'tool') status.value = tools[data.name] || '正在准备变更'
  if (event === 'text')
    messages.value.push({ content: data.text, role: 'assistant', sources: data.sources })
  if (event === 'error') error.value = data.text
  if (event === 'proposal')
    Object.assign(messages.value[messages.value.length - 1], {
      id: data.id,
      state: 'pending',
      base_revision: data.base_revision,
      proposal: data.changes,
    })
  scroll()
}
async function send(q?: string) {
  const text = (q || input.value).trim()
  if (!text || busy.value || !ready.value) return
  busy.value = true
  error.value = ''
  input.value = ''
  status.value = '正在连接'
  messages.value.push({ role: 'user', content: text })
  scroll()
  const body = { message: text, thread_id: thread.value || undefined }
  try {
    // #ifdef H5
    const response = await fetch(API_BASE + '/api' + endpoint.value + '/chat', {
      method: 'POST',
      headers: { ...headers(), 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      credentials: 'include',
    })
    if (!response.ok) throw new Error((await response.json()).error)
    const reader = response.body!.getReader(),
      decoder = new TextDecoder()
    let buf = ''
    while (true) {
      const part = await reader.read()
      if (part.done) break
      buf += decoder.decode(part.value, { stream: true }).replace(/\r/g, '')
      let split = buf.indexOf('\n\n')
      while (split >= 0) {
        const [kind, content] = buf.slice(0, split).split('\n')
        if (kind?.startsWith('event:') && content?.startsWith('data:'))
          receive(kind.slice(6).trim(), JSON.parse(content.slice(5)))
        buf = buf.slice(split + 2)
        split = buf.indexOf('\n\n')
      }
    }
    // #endif
    // #ifndef H5
    const results = await api(endpoint.value + '/chat?format=json', 'POST', body, 135000)
    results.forEach((evt: any) => receive(evt.event, evt.data))
    // #endif
    threads.value = await api(endpoint.value + '/threads')
  } catch (e) {
    error.value = message(e)
    input.value = text
  } finally {
    busy.value = false
    scroll()
  }
}
async function act(m: Message, action: string) {
  if (busy.value) return
  if (action !== 'reject' && props.editing) {
    toast('请先保存或取消当前草稿')
    return
  }
  const risky = m.proposal!.length > 1 || m.proposal![0].op === 'delete'
  if (
    action === 'apply' &&
    risky &&
    !(await confirm('再次确认', '这次将执行删除或批量操作，确认应用以上修改？', '应用'))
  )
    return
  const undoTrip = action === 'undo' && !props.trip
  if (
    undoTrip &&
    !(await confirm('撤销新建旅行？', '这趟旅行会从列表中移除。已有后续修改时不会撤销。', '撤销'))
  )
    return
  busy.value = true
  error.value = ''
  status.value = '正在处理'
  try {
    const result = await api(endpoint.value + '/proposals/' + m.id + '/' + action, 'POST', {
      expected_revision:
        action === 'apply' ? m.base_revision : (props.trip?.revision ?? m.after_revision),
      confirm: risky || undoTrip,
    })
    if (action === 'apply') {
      m.created_slug = result.created_slug
      m.after_revision = result.revision
    }
    if (action === 'undo') m.created_slug = ''
    m.state = ({ apply: 'applied', undo: 'undone', reject: 'rejected' } as Record<string, string>)[
      action
    ]
    if (action !== 'reject') emit('refresh')
  } catch (e) {
    error.value = message(e)
  } finally {
    busy.value = false
    scroll()
  }
}
function visitNewTrip(slug: string) {
  visible.value = false
  open('workspace', slug)
}
defineExpose({ show })
</script>
<template>
  <view v-if="!visible" class="chat-fab">
    <button class="primary" aria-label="打开旅行助手" @tap="show">
      <VoyageIcon name="sparkles" :size="21" />
      <text class="desktop">旅行助手</text>
    </button>
  </view>
  <view
    v-else
    class="modal-shade chat-mask"
    role="dialog"
    aria-label="旅行助手"
    aria-modal="true"
    @tap.self="visible = false"
  >
    <view class="chat-panel" @tap.stop>
      <view class="spread chat-head">
        <view class="row grow">
          <view class="avatar"><VoyageIcon name="sparkles" /></view>
          <view class="grow">
            <view class="subhead">旅行助手</view>
            <view class="small truncate">
              {{ trip?.title || '自由问答' }}{{ demo ? ' · 本地演示' : '' }}
            </view>
          </view>
        </view>
        <button class="icon-btn" aria-label="历史对话" @tap="showHistory = !showHistory">
          <VoyageIcon name="history" />
        </button>
        <button class="icon-btn" aria-label="新对话" :disabled="busy" @tap="read('')">
          <VoyageIcon name="plus" />
        </button>
        <button class="icon-btn" aria-label="关闭助手" @tap="visible = false">
          <VoyageIcon name="x" />
        </button>
      </view>
      <scroll-view v-if="showHistory" class="grow feed" scroll-y>
        <view v-if="!threads.length" class="empty">还没有对话</view>
        <button v-for="r in threads" :key="r.id" class="history" :disabled="busy" @tap="read(r.id)">
          <VoyageIcon name="message-circle" />
          <text class="truncate">{{ r.title }}</text>
        </button>
      </scroll-view>
      <scroll-view v-else class="grow feed" scroll-y :scroll-into-view="anchor">
        <view class="chat-body flex-col">
          <view class="note" v-if="demo">
            本地演示使用模拟模型。天气和百科示例会联网，确认后的变更会保存。
          </view>
          <view v-if="!ready && !loading" class="empty">
            <VoyageIcon name="cloud-off" :size="28" />
            助手暂不可用，行程仍可正常编辑。
            <button class="outline" @tap="show">重新连接</button>
          </view>
          <view v-else-if="!messages.length" class="intro">
            <view class="heading">{{ trip ? '这趟旅行，想聊点什么？' : '想去哪里走走？' }}</view>
            <view class="small">
              {{
                trip
                  ? '我能帮你梳理行程、核对花费。更改前会先请你确认。'
                  : '可以先聊目的地。也能让我按日期拟一份新行程。'
              }}
            </view>
          </view>
          <view v-for="(m, index) in messages" :key="index" :class="['bubble', m.role]">
            <text selectable>{{ m.content }}</text>
            <view v-if="m.sources?.length" class="sources">
              <view class="small">本次查询资料</view>
              <view v-for="source in m.sources" :key="source.url">
                <!-- #ifdef H5 -->
                <a class="source line" rel="noopener noreferrer" target="_blank" :href="source.url">
                  <VoyageIcon name="external-link" :size="14" />
                  <text class="truncate">{{ source.title }}</text>
                </a>
                <!-- #endif -->
                <!-- #ifndef H5 -->
                <button class="source flat mini" @tap="copySource(source.url)">
                  <VoyageIcon name="copy" :size="14" />
                  <text class="truncate">{{ source.title }}</text>
                </button>
                <!-- #endif -->
              </view>
            </view>
            <view v-if="m.proposal?.length" class="proposal flex-col">
              <view v-for="(c, j) in m.proposal" :key="j">
                <view class="row bold">
                  <text :class="['tag', c.op === 'delete' ? 'danger' : 'tinted']">
                    {{ labels[c.op] }} · {{ labels[c.entity] }}
                  </text>
                  {{ c.title }}
                </view>
                <view v-for="(v, k) in c.fields" :key="k" class="small">
                  {{ labels[k] || k }}　{{ c.before?.[k] != null ? value(c.before[k], k) + ' → ' : ''
                  }}{{ value(v, k) }}
                </view>
              </view>
              <button
                v-if="m.created_slug && m.state === 'applied'"
                class="primary"
                @tap="visitNewTrip(m.created_slug)"
              >
                打开新行程
                <VoyageIcon name="arrow-right" />
              </button>
              <view v-if="m.state === 'pending' && trip?.role !== 'viewer'" class="row">
                <button class="primary mini" :disabled="busy || editing" @tap="act(m, 'apply')">
                  应用变更
                </button>
                <button class="outline mini" :disabled="busy" @tap="act(m, 'reject')">忽略</button>
              </view>
              <view v-else class="spread small">
                {{ labels[m.state || ''] || '只读' }}
                <button
                  v-if="m.state === 'applied' && trip?.role !== 'viewer'"
                  class="mini flat"
                  @tap="act(m, 'undo')"
                >
                  <VoyageIcon name="rotate-ccw" :size="14" />
                  撤销
                </button>
              </view>
            </view>
          </view>
          <view v-if="busy" class="small line">
            <VoyageIcon name="sparkles" />
            {{ status }}…
          </view>
          <view v-if="error" class="error">{{ error }}</view>
          <view id="last-line" />
        </view>
      </scroll-view>
      <view v-if="!showHistory" class="composer">
        <view v-if="editing" class="small">助手只读取已保存的内容。退出编辑后可应用变更。</view>
        <scroll-view scroll-x class="chips">
          <button
            class="mini outline"
            v-for="q in suggestions"
            :key="q"
            :disabled="!ready || busy"
            @tap="send(q)"
          >
            {{ q }}
          </button>
        </scroll-view>
        <view class="row">
          <input
            v-model="input"
            class="field grow"
            :maxlength="2000"
            placeholder="输入旅行问题…"
            confirm-type="send"
            @confirm="send()"
          />
          <button
            aria-label="发送"
            class="icon-btn primary"
            :disabled="busy || !ready || !input.trim()"
            @tap="send()"
          >
            <VoyageIcon name="send" />
          </button>
        </view>
      </view>
    </view>
  </view>
</template>
<style scoped lang="scss">
.chat-fab {
  position: fixed;
  right: 22px;
  bottom: 20px;
  z-index: 50;
}
.chat-fab button {
  border-radius: 28px;
  height: 50px;
  padding: 0 20px;
  box-shadow: 0 7px 25px #063c302e;
}
.chat-mask {
  justify-content: flex-end;
  padding: 0;
}
.chat-panel {
  width: 440px;
  height: 100%;
  background: var(--bg);
  display: flex;
  flex-direction: column;
  animation: appear 0.2s;
}
.chat-head,
.composer {
  padding: 16px;
  background: white;
  gap: 2px;
}
.chat-head {
  border-bottom: 1px solid var(--line);
}
.composer {
  border-top: 1px solid var(--line);
  padding-bottom: calc(18px + env(safe-area-inset-bottom));
}
.chips {
  white-space: nowrap;
  margin-bottom: 12px;
}
.chips button {
  margin-right: 6px;
}
.chat-body {
  padding: 20px 17px;
}
.feed {
  height: 0;
  overflow: hidden;
}
.intro {
  margin: 44px 0 30px;
}
.intro .heading {
  margin-bottom: 10px;
}
.bubble {
  max-width: 96%;
  padding: 13px 16px;
  border-radius: 4px 16px 16px;
  background: white;
  border: 1px solid var(--line);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  align-self: flex-start;
}
.bubble.user {
  align-self: flex-end;
  color: white;
  background: var(--teal);
  border: 0;
  border-radius: 16px 4px 16px 16px;
}
.sources {
  margin-top: 12px;
  border-top: 1px solid var(--line);
  padding-top: 10px;
}
.source {
  color: var(--teal);
  font-size: 13px;
  text-decoration: none;
  text-align: left;
  padding: 5px 0;
}
.source:hover {
  text-decoration: underline;
}
.proposal {
  border-top: 1px solid var(--line);
  margin-top: 12px;
  padding-top: 14px;
}
.proposal .small {
  margin-top: 5px;
}
.history {
  width: 100%;
  justify-content: flex-start;
}
@media (max-width: 700px) {
  .chat-panel {
    height: 88vh;
    height: 88dvh;
    width: 100%;
    border-radius: 22px 22px 0 0;
    overflow: hidden;
  }
}
@media (max-width: 920px) {
  .chat-fab {
    display: none;
  }
}

/* #ifdef H5 */
@media (min-width: 921px) {
  .chat-mask {
    padding: 14px;
    background: #132e251e;
    backdrop-filter: none;
  }
  .chat-panel {
    border-radius: 28px;
    overflow: hidden;
    background: var(--glass);
    backdrop-filter: var(--glass-filter);
    border: 1px solid #fff;
    box-shadow: var(--floating);
  }
  .chat-head,
  .composer {
    background: #ffffff99;
  }
  .chat-head {
    gap: 3px;
  }
  .chat-head .icon-btn {
    width: 36px;
    height: 36px;
  }
  .chat-head .avatar {
    width: 40px;
    height: 40px;
    border-radius: 15px;
  }
  .intro {
    margin: 24px 5px 18px;
  }
  .bubble {
    border-radius: 19px 19px 19px 6px;
    box-shadow: 0 1px 4px #102e2408;
  }
  .bubble.user {
    border-radius: 19px 19px 6px 19px;
  }
  .composer .field {
    border-radius: 22px;
    background: white;
  }
  .chat-fab button {
    height: 48px;
    box-shadow:
      0 5px 15px #103b2e24,
      inset 0 1px 1px #ffffff4d;
  }
}
/* #endif */
</style>
