<script setup>
import { onMounted, reactive, ref } from 'vue'
import { api } from '../erp-api'
import { actionLabels, apiError, fmtDateTime } from '../delivery-utils'

const props = defineProps({ options: Object, account: Object })
const rows = ref([])
const total = ref(0)
const loading = ref(true)
const error = ref('')
const filters = reactive({ q: '', targetType: '', source: '' })
const financeLabels = { entry: '首次填报投入', revise: '退回后重提', review: '审核投入', post: '核算并入账',
  budget: '编制预算', freeze: '冻结预算', allocate: '成本分摊', close: '项目决算确认', export: '导出报表',
  coordinate: '协调人员投入', final_draft: '保存决算预填写', confirm_entry: '确认投入归属' }
const actionTone = action => /deleted|returned/.test(action) ? 'red' : /completed|published|default/.test(action) ? 'green' : /created|started/.test(action) ? 'blue' : 'violet'
async function load() {
  loading.value = true; error.value = ''
  try { const query = new URLSearchParams(); for (const [k, v] of Object.entries(filters)) if (v) query.set(k, v)
    const result = await api('delivery/activity/' + (query.toString() ? '?' + query : '')); rows.value = result.activity; total.value = result.activityTotal }
  catch (failure) { error.value = apiError(failure) } finally { loading.value = false }
}
function reset() { Object.assign(filters, { q: '', targetType: '', source: '' }); load() }
onMounted(load)
</script>

<template>
  <div class="pms-page">
    <div class="pms-page-heading"><div><h1 class="pms-title">审计日志</h1><p>统一查看原有财务 / 运营操作日志与新增研发交付协作记录，按时间倒序汇合展示。</p></div>
      <div class="pms-heading-actions"><button type="button" class="pms-btn" :disabled="loading" @click="load">↻ 刷新</button></div></div>
    <div v-if="error" class="pms-alert error" role="alert">{{ error }}</div>
    <section class="pms-card">
      <div class="pms-filter-row"><input v-model="filters.q" placeholder="搜索操作摘要或操作人账号…" aria-label="搜索审计日志">
        <select v-model="filters.source" aria-label="日志来源"><option value="">全部来源</option><option value="delivery">研发交付</option><option value="finance">财务运营（管理员）</option></select>
        <select v-model="filters.targetType" aria-label="对象类型"><option value="">全部对象</option><option value="requirement">需求</option><option value="topic">专题</option><option value="story">故事</option><option value="project">项目</option><option value="iteration">迭代</option><option value="version">系统版本</option><option value="template">流程模板</option><option value="system">业务系统</option><option value="task">任务</option></select>
        <button type="button" class="pms-btn small primary" :disabled="loading" @click="load">查询</button><button type="button" class="pms-btn small" @click="reset">重置</button><span class="pms-soft-count">共 {{ total }} 条</span></div>
      <div v-if="loading" class="pms-loading">正在加载审计日志…</div>
      <div v-else-if="!rows.length" class="pms-empty">当前没有符合条件的操作记录。</div>
      <div v-else class="pms-table-scroll table-responsive"><table class="pms-table audit"><thead><tr><th>时间</th><th>来源</th><th>操作人</th><th>动作</th><th>对象</th><th>操作摘要</th></tr></thead>
        <tbody><tr v-for="row in rows" :key="row.id"><td class="cell-primary" data-label="时间"><small>{{ fmtDateTime(row.createdAt) }}</small></td><td data-label="来源"><span class="pms-badge" :class="`tone-${row.source === 'finance' ? 'violet' : 'blue'}`">{{ row.sourceLabel }}</span></td><td data-label="操作人">{{ row.actor?.name || '系统' }}<small class="pms-cell-note">{{ row.actor?.username || '—' }}</small></td>
          <td data-label="动作"><span class="pms-badge" :class="`tone-${actionTone(row.action)}`">{{ (row.source === 'finance' ? financeLabels[row.action] : actionLabels[row.action]) || row.action }}</span></td><td data-label="对象">{{ row.targetType || '—' }}<small v-if="row.targetId" class="pms-cell-note">#{{ row.targetId }}</small></td>
          <td data-label="操作摘要"><strong>{{ row.summary }}</strong><details v-if="row.detail && Object.keys(row.detail).length" class="pms-audit-detail"><summary>查看详情</summary><pre>{{ JSON.stringify(row.detail, null, 2) }}</pre></details></td></tr></tbody></table></div>
    </section>
  </div>
</template>
