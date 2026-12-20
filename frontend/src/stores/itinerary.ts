import { ref, computed, watch, onUnmounted } from 'vue'
import { onBackPress, onLoad, onHide } from '@dcloudio/uni-app'
import dayjs from 'dayjs'
import { useTrip } from '@/stores/trip'
import { cache } from './cache'
import { tripsApi, type Item, type TripDetail } from '@/api/trips'
import { clone, confirm, toast, message, home, itemType } from '@/utils/ui'
import { compareItems, minutes, rebaseDraft } from './draft'
import { clock, dayItems } from './calendar'
import { ApiError } from '@/api/request'
const uid = () => Date.now().toString(36) + '-' + Math.random().toString(36).slice(2)
export function editable(t: TripDetail) {
  return t.itinerary_items.map((i) => {
    const existing = t.expenses.expenses.find((e) => e.item_id === i.id)
    const { overlaps_with, photos, elapsed_minutes, ...fields } = i
    return { ...clone(fields), expense: existing ? clone(existing) : expenseFor(t, itemType(i), i.date) }
  })
}
function expenseFor(t: TripDetail, type: string, date: string) {
  const key = (
    { meal: 'food', lodging: 'accommodation', transport: 'transport', activity: 'other' } as Record<
      string,
      string
    >
  )[type]
  return {
    amount: '',
    currency: 'CNY',
    exchange_rate: '1',
    title: '',
    category_id: t.expenses.categories.find((c) => c.key === key)?.id || '',
    spent_date: date,
    notes: '',
  }
}
export function changes(before: Item[], after: Item[]) {
  const prior = new Map(before.map((item) => [item.id, item]))
  const commands: Record<string, unknown>[] = []
  for (const item of after) {
    const prev = prior.get(item.id)
    if (!prev || JSON.stringify(prev) !== JSON.stringify(item)) {
      const fields = clone(item)
      if (
        JSON.stringify(fields.expense) === JSON.stringify(prev?.expense) ||
        (!prev && !fields.expense?.amount)
      )
        delete fields.expense
      if (item.sort_order === undefined) fields.sort_order = minutes(item.time)
      const { routes, id, ...body } = fields
      commands.push({
        op: prev ? 'update' : 'create',
        id: prev?.id,
        client_id: prev ? undefined : id,
        fields: body,
      })
    }
    prior.delete(item.id)
  }
  for (const id of prior.keys()) commands.push({ op: 'delete', id })
  return commands
}
export function useItinerary(freeze: () => boolean = () => false) {
  const editing = ref(false),
    saving = ref(false),
    conflict = ref(false),
    tab = ref('timeline')
  const state = useTrip(() => editing.value || saving.value || freeze())
  const { trip, canEdit, error, reload, storageKey } = state
  const draft = ref<Item[]>([]),
    snapshot = ref<Item[]>([]),
    date = ref(''),
    active = ref('')
  const items = computed(() => (editing.value ? draft.value : trip.value?.itinerary_items || []))
  const days = computed(() =>
    Array.from({ length: trip.value?.day_count || 0 }, (_, i) =>
      dayjs(trip.value!.start_date).add(i, 'day').format('YYYY-MM-DD'),
    ),
  )
  const visible = computed(() =>
    dayItems(
      items.value.filter((x) =>
        date.value === 'later'
          ? x.status === 'unscheduled'
          : !date.value ||
            (x.status !== 'unscheduled' && x.date <= date.value && (x.end_date || x.date) >= date.value),
      ),
      date.value,
    ),
  )
  const current = computed(() => items.value.find((i) => i.id === active.value))
  const pending = computed(() => (editing.value ? changes(snapshot.value, draft.value) : []))
  const dirty = computed(() => pending.value.length > 0)
  const key = computed(() => 'draft-' + storageKey.value)
  let baseRevision = 0,
    opId = uid(),
    submitted = '',
    opening = '',
    asked = false,
    saveTask: ReturnType<typeof setTimeout> | undefined
  let persisted: Promise<unknown> = Promise.resolve()
  function persist() {
    if (!editing.value) return
    const withoutRoutes = (x: Item) => ({ ...x, routes: [] })
    const storage = key.value,
      data = dirty.value
        ? clone({
            revision: baseRevision,
            items: draft.value.map(withoutRoutes),
            snapshot: snapshot.value.map(withoutRoutes),
            opId,
            date: date.value,
            submitted,
          })
        : null
    persisted = persisted
      .then(() => cache(storage, data))
      .catch(() => {
        error.value = '设备存储空间不足，请保持页面打开并手动保存'
      })
  }
  watch(pending, () => {
    if (!editing.value || saving.value) return
    clearTimeout(saveTask)
    saveTask = setTimeout(persist, 300)
  })
  function choose(id: string, details = false) {
    active.value = id
    if (details) tab.value = 'detail'
  }
  function selectDay(v: string) {
    date.value = v
    active.value = visible.value[0]?.id || ''
  }
  function start() {
    if (!trip.value || !canEdit.value || saving.value) return
    baseRevision = trip.value.revision
    submitted = ''
    snapshot.value = editable(trip.value)
    draft.value = clone(snapshot.value)
    editing.value = true
    opId = uid()
    if (!current.value) active.value = visible.value[0]?.id || ''
  }
  onLoad((opt) => {
    opening = String(opt?.item || '')
  })
  watch(trip, async (t) => {
    if (!t) return
    if (!asked || (date.value && !days.value.includes(date.value) && date.value !== 'later'))
      selectDay(t.start_date)
    if (!current.value) active.value = visible.value[0]?.id || ''
    if (asked) return
    asked = true
    if (!canEdit.value) return
    const saved = await cache(key.value).catch(() => null)
    if (editing.value) return
    if (
      saved &&
      (await confirm(
        '发现本地草稿',
        saved.revision === t.revision
          ? '是否继续上次编辑？取消将丢弃本地草稿。'
          : '行程已有更新，可对比并合并不同安排上的修改。取消将丢弃草稿。',
        '继续',
      ))
    ) {
      start()
      baseRevision = saved.revision
      draft.value = saved.items
      opId = saved.opId
      submitted = saved.submitted || ''
      if (saved.snapshot) snapshot.value = saved.snapshot
      selectDay(saved.date)
      conflict.value = saved.revision !== t.revision
      if (conflict.value) error.value = '行程已在其他设备更新，本机草稿已保留'
      return
    } else if (saved) await cache(key.value, null)
    if (opening) {
      const item = t.itinerary_items.find((x) => x.id === opening)
      if (item) {
        date.value = item.date || 'later'
        start()
        choose(opening, true)
      }
    }
  })
  async function reconcile() {
    if (!trip.value || saving.value || !conflict.value) return
    saving.value = true
    try {
      const fresh = await tripsApi.detail(trip.value.slug)
      if (fresh.role === 'viewer') {
        error.value = '当前仅可查看，请复制需要的内容后取消编辑'
        return
      }
      const latest = editable(fresh)
      const { collisions, items: merged } = rebaseDraft(snapshot.value, draft.value, latest)
      if (collisions.length) {
        error.value =
          '两边都修改了「' +
          collisions.slice(0, 3).join('」「') +
          '」。请复制需要的内容，取消编辑后重新填写。'
        return
      }
      if (
        !(await confirm(
          '没有修改同一项',
          '将在最新行程上保留你的修改。核对后仍需手动保存。',
          '更新草稿',
        ))
      )
        return
      snapshot.value = latest
      draft.value = clone(merged)
      baseRevision = fresh.revision
      trip.value = fresh
      opId = uid()
      submitted = ''
      error.value = ''
      conflict.value = false
      persist()
    } catch (e) {
      error.value = message(e)
    } finally {
      saving.value = false
    }
  }
  async function exit() {
    editing.value = false
    conflict.value = false
    clearTimeout(saveTask)
    draft.value = []
    snapshot.value = []
    await persisted
    await cache(key.value, null).catch(() => {})
    if (!current.value) active.value = visible.value[0]?.id || ''
  }
  function closeCleanEditor() {
    if (saving.value || dirty.value || conflict.value) return false
    if (editing.value) void exit()
    return true
  }
  async function cancel() {
    if (
      saving.value ||
      (dirty.value && !(await confirm('放弃本次修改？', '将恢复到保存前的安排。', '放弃')))
    )
      return
    await exit()
    await reload()
  }
  async function leave() {
    if (saving.value) return
    if (
      dirty.value &&
      !(await confirm('有未保存的修改', '草稿会保存在本机，重新打开行程时可继续。', '保留并离开'))
    )
      return
    if (dirty.value) {
      persist()
      await persisted
    }
    home()
  }
  onBackPress(() => {
    if (dirty.value) {
      leave()
      return true
    }
    return false
  })
  // #ifdef H5
  function beforeUnload(e: BeforeUnloadEvent) {
    if (dirty.value) {
      persist()
      e.preventDefault()
      e.returnValue = ''
    }
  }
  window.addEventListener('beforeunload', beforeUnload)
  onUnmounted(() => window.removeEventListener('beforeunload', beforeUnload))
  // #endif
  onHide(() => {
    if (dirty.value) persist()
  })
  onUnmounted(() => {
    clearTimeout(saveTask)
    if (dirty.value) persist()
  })
  async function save() {
    if (!dirty.value || saving.value || !trip.value || conflict.value) return
    const bad = draft.value.find((x) => !x.title.trim())
    if (bad) {
      date.value = bad.date || 'later'
      choose(bad.id, true)
      toast('请先填写名称')
      return
    }
    const payload = JSON.stringify(pending.value)
    if (submitted && submitted !== payload) opId = uid()
    submitted = payload
    saving.value = true
    persist()
    try {
      const saved = await tripsApi.write(
        { ...trip.value, revision: baseRevision },
        '/itinerary',
        'PUT',
        { changes: JSON.parse(payload), op_id: opId },
      )
      const localCreates = draft.value.filter((i) => i.id.startsWith('local-'))
      const created = saved.ids.filter((_: string, i: number) => pending.value[i]?.op === 'create')
      const selected = localCreates.findIndex((i) => i.id === active.value)
      if (selected >= 0) active.value = created[selected] || ''
      const keep = active.value
      await exit()
      await reload()
      if (trip.value?.itinerary_items.some((i) => i.id === keep)) active.value = keep
      toast('行程已保存')
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) conflict.value = true
      error.value = message(e)
      toast(e)
    } finally {
      saving.value = false
    }
  }
  function add(type: string, at?: number) {
    if (!editing.value || !trip.value || saving.value) return
    const t = trip.value,
      d = days.value.includes(date.value) ? date.value : t.start_date
    const i: Item = {
      id: 'local-' + uid(),
      title: '',
      description: '',
      type: type === 'meal' ? 'activity' : (type as Item['type']),
      status: 'planned',
      date: d,
      end_date: type === 'lodging' && d < t.end_date ? dayjs(d).add(1, 'day').format('YYYY-MM-DD') : d,
      time: type === 'lodging' ? '15:00' : '09:00',
      end_time: type === 'lodging' && d < t.end_date ? '11:00' : type === 'lodging' ? '19:00' : '10:00',
      timezone: t.timezone,
      end_timezone: t.timezone,
      stops: [{ name: '', address: '' }],
      details: {},
      routes: [],
      expense: expenseFor(t, type, d),
    }
    if (at !== undefined) {
      i.time = clock(at)
      if (i.end_date === d) i.end_time = clock(Math.min(1439, at + 60))
    }
    if (type === 'transport') {
      i.stops.push({ name: '', address: '' })
      i.details.mode = 'car'
    }
    if (i.type === 'activity') i.details.activity_subtype = type === 'meal' ? 'meal' : 'sightseeing'
    if (date.value === 'later') {
      i.status = 'unscheduled'
      i.date = ''
      i.end_date = ''
      i.time = ''
      i.end_time = ''
    } else date.value = d
    draft.value.push(i)
    draft.value.sort(compareItems)
    choose(i.id, true)
  }
  function reschedule() {
    if (!current.value) return
    const item = current.value
    date.value = item.date || 'later'
    item.sort_order = minutes(item.time)
    draft.value.sort(compareItems)
  }
  function remove() {
    if (!editing.value) return
    for (const child of draft.value) {
      if (child.parent_item_id === active.value) child.parent_item_id = null
    }
    draft.value = draft.value.filter((i) => i.id !== active.value)
    active.value = visible.value[0]?.id || ''
    tab.value = 'timeline'
  }
  function move(id: string, to: number) {
    if (!editing.value || to < 0 || to >= visible.value.length) return
    const from = draft.value.findIndex((i) => i.id === id),
      dest = draft.value.findIndex((i) => i.id === visible.value[to].id)
    if (from < 0 || dest < 0 || from === dest) return
    if (draft.value[from].date !== draft.value[dest].date) {
      toast('跨日项目请修改开始日期')
      return
    }
    draft.value.splice(dest, 0, draft.value.splice(from, 1)[0])
    const day = draft.value[dest].date
    draft.value
      .filter((i) => i.date === day)
      .forEach((i, index) => {
        i.sort_order = index * 10
      })
  }
  return {
    ...state,
    editing,
    saving,
    conflict,
    tab,
    draft,
    items,
    days,
    date,
    active,
    visible,
    current,
    pending,
    dirty,
    choose,
    selectDay,
    start,
    cancel,
    closeCleanEditor,
    save,
    leave,
    add,
    remove,
    move,
    reschedule,
    reconcile,
  }
}
