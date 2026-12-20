<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { Expense, Category } from '@/api/trips'
import { money, clone, confirm, toast } from '@/utils/ui'
import { type DetailProps, useWriter } from '@/stores/trip'
import MoneyInput from './MoneyInput.vue'
import Modal from './Modal.vue'
import VoyageIcon from './VoyageIcon.vue'
const write = useWriter()
const props = defineProps<DetailProps>()
const emit = defineEmits(['freeze', 'editItem'])
const form = ref<Expense>(),
  category = ref<Category>(),
  filter = ref('*'),
  manager = ref(false)
const summary = computed(() => props.trip.expenses.summary)
const palette = ['#23715b', '#7ca99a', '#d88d56', '#e9bb68', '#8398c5', '#a397c6', '#85afc0', '#aba998']
const buckets = computed(() =>
  [...summary.value.by_category, summary.value.unclassified]
    .filter((b) => b.count > 0)
    .sort((a, b) => +b.total - +a.total),
)
const pie = computed(() => {
  if (!+summary.value.total) return '#e4ede7'
  let p = 0
  const stops = buckets.value.map((c, i) => {
    const prev = p
    p += (+c.total * 100) / +summary.value.total
    return palette[i % palette.length] + ' ' + prev + '% ' + p + '%'
  })
  return 'conic-gradient(' + stops.join(',') + ')'
})
const days = computed(() => {
  const groups = new Map<string, Expense[]>()
  for (const item of props.trip.expenses.expenses) {
    const date = item.spent_date || '未定日期'
    groups.set(date, [...(groups.get(date) || []), item])
  }
  return [...groups.entries()].sort().map(([date, rows]) => ({
    date,
    rows,
    total: rows.reduce((s, e) => s + Math.round(Number(e.base_amount) * 100), 0) / 100,
  }))
})
const dailyMax = computed(() => Math.max(1, ...days.value.map((x) => x.total)))
const visible = computed(() =>
  days.value
    .map((d) => {
      const rows = d.rows.filter((r) => filter.value === '*' || r.category_id === filter.value)
      return {
        ...d,
        rows,
        total: rows.reduce((s, e) => s + Math.round(Number(e.base_amount) * 100), 0) / 100,
      }
    })
    .filter((d) => d.rows.length),
)
watch([form, manager], () => emit('freeze', !!form.value || manager.value))
function edit(item?: Expense) {
  if (!props.canEdit) return
  if (item?.item_id) {
    emit('editItem', item.item_id)
    return
  }
  const cats = props.trip.expenses.categories
  form.value = item
    ? clone(item)
    : {
        title: '',
        currency: 'CNY',
        amount: '',
        spent_date: props.trip.start_date,
        category_id: (cats.find((c) => c.key === 'other') || cats[0])?.id,
      }
}
async function submit(remove = false) {
  const value = form.value!
  if (remove && !(await confirm('删除消费？', value.title, '删除'))) return
  if (!remove && (!value.title.trim() || !value.amount)) return toast('请填写名称和金额')
  const id = value.id
  if (
    await write(
      '/expenses' + (id ? '/' + id : ''),
      remove ? 'DELETE' : id ? 'PUT' : 'POST',
      remove ? {} : { ...value },
    )
  ) {
    form.value = undefined
    filter.value = '*'
  }
}
async function updateCategory(c: Category, remove = false) {
  if (remove && !(await confirm('删除分类「' + c.name + '」？', '已有消费将变成未分类。', '删除')))
    return
  if (!remove && !c.name.trim()) return toast('请输入分类名称')
  if (
    await write(
      '/expense-categories' + (c.id ? '/' + c.id : ''),
      remove ? 'DELETE' : c.id ? 'PUT' : 'POST',
      { name: c.name },
    )
  ) {
    category.value = undefined
    filter.value = '*'
  }
}
function closeManager() {
  manager.value = false
  category.value = undefined
}
</script>
<template>
  <view class="expense-layout">
    <view class="block flex-col totals">
      <view class="spread">
        <text>旅行总费用</text>
        <text class="tag tinted">CNY</text>
      </view>
      <view class="amount">{{ money(summary.total) }}</view>
      <view class="spread small">
        <text>项目费用</text>
        <text>{{ money(summary.item_total) }}</text>
      </view>
      <view class="spread small">
        <text>其他消费</text>
        <text>{{ money(summary.other_total) }}</text>
      </view>
      <view class="divider" />
      <view class="spread">
        <text class="bold">按分类查看</text>
        <button v-if="canEdit" class="mini flat" @tap="manager = true">管理</button>
      </view>
      <view class="spread click" :class="{ accent: filter === '*' }" @tap="filter = '*'">
        <text>全部</text>
        <text>{{ trip.expenses.expenses.length }} 笔</text>
      </view>
      <view
        v-for="(b, i) in buckets"
        :key="b.category_id"
        :class="['spread', 'click', { accent: filter === b.category_id }]"
        @tap="filter = b.category_id"
      >
        <view class="row">
          <view class="swatch" :style="{ background: palette[i % palette.length] }" />
          {{ b.name }}
        </view>
        <text>{{ money(b.total) }}</text>
      </view>
    </view>
    <view class="block">
      <view class="spread">
        <text class="subhead">费用明细</text>
        <button class="primary" v-if="canEdit" @tap="edit()">
          <VoyageIcon name="plus" :size="16" />
          其他消费
        </button>
      </view>
      <view v-if="!visible.length" class="empty">
        <VoyageIcon name="receipt-text" :size="30" />
        还没有消费记录
        <text class="small">可在安排中填写费用，或单独记录其他消费。</text>
      </view>
      <view v-for="d in visible" :key="d.date" class="day">
        <view class="spread day-name small">
          <text>{{ d.date }}</text>
          <text>{{ money(d.total) }}</text>
        </view>
        <view
          v-for="e in d.rows"
          :key="e.id"
          class="row entry"
          :class="{ click: canEdit }"
          @tap="edit(e)"
        >
          <view class="avatar"><VoyageIcon :name="e.item_id ? 'route' : 'receipt-text'" /></view>
          <view class="grow">
            <view class="bold truncate">{{ e.title }}</view>
            <view class="small truncate">{{ e.category }} · {{ e.item_label || '其他消费' }}</view>
            <view v-if="e.notes" class="small">{{ e.notes }}</view>
          </view>
          <view class="price">
            <text class="bold">{{ money(e.base_amount) }}</text>
            <view class="small" v-if="e.currency !== 'CNY'">{{ e.currency }} {{ e.amount }}</view>
          </view>
          <VoyageIcon v-if="canEdit" name="chevron-right" :size="14" color="#86958c" />
        </view>
      </view>
    </view>
    <view class="block flex-col stats">
      <view class="subhead">费用构成</view>
      <view class="ring center" :style="{ background: pie }">
        <view class="hole center">
          <text class="small">行程合计</text>
          <text class="bold">{{ money(summary.total) }}</text>
        </view>
      </view>
      <view v-for="(b, i) in buckets" :key="i" class="spread small">
        <view class="line">
          <view class="swatch" :style="{ background: palette[i % palette.length] }" />
          {{ b.name }}
        </view>
        <text>{{ ((+b.total * 100) / Number(summary.total || 0) || 0).toFixed(1) }}%</text>
      </view>
      <view class="divider" />
      <view class="spread">
        <view class="subhead">每日费用</view>
        <text class="small" v-if="days.length > 5">滑动查看更多</text>
      </view>
      <scroll-view scroll-x class="chart">
        <view
          class="bar"
          :style="{ width: 100 / Math.min(5, days.length) + '%' }"
          v-for="d in days"
          :key="d.date"
        >
          <text>{{ +d.total.toFixed(2) }}</text>
          <view class="fill-bar" :style="{ height: Math.max((d.total * 110) / dailyMax, 2) + 'px' }" />
          <text>{{ d.date.slice(5) }}</text>
        </view>
      </scroll-view>
    </view>
    <Modal v-if="form" :title="form.id ? '编辑其他消费' : '新增其他消费'" @close="form = undefined">
      <view class="form">
        <view>
          <text class="label">消费名称</text>
          <input v-model="form.title" class="field" placeholder="例如，咖啡和点心" />
        </view>
        <MoneyInput :expense="form" :categories="trip.expenses.categories" />
        <view class="actions">
          <button class="danger" v-if="form.id" :disabled="busy" @tap="submit(true)">删除</button>
          <button class="primary" :disabled="busy" @tap="submit()">保存</button>
        </view>
      </view>
    </Modal>
    <Modal v-if="manager" title="分类管理" @close="closeManager">
      <view class="flex-col">
        <view class="spread" v-for="c in trip.expenses.categories" :key="c.id">
          <text class="grow">{{ c.name }}</text>
          <button class="mini outline" @tap="category = clone(c)">改名</button>
          <button class="mini danger" :disabled="busy" @tap="updateCategory(c, true)">删除</button>
        </view>
        <view v-if="category" class="row">
          <input class="field grow" v-model="category.name" placeholder="分类名称" />
          <button class="primary" :disabled="busy" @tap="updateCategory(category)">保存</button>
        </view>
        <button v-else class="tinted" @tap="category = { id: '', name: '' }">
          <VoyageIcon name="plus" />
          新增分类
        </button>
      </view>
    </Modal>
  </view>
