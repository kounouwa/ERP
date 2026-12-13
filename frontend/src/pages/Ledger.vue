<script setup>
import { ArrowUpRight, ChevronRight, Download, Search } from '@lucide/vue'
import { computed, ref } from 'vue'
import { tables } from '../data'

const props = defineProps({ pageKey: String })
const sheet = tables[props.pageKey]
const search = ref('')
const status = ref('')
const detail = ref(null)
const dialog = ref(null)
const statuses = [...new Set(sheet.rows.map(row => row.at(-1)))]
const rows = computed(() => sheet.rows.filter(row => (
  (!status.value || row.at(-1) === status.value) &&
  row.some(value => value.toLowerCase().includes(search.value.trim().toLowerCase()))
)))

function open(row) {
  detail.value = row
  dialog.value.showModal()
}

function download() {
  const escape = value => '"' + value.replaceAll('"', '""') + '"'
  const csv = [sheet.heads, ...rows.value].map(row => row.map(escape).join(',')).join('\r\n')
  const url = URL.createObjectURL(new Blob(['\ufeff', csv], { type: 'text/csv;charset=utf-8' }))
  const link = document.createElement('a')
  link.href = url
  link.download = props.pageKey + '.csv'
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
</script>

<template>
  <div class="breadcrumb"><a href="/">工作台</a><ChevronRight :size="14" />{{ sheet.title }}</div>
  <div class="page-heading"><h1>{{ sheet.title }}</h1><span class="demo">演示数据</span></div>
  <section class="metrics metrics-three" aria-label="关键指标">
    <div v-for="(label, i) in sheet.metric" :key="label"><span>{{ label }}</span><strong>{{ sheet.totals[i] }}</strong></div>
  </section>
  <section class="surface">
    <div class="section-heading">
      <div><h2>{{ sheet.label }}</h2><span class="quiet">{{ rows.length }} 条记录</span></div>
      <div class="filters">
        <label class="search"><Search :size="16" /><input v-model="search" aria-label="搜索记录" placeholder="搜索编号或名称"></label>
        <select v-model="status" aria-label="按状态筛选"><option value="">全部状态</option><option v-for="item in statuses" :key="item">{{ item }}</option></select>
        <button class="button" type="button" :disabled="!rows.length" @click="download"><Download :size="16" />导出 CSV</button>
      </div>
    </div>
    <div class="table-scroll">
      <table>
        <thead><tr><th v-for="head in sheet.heads" :key="head">{{ head }}</th><th>详情</th></tr></thead>
        <tbody>
          <tr v-for="row in rows" :key="row[0]">
            <td v-for="(cell, i) in row" :key="i">
              <span v-if="i === row.length - 1" class="status" :data-status="cell">{{ cell }}</span>
              <span v-else :class="{ code: i === 0 }">{{ cell }}</span>
            </td>
            <td><button class="icon-button" :aria-label="'查看 ' + row[0]" :title="'查看 ' + row[0]" @click="open(row)"><ArrowUpRight :size="18" /></button></td>
          </tr>
          <tr v-if="!rows.length"><td :colspan="sheet.heads.length + 1" class="empty">没有符合筛选条件的记录</td></tr>
        </tbody>
      </table>
    </div>
  </section>
  <dialog ref="dialog" class="detail">
    <form method="dialog"><button class="button">关闭</button></form>
    <h2>{{ detail?.[0] }}</h2>
    <dl v-if="detail">
      <template v-for="(value, i) in detail" :key="i"><dt>{{ sheet.heads[i] }}</dt><dd>{{ value }}</dd></template>
    </dl>
  </dialog>
</template>
