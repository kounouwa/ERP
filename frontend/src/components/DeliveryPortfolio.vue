<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { api } from '../erp-api'
import { apiError, badgeClass, fetchOptions, fmtDate, fmtDateTime } from '../delivery-utils'
import DeliveryFlow from './DeliveryFlow.vue'

const props = defineProps({ options: Object, route: Object, account: Object })
const emit = defineEmits(['options'])
const data = ref(null)
const loading = ref(true)
const error = ref('')
const notice = ref('')
const selected = ref(null)
const detailLoading = ref(false)
const profileForm = reactive({ businessLine: '', grade: 'C', priority: 'medium', health: 'unknown', deliveryStatus: 'not_started' })
const saving = ref(false)
const filters = reactive({ q: '', health: '', grade: '', status: '' })
const expandedRows = ref(new Set())
function toggleRow(id) {
  const next = new Set(expandedRows.value)
  if (next.has(id)) next.delete(id)
  else next.add(id)
  expandedRows.value = next
}
const filtered = computed(() => {
  const rows = data.value?.projects || []
  const q = filters.q.trim().toLowerCase()
  return rows.filter(row => (!q || `${row.title} ${row.code} ${row.lead?.name || ''} ${row.department || ''}`.toLowerCase().includes(q))
    && (!filters.health || row.health === filters.health) && (!filters.grade || row.grade === filters.grade)
    && (!filters.status || row.deliveryStatus === filters.status))
})
const options = computed(() => props.options || { persons: [], me: {} })
async function load() {
  loading.value = true; error.value = ''
  try { if (!props.options) { emit('options', await fetchOptions()) }; data.value = await api('delivery/portfolio/') }
  catch (failure) { error.value = apiError(failure) } finally { loading.value = false }
  const open = new URLSearchParams(props.route?.search || window.location.search).get('open')
  if (open) await openProject(open)
}
async function openProject(id) {
  detailLoading.value = true; error.value = ''; notice.value = ''
  try {
    const result = await api(`delivery/portfolio/${id}/`)
    selected.value = result.project
    Object.assign(profileForm, { businessLine: selected.value.businessLine || '', grade: selected.value.grade,
      priority: selected.value.priority, health: selected.value.health, deliveryStatus: selected.value.deliveryStatus })
  } catch (failure) { error.value = apiError(failure) } finally { detailLoading.value = false }
}
async function refreshDetail() {
  if (!selected.value) return
  try { const result = await api(`delivery/portfolio/${selected.value.id}/`); selected.value = result.project }
  catch (failure) { error.value = apiError(failure) }
}
async function saveProfile() {
  saving.value = true; error.value = ''; notice.value = ''
  try {
    const result = await api(`delivery/portfolio/${selected.value.id}/`, profileForm)
    selected.value = result.project; notice.value = '项目交付档案已更新。'
    const payload = await api('delivery/portfolio/'); data.value = payload
  } catch (failure) { error.value = apiError(failure) } finally { saving.value = false }
}
onMounted(load)
</script>