</template>
<style scoped lang="scss">
.expense-layout {
  display: grid;
  grid-template-columns: minmax(248px, 24%) minmax(0, 1fr) minmax(265px, 25%);
  align-items: start;
  gap: 18px;
}
.amount {
  font-size: clamp(25px, 2.4vw, 36px);
  font-weight: 650;
  letter-spacing: -1px;
  color: var(--teal);
  overflow-wrap: anywhere;
}
.totals .small {
  font-size: 14px;
}
.totals .click {
  font-size: 14px;
}
.accent {
  color: var(--teal);
  font-weight: 650;
}
.day-name {
  padding: 10px 0;
  margin: 12px 0 2px;
  border-bottom: 1px solid var(--line);
}
.entry {
  padding: 13px 0;
}
.entry:hover {
  background: #f8faf6;
}
.price {
  text-align: right;
}
.swatch {
  width: 10px;
  height: 10px;
  border-radius: 50%;
}
.ring {
  height: 175px;
  width: 175px;
  border-radius: 50%;
  margin: 8px auto;
}
.hole {
  border-radius: 50%;
  width: 131px;
  height: 131px;
  flex-direction: column;
  background: white;
  gap: 4px;
}
.chart {
  width: 100%;
  white-space: nowrap;
}
.bar {
  display: inline-flex;
  width: 56px;
  vertical-align: bottom;
  flex-direction: column;
  align-items: center;
  gap: 5px;
  font-size: 11px;
  color: var(--soft);
}
.fill-bar {
  width: 29px;
  border-radius: 5px 5px 0 0;
  background: #6fa490;
}
@media (max-width: 990px) {
  .expense-layout {
    grid-template-columns: minmax(0, 1fr);
  }
  .totals {
    display: grid;
    grid-template-columns: 1fr 1fr;
  }
  .totals .divider,
  .totals .spread:first-child,
  .amount,
  .totals .spread:nth-child(6) {
    grid-column: 1/-1;
  }
  .totals .small {
    flex-direction: column;
    align-items: flex-start;
    gap: 1px;
  }
  .totals .click {
    font-size: 12px;
  }
}

/* #ifdef H5 */
@media (min-width: 921px) {
  .amount,
  .price,
  .bar,
  .day-name {
    font-variant-numeric: tabular-nums;
  }
  .totals {
    background: linear-gradient(155deg, #e9f5ef, white 54%);
  }
  .totals .click {
    padding: 8px 10px;
    border-radius: 12px;
    margin: -4px -10px;
  }
  .totals .accent {
    background: #def0e7;
  }
  .totals .click:hover,
  .entry:hover {
    background: #edf5f0;
  }
  .entry {
    padding: 14px 10px;
    margin: 0 -10px;
    border-radius: 15px;
    transition: background 0.15s ease-out;
  }
  .day-name {
    font-size: 13px;
    font-weight: 550;
  }
  .fill-bar {
    border-radius: 9px 9px 3px 3px;
    background: linear-gradient(#459178, #84b49e);
  }
  .ring {
    box-shadow: 0 3px 12px #1664500d;
  }
}
/* #endif */
</style>
