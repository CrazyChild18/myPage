<script setup lang="ts">
import DateField from '@/components/DateField.vue'
import { computed, ref, watch } from 'vue'
import { api, type Expense, type Category } from '@/api/trips'
import { money, message } from '@/utils/ui'
import VoyageIcon from './VoyageIcon.vue'
const props = defineProps<{ expense: Expense; categories: Category[]; optional?: boolean }>()
const currencies = [
  'CNY',
  'USD',
  'EUR',
  'ISK',
  'JPY',
  'HKD',
  'GBP',
  'KRW',
  'THB',
  'AUD',
  'CAD',
  'CHF',
  'SGD',
  'NZD',
  'TWD',
]
const name = computed(
  () => props.categories.find((c) => c.id === props.expense.category_id)?.name || '未分类',
)
const rateError = ref(''),
  loading = ref(false)
let seq = 0
async function rate() {
  const id = ++seq
  const e = props.expense
  rateError.value = ''
  if (e.currency === 'CNY') {
    e.exchange_rate = '1'
    loading.value = false
    return
  }
  e.exchange_rate = ''
  loading.value = true
  try {
    const data = await api(
      '/exchange-rate?currency=' +
        encodeURIComponent(e.currency) +
        '&date=' +
        encodeURIComponent(e.spent_date),
    )
    if (seq === id && !e.exchange_rate) e.exchange_rate = data.rate
  } catch (err) {
    if (seq === id) rateError.value = message(err)
  } finally {
    if (seq === id) loading.value = false
  }
}
watch(() => [props.expense.currency, props.expense.spent_date], rate)
function category(e: any) {
  props.expense.category_id = props.categories[Number(e.detail.value)]?.id
}
</script>
<template>
  <view class="form">
    <view class="cols">
      <view>
        <text class="label">{{ optional ? '金额（可选）' : '金额' }}</text>
        <input v-model="expense.amount" class="field" type="digit" placeholder="0.00" />
      </view>
      <view>
        <text class="label">币种</text>
        <picker
          :range="currencies"
          :value="currencies.indexOf(expense.currency)"
          @change="expense.currency = currencies[+$event.detail.value]"
        >
          <view class="field spread">
            {{ expense.currency }}
            <VoyageIcon name="chevron-down" :size="15" />
          </view>
        </picker>
      </view>
    </view>
    <template v-if="!optional || expense.amount">
      <view class="cols">
        <view>
          <text class="label">分类</text>
          <picker :range="categories" range-key="name" @change="category">
            <view class="field spread">
              {{ name }}
              <VoyageIcon name="chevron-down" :size="15" />
            </view>
          </picker>
        </view>
        <view>
          <text class="label">费用日期</text>
          <DateField :value="expense.spent_date" @change="expense.spent_date = $event">
            <view class="field">{{ expense.spent_date }}</view>
          </DateField>
        </view>
      </view>
      <view v-if="expense.currency !== 'CNY'">
        <text class="label">汇率（1 {{ expense.currency }} 兑换人民币）</text>
        <view class="row">
          <input
            v-model="expense.exchange_rate"
            class="field grow"
            type="digit"
            :placeholder="loading ? '获取中…' : '手动输入'"
          />
          <button class="outline mini" :disabled="loading" @tap="rate">获取参考价</button>
        </view>
        <text class="small" v-if="expense.exchange_rate">
          折合 {{ money(Number(expense.amount) * Number(expense.exchange_rate)) }}
        </text>
        <text class="small" v-else-if="rateError">{{ rateError }}</text>
      </view>
      <view>
        <text class="label">费用备注</text>
        <input v-model="expense.notes" class="field" placeholder="选填" />
      </view>
    </template>
  </view>
</template>
