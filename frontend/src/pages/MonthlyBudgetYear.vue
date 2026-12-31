<script setup>
import { computed } from 'vue'
import { money } from '../data'

const props = defineProps({ year: Number, period: String, rows: Array, frozen: Array, columns: Array, start: String, end: String })
const emit = defineEmits(['select'])
const monthlyRows = computed(() => new Map(props.rows.map(row => [row.month, row])))
const frozenMonths = computed(() => new Set(props.frozen.map(row => row.month)))
const months = computed(() => Array.from({ length: 12 }, (_, offset) => {
  const key = props.year + '-' + String(offset + 1).padStart(2, '0')
  return { key, row: monthlyRows.value.get(key), outside: Boolean(props.start && key < props.start.slice(0, 7) || props.end && key > props.end.slice(0, 7)) }
}))
const summaries = ['收入小计', '成本小计', '毛利', '毛利率']
function cents(row) {
  return props.columns.map(([key]) => Math.round(Number(row[key] || 0) * 100))
}
function figures([software, hardware, labor, purchase, other, unclassified]) {
  const revenue = software + hardware
  const cost = labor + purchase + other + unclassified
  return [money(revenue / 100), money(cost / 100), money((revenue - cost) / 100), revenue ? ((revenue - cost) / revenue * 100).toFixed(2) + '%' : '—']
}
const total = computed(() => {
  const rows = months.value.map(month => month.row).filter(Boolean)
  return rows.length ? rows.reduce((sums, row) => cents(row).map((amount, index) => amount + sums[index]),
    props.columns.map(() => 0)) : null
})
</script>

<template>
  <p class="scroll-hint">左右滑动查看全部月度列。</p><div class="table-scroll annual-budget-scroll scroll-x" tabindex="0" role="region" aria-label="全年预算明细" data-guide="monthly-budget-year">
    <table class="annual-budget-table" aria-label="全年预算明细，单位元">
      <thead>
        <tr><th rowspan="2" scope="col">月份</th><th colspan="2" scope="colgroup">收入预算</th><th colspan="4" scope="colgroup">成本预算</th><th colspan="4" scope="colgroup">月度汇总</th><th rowspan="2" scope="col">编制状态</th></tr>
        <tr><th v-for="[key, label] in columns" :key="key" scope="col">{{ label }}</th><th v-for="label in summaries" :key="label" scope="col">{{ label }}</th></tr>
      </thead>
      <tbody>
        <tr v-for="item in months" :key="item.key" :class="{ 'annual-budget-selected': item.key === period }">
          <th scope="row"><button class="text-button annual-budget-month" type="button" :aria-pressed="item.key === period" @click="emit('select', item.key)">{{ Number(item.key.slice(-2)) }} 月</button></th>
          <td v-for="[key] in columns" :key="key">{{ item.row ? money(item.row[key]) : '—' }}</td>
          <td v-for="(figure, index) in item.row ? figures(cents(item.row)) : summaries.map(() => '—')" :key="index">{{ figure }}</td>
          <td>{{ item.row ? frozenMonths.has(item.key) ? '已有冻结基线' : '已录入' : item.outside ? '项目周期外' : '待录入' }}</td>
        </tr>
      </tbody>
      <tfoot><tr><th scope="row">全年合计</th><td v-for="key in columns.length" :key="key">{{ total ? money(total[key - 1] / 100) : '—' }}</td><td v-for="(figure, index) in total ? figures(total) : summaries.map(() => '—')" :key="index">{{ figure }}</td><td></td></tr></tfoot>
    </table>
  </div>
</template>