<template>
  <div class="pms-page">
    <template v-if="selected">
      <button type="button" class="pms-back" @click="selected = null; load()">← 返回企业项目看板</button>
      <div class="pms-page-heading">
        <div><h1 class="pms-title">{{ selected.title }}</h1>
          <p>{{ selected.code }} · {{ selected.projectTypeLabel }} · {{ selected.department || '—' }}</p></div>
        <div class="pms-heading-actions"><button class="pms-btn" :disabled="detailLoading" @click="refreshDetail">↻ 刷新</button></div>
      </div>
      <div v-if="error" class="pms-alert error" role="alert">{{ error }}</div>
      <div v-if="notice" class="pms-alert ok" role="status">{{ notice }}</div>
      <section class="pms-hero-card">
        <div class="pms-hero-top">
          <h1>{{ selected.title }}</h1>
          <span class="pms-badge" :class="`tone-${badgeClass(selected.deliveryStatus)}`">{{ selected.deliveryStatusLabel }}</span>
          <span class="pms-badge" :class="`tone-${badgeClass(selected.grade)}`">{{ selected.gradeLabel }}</span>
          <span class="pms-badge" :class="`tone-${badgeClass(selected.priority)}`">{{ selected.priorityLabel }}优先级</span>
          <span class="pms-badge" :class="`tone-${badgeClass(selected.health)}`">{{ selected.healthLabel }}</span>
        </div>
        <div class="pms-hero-meta"><span><b>项目经理：</b>{{ selected.lead?.name || '未指定' }}</span><span><b>业务线：</b>{{ selected.businessLine || selected.department || '—' }}</span><span><b>项目周期：</b>{{ fmtDate(selected.startsOn) }} → {{ fmtDate(selected.endsOn) }}</span></div>
        <div class="pms-hero-progress"><span><b>项目进度 {{ selected.progress.percent }}%</b><small>当前节点 {{ selected.progress.currentNode?.name || '—' }} · {{ selected.progress.currentNode?.statusLabel || '—' }}</small></span>
          <div class="pms-progress-line"><span :style="{ width: selected.progress.percent + '%' }"></span></div>
          <span class="pms-soft-count">{{ selected.progress.completed }} / {{ selected.progress.total }} 个节点</span></div>
        <p v-if="selected.description" class="pms-hero-desc">{{ selected.description }}</p>
      </section>
      <DeliveryFlow :nodes="selected.nodes" :tasks="selected.tasks" :comments="selected.comments" :options="options"
        target-type="project" :target-id="selected.id" @refresh="refreshDetail" />
      <div class="pms-detail-grid">
        <section class="pms-card">
          <div class="pms-card-head"><div><h2>项目交付档案</h2><p>维护项目组合关注的等级、业务线、交付健康与状态；不涉及财务字段。</p></div></div>
          <div class="pms-node-meta">
            <label class="pms-field"><span>业务线</span><input v-model="profileForm.businessLine" maxlength="120" :disabled="saving"></label>
            <label class="pms-field"><span>项目等级</span><select v-model="profileForm.grade" :disabled="saving"><option value="A">A · 关键项目</option><option value="B">B · 重要项目</option><option value="C">C · 常规项目</option></select></label>
            <label class="pms-field"><span>优先级</span><select v-model="profileForm.priority" :disabled="saving"><option value="low">低</option><option value="medium">中</option><option value="high">高</option><option value="urgent">紧急</option></select></label>
            <label class="pms-field"><span>交付健康</span><select v-model="profileForm.health" :disabled="saving"><option value="unknown">未评估</option><option value="green">健康</option><option value="amber">关注</option><option value="red">风险</option></select></label>
            <label class="pms-field"><span>交付状态</span><select v-model="profileForm.deliveryStatus" :disabled="saving"><option value="not_started">未开始</option><option value="in_progress">进行中</option><option value="paused">已暂停</option><option value="completed">已完成</option></select></label>
          </div>
          <div class="pms-form-actions"><button type="button" class="pms-btn primary" :disabled="saving" @click="saveProfile">保存交付档案</button><span class="pms-muted">仅超级管理员可保存</span></div>
        </section>
        <section class="pms-card">
          <div class="pms-card-head"><div><h2>项目里程碑</h2><p>来自 ERP 既有项目计划的里程碑节点。</p></div><span class="pms-soft-count">{{ selected.milestones?.length || 0 }} 个</span></div>
          <div v-if="!selected.milestones?.length" class="pms-empty small">该项目尚未设置近期里程碑。</div>
          <ul v-else class="pms-milestone-list"><li v-for="m in selected.milestones" :key="m.id"><span>{{ m.name }}</span><small>{{ fmtDate(m.dueOn) }}</small><div class="pms-progress-line"><span :style="{ width: m.progress + '%' }"></span></div></li></ul>
        </section>
      </div>
    </template>
    <template v-else>
      <div class="pms-page-heading"><div><h1 class="pms-title">企业项目看板</h1><p>查看组织级项目组合、交付健康、风险与里程碑，优先关注需要支持的项目。</p></div>
        <div class="pms-heading-actions"><button type="button" class="pms-btn" :disabled="loading" @click="load">↻ 刷新</button></div></div>
      <div v-if="error" class="pms-alert error" role="alert">{{ error }}</div>
      <div v-if="loading && !data" class="pms-loading">正在汇总项目组合…</div>
      <template v-else-if="data">
        <div class="pms-stat-grid four">
          <div class="pms-stat-card"><span class="pms-stat-icon tone-blue">▦</span><div><span class="pms-stat-label">项目总数</span><strong>{{ data.summary.total }}</strong><small>当前可见的项目组合</small></div></div>
          <div class="pms-stat-card"><span class="pms-stat-icon tone-green">✓</span><div><span class="pms-stat-label">交付健康</span><strong>{{ data.summary.byHealth.green }}</strong><small>健康 · 关注 {{ data.summary.byHealth.amber }} · 风险 {{ data.summary.byHealth.red }} · 未评估 {{ data.summary.byHealth.unknown }}</small></div></div>
          <div class="pms-stat-card"><span class="pms-stat-icon tone-red">!</span><div><span class="pms-stat-label">需要关注</span><strong>{{ data.summary.attention }}</strong><small>健康异常、任务或节点逾期</small></div></div>
          <div class="pms-stat-card"><span class="pms-stat-icon tone-violet">◔</span><div><span class="pms-stat-label">平均交付进度</span><strong>{{ data.summary.averageProgress }}%</strong><small>重点 {{ data.summary.byGrade.A }} · 重要 {{ data.summary.byGrade.B }} · 常规 {{ data.summary.byGrade.C }}</small></div></div>
        </div>
        <div class="pms-dashboard-grid">
          <div class="pms-dashboard-main">
            <section class="pms-card">
              <div class="pms-filter-row">
                <input v-model="filters.q" placeholder="搜索项目名称、编号、负责人或业务线">
                <select v-model="filters.health"><option value="">交付健康</option><option value="unknown">未评估</option><option value="green">健康</option><option value="amber">关注</option><option value="red">风险</option></select>
                <select v-model="filters.grade"><option value="">项目等级</option><option value="A">A · 关键项目</option><option value="B">B · 重要项目</option><option value="C">C · 常规项目</option></select>
                <select v-model="filters.status"><option value="">交付状态</option><option value="not_started">未开始</option><option value="in_progress">进行中</option><option value="paused">已暂停</option><option value="completed">已完成</option></select>
                <button type="button" class="pms-btn small" @click="Object.assign(filters, { q: '', health: '', grade: '', status: '' })">重置</button>
              </div>
              <div v-if="!filtered.length" class="pms-empty">没有符合筛选条件的项目。</div>
              <div v-else class="pms-table-scroll table-responsive">
                <table class="pms-table">
                  <thead><tr><th>项目名称</th><th>等级 / 业务线</th><th>项目经理</th><th>交付状态</th><th>优先级</th><th>交付健康</th><th>总体进度</th><th>任务</th><th>周期</th><th>操作</th></tr></thead>
                  <tbody><tr v-for="row in filtered" :key="row.id" :class="{ 'is-expanded': expandedRows.has(row.id) }">
                    <td class="cell-primary" data-label="项目名称"><div class="pms-entity-title"><strong>{{ row.title }}</strong><small>{{ row.code }} · 当前节点：{{ row.progress.currentNode?.name || '—' }}</small><span v-if="row.needsAttention" class="pms-badge tone-amber">需要关注</span></div>
                      <button type="button" class="mobile-row-toggle" :aria-expanded="expandedRows.has(row.id)" @click="toggleRow(row.id)">{{ expandedRows.has(row.id) ? '收起更多' : '展开更多' }}</button></td>
                    <td class="cell-extra" data-label="等级 / 业务线"><span class="pms-badge" :class="`tone-${badgeClass(row.grade)}`">{{ row.gradeLabel }}</span><small class="pms-cell-note">{{ row.businessLine || row.department || '—' }}</small></td>
                    <td class="cell-extra" data-label="项目经理">{{ row.lead?.name || '未指定' }}</td>
                    <td data-label="交付状态"><span class="pms-badge" :class="`tone-${badgeClass(row.deliveryStatus)}`">{{ row.deliveryStatusLabel }}</span></td>
                    <td class="cell-extra" data-label="优先级"><span class="pms-badge" :class="`tone-${badgeClass(row.priority)}`">{{ row.priorityLabel }}</span></td>
                    <td data-label="交付健康"><span class="pms-badge" :class="`tone-${badgeClass(row.health)}`">{{ row.healthLabel }}</span></td>
                    <td data-label="总体进度"><div class="pms-progress-cell"><div class="pms-progress-line"><span :style="{ width: row.progress.percent + '%' }"></span></div><small>{{ row.progress.percent }}%</small></div></td>
                    <td class="cell-extra" data-label="任务">{{ row.taskOpen }} / {{ row.taskTotal }}<span v-if="row.overdueTasks" class="pms-overdue-text">逾期 {{ row.overdueTasks }}</span></td>
                    <td class="cell-extra" data-label="周期"><small>{{ fmtDate(row.startsOn) }}<br>至 {{ fmtDate(row.endsOn) }}</small></td>
                    <td data-label="操作"><button type="button" class="pms-link-button" @click="openProject(row.id)">详情 →</button></td>
                  </tr></tbody>
                </table>
              </div>
            </section>
          </div>
          <aside class="pms-dashboard-side">
            <section class="pms-card"><div class="pms-card-head"><div><h2>交付健康分布</h2><p>当前可见项目组合。</p></div></div>
              <div class="pms-health-bars"><div v-for="(label, key) in { unknown: '未评估', green: '健康', amber: '关注', red: '风险' }" :key="key"><span>{{ label }}</span><div class="pms-progress-line"><span :class="`bar-${key}`" :style="{ width: (data.summary.total ? data.summary.byHealth[key] * 100 / data.summary.total : 0) + '%' }"></span></div><b>{{ data.summary.byHealth[key] }}</b></div></div>
              <dl class="pms-mini-stats"><div><dt>进行中</dt><dd>{{ data.summary.byStatus.in_progress }}</dd></div><div><dt>已完成</dt><dd>{{ data.summary.byStatus.completed }}</dd></div><div><dt>逾期节点</dt><dd>{{ data.summary.overdueNodes }}</dd></div></dl>
            </section>
            <section class="pms-card"><div class="pms-card-head"><div><h2>近期里程碑</h2><p>未来 30 天的计划里程碑。</p></div></div>
              <div v-if="!data.summary.upcomingMilestones.length" class="pms-empty small">近期没有里程碑。</div>
              <ul v-else class="pms-milestone-list"><li v-for="m in data.summary.upcomingMilestones.slice(0, 8)" :key="m.id"><span>{{ m.name }}<small>{{ m.projectName }}</small></span><small>{{ fmtDate(m.dueOn) }}</small></li></ul>
            </section>
          </aside>
        </div>
      </template>
    </template>
  </div>
</template>
