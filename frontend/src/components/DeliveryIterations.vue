<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { api } from '../erp-api'
import { apiError, badgeClass, fetchOptions, fmtDate, fmtDateTime } from '../delivery-utils'

const props = defineProps({ options: Object, route: Object, account: Object })
const emit = defineEmits(['options'])
const options = computed(() => props.options || { persons: [], projects: [], systems: [], iterations: [] })
const loading = ref(true)
const saving = ref(false)
const error = ref('')
const notice = ref('')
const rows = ref([])
const systems = ref([])
const stories = ref([])
const selected = ref(null)
const selectedTasks = ref([])
const formOpen = ref(false)
const editingId = ref(null)
const form = reactive({ name: '', goal: '', status: 'planned', ownerId: '', projectId: '', systemId: '', versionId: '',
  startDate: '', endDate: '', storyIds: [] })
const allVersions = computed(() => systems.value.flatMap(system => system.versions.map(v => ({ ...v, systemName: system.name }))))
const versionOptions = computed(() => allVersions.value.filter(v => !form.systemId || v.systemId === Number(form.systemId)))
const counts = computed(() => ({ total: rows.value.length, planned: rows.value.filter(i => i.status === 'planned').length,
  active: rows.value.filter(i => i.status === 'active').length, completed: rows.value.filter(i => i.status === 'completed').length }))
async function load() {
  loading.value = true; error.value = ''
  try {
    if (!props.options) emit('options', await fetchOptions())
    const [iterResult, systemResult, storyResult] = await Promise.all([api('delivery/iterations/'), api('delivery/systems/'), api('delivery/stories/')])
    rows.value = iterResult.iterations; systems.value = systemResult.systems; stories.value = storyResult.items
    const open = new URLSearchParams(props.route?.search || window.location.search).get('open')
    if (open && !selected.value) await openIteration(open)
  } catch (failure) { error.value = apiError(failure) } finally { loading.value = false }
}
async function openIteration(id) {
  error.value = ''; notice.value = ''
  try {
    const [iterResult, taskResult] = await Promise.all([api(`delivery/iterations/${id}/`), api(`delivery/tasks/?targetType=iteration`)])
    selected.value = iterResult.iteration
    selectedTasks.value = taskResult.tasks.filter(t => t.targetType === 'iteration' && t.targetId === selected.value.id || t.iteration?.id === selected.value.id)
    formOpen.value = false
  } catch (failure) { error.value = apiError(failure) }
}
async function refreshSelected() { if (selected.value) await openIteration(selected.value.id) }
function openCreate() {
  editingId.value = null
  Object.assign(form, { name: '', goal: '', status: 'planned', ownerId: options.value.me?.id || '', projectId: '', systemId: '',
    versionId: '', startDate: '', endDate: '', storyIds: [] })
  formOpen.value = true; error.value = ''; notice.value = ''
}
function openEdit() {
  const row = selected.value
  editingId.value = row.id
  Object.assign(form, { name: row.name, goal: row.goal || '', status: row.status, ownerId: row.owner?.id || '',
    projectId: row.project?.id || '', systemId: row.system?.id || '', versionId: row.version?.id || '',
    startDate: row.startDate || '', endDate: row.endDate || '', storyIds: row.stories.map(s => s.id) })
  formOpen.value = true; error.value = ''; notice.value = ''
}
function systemChanged() {
  if (form.versionId && !versionOptions.value.some(v => v.id === Number(form.versionId))) form.versionId = ''
}
function payload() {
  return { name: form.name, goal: form.goal, status: form.status, ownerId: form.ownerId || null, projectId: form.projectId || null,
    systemId: form.systemId || null, versionId: form.versionId || null, startDate: form.startDate || null, endDate: form.endDate || null,
    storyIds: form.storyIds }
}
async function save() {
  if (!form.name.trim()) { error.value = '请填写迭代名称。'; return }
  saving.value = true; error.value = ''; notice.value = ''
  try {
    const result = editingId.value ? await api(`delivery/iterations/${editingId.value}/`, payload()) : await api('delivery/iterations/', payload())
    formOpen.value = false; notice.value = editingId.value ? '迭代已更新。' : '迭代已创建。'
    await load(); selected.value = result.iteration; await refreshSelected()
  } catch (failure) { error.value = apiError(failure) } finally { saving.value = false }
}
async function removeIteration(id) {
  if (!window.confirm('删除该迭代后，关联故事和任务会保留但不再属于该迭代。确定删除？')) return
  error.value = ''
  try { await api(`delivery/iterations/${id}/`, { action: 'delete' }); selected.value = null; notice.value = '迭代已删除。'; await load() }
  catch (failure) { error.value = apiError(failure) }
}
async function addTask() {
  const title = window.prompt('请输入迭代任务名称')
  if (!title || !title.trim()) return
  try { await api('delivery/tasks/', { title: title.trim(), targetType: 'iteration', targetId: selected.value.id,
    iterationId: selected.value.id, ownerId: options.value.me?.id }); await refreshSelected() } catch (failure) { error.value = apiError(failure) }
}
async function toggleTask(task) {
  try { await api(`delivery/tasks/${task.id}/`, { status: task.status === 'done' ? 'todo' : 'done' }); await refreshSelected() }
  catch (failure) { error.value = apiError(failure) }
}
onMounted(load)
</script>

<template>
  <div class="pms-page">
    <template v-if="selected">
      <button type="button" class="pms-back" @click="selected = null; load()">← 返回迭代计划</button>
      <div class="pms-page-heading"><div><h1 class="pms-title">{{ selected.name }}</h1><p>{{ selected.key }} · 迭代计划与系统版本关联</p></div>
        <div class="pms-heading-actions"><button type="button" class="pms-btn" @click="openEdit">编辑迭代</button><button type="button" class="pms-btn" @click="refreshSelected">↻ 刷新</button><button type="button" class="pms-btn ghost-danger" @click="removeIteration(selected.id)">删除</button></div></div>
      <div v-if="error" class="pms-alert error" role="alert">{{ error }}</div><div v-if="notice" class="pms-alert ok" role="status">{{ notice }}</div>
      <section class="pms-hero-card">
        <div class="pms-hero-top"><h1>{{ selected.name }}</h1><span class="pms-badge" :class="`tone-${badgeClass(selected.status)}`">{{ selected.statusLabel }}</span></div>
        <div class="pms-hero-meta"><span><b>迭代负责人：</b>{{ selected.owner?.name || '未指定' }}</span><span><b>所属项目：</b>{{ selected.project?.name || '独立迭代' }}</span><span><b>所属系统：</b>{{ selected.system?.name || '—' }}</span><span><b>目标版本：</b>{{ selected.version?.name || '未关联版本' }}</span><span><b>周期：</b>{{ fmtDate(selected.startDate) }} → {{ fmtDate(selected.endDate) }}</span></div>
        <p v-if="selected.goal" class="pms-hero-desc">{{ selected.goal }}</p>
        <div class="pms-hero-progress"><span><b>故事完成 {{ selected.storyPercent }}%</b><small>{{ selected.storyCompleted }} / {{ selected.storyTotal }} 个故事</small></span><div class="pms-progress-line"><span :style="{ width: selected.storyPercent + '%' }"></span></div><span class="pms-soft-count">任务 {{ selected.taskDone }} / {{ selected.taskTotal }}</span></div>
      </section>
      <div class="pms-detail-grid">
        <section class="pms-card"><div class="pms-card-head"><div><h2>迭代故事</h2><p>在故事详情中可将故事加入或移出本迭代。</p></div><span class="pms-soft-count">{{ selected.storyTotal }} 个</span></div>
          <div v-if="!selected.stories.length" class="pms-empty small">当前迭代还没有关联故事。</div>
          <ul v-else class="pms-relation-list"><li v-for="story in selected.stories" :key="story.id"><span class="pms-soft-count">{{ story.key }}</span><a :href="`/stories/?open=${story.id}`">{{ story.title }}</a><span class="pms-badge" :class="`tone-${badgeClass(story.status)}`">{{ story.statusLabel }}</span></li></ul>
        </section>
        <section class="pms-card"><div class="pms-card-head"><div><h2>迭代任务</h2><p>执行任务、负责人和截止日期。</p></div><button class="pms-btn small" type="button" @click="addTask">＋ 添加任务</button></div>
          <div v-if="!selectedTasks.length" class="pms-empty small">当前迭代暂无任务。</div>
          <ul v-else class="pms-task-list"><li v-for="task in selectedTasks" :key="task.id" :class="{ done: task.status === 'done' }"><button type="button" class="pms-task-check" @click="toggleTask(task)">{{ task.status === 'done' ? '✓' : '' }}</button><div class="pms-task-main"><strong>{{ task.title }}</strong><span>{{ task.owner?.name || '未分配' }} · {{ task.dueDate ? `截止 ${fmtDate(task.dueDate)}` : '未设截止日' }}</span></div><span class="pms-badge" :class="`tone-${badgeClass(task.status === 'done' ? 'done' : task.overdue ? 'overdue' : task.status)}`">{{ task.overdue ? '已逾期' : task.statusLabel }}</span></li></ul>
        </section>
      </div>
    </template>
    <template v-else>
      <div class="pms-page-heading"><div><h1 class="pms-title">迭代计划</h1><p>管理独立或项目内迭代，关联故事、任务、所属系统、版本、负责人和排期。</p></div>
        <div class="pms-heading-actions"><button type="button" class="pms-btn" :disabled="loading" @click="load">↻ 刷新</button><button type="button" class="pms-btn primary" @click="openCreate">＋ 新建迭代</button></div></div>
      <div v-if="error" class="pms-alert error" role="alert">{{ error }}</div><div v-if="notice" class="pms-alert ok" role="status">{{ notice }}</div>
      <div class="pms-stat-grid four">
        <div class="pms-stat-card"><span class="pms-stat-icon tone-blue">▦</span><div><span class="pms-stat-label">迭代总数</span><strong>{{ counts.total }}</strong><small>当前可见的迭代计划</small></div></div>
        <div class="pms-stat-card"><span class="pms-stat-icon tone-violet">◷</span><div><span class="pms-stat-label">计划中</span><strong>{{ counts.planned }}</strong><small>待启动的迭代</small></div></div>
        <div class="pms-stat-card"><span class="pms-stat-icon tone-amber">◔</span><div><span class="pms-stat-label">进行中</span><strong>{{ counts.active }}</strong><small>正在执行的迭代</small></div></div>
        <div class="pms-stat-card"><span class="pms-stat-icon tone-green">✓</span><div><span class="pms-stat-label">已完成</span><strong>{{ counts.completed }}</strong><small>已完成交付的迭代</small></div></div>
      </div>
      <section class="pms-card">
        <div v-if="loading" class="pms-loading">正在加载迭代计划…</div>
        <div v-else-if="!rows.length" class="pms-empty"><strong>暂无迭代计划</strong><p>点击「新建迭代」，将故事、任务、负责人和版本组织到一个交付周期中。</p></div>
        <div v-else class="pms-table-scroll table-responsive"><table class="pms-table">
          <thead><tr><th>迭代名称 / 目标</th><th>所属项目</th><th>系统与版本</th><th>负责人</th><th>排期</th><th>状态</th><th>故事进度</th><th>任务</th><th>操作</th></tr></thead>
          <tbody><tr v-for="row in rows" :key="row.id">
            <td class="cell-primary" data-label="迭代名称 / 目标"><div class="pms-entity-title"><strong>{{ row.name }}</strong><small>{{ row.key }} · {{ row.goal || '未填写迭代目标' }}</small></div></td>
            <td data-label="所属项目">{{ row.project?.name || '独立迭代' }}</td><td data-label="系统与版本">{{ row.system?.name || '—' }}<small class="pms-cell-note">{{ row.version?.name || '未关联版本' }}</small></td>
            <td data-label="负责人">{{ row.owner?.name || '未指定' }}</td><td data-label="排期"><small>{{ fmtDate(row.startDate) }}<br>至 {{ fmtDate(row.endDate) }}</small></td>
            <td data-label="状态"><span class="pms-badge" :class="`tone-${badgeClass(row.status)}`">{{ row.statusLabel }}</span></td>
            <td data-label="故事进度"><div class="pms-progress-cell"><div class="pms-progress-line"><span :style="{ width: row.storyPercent + '%' }"></span></div><small>{{ row.storyCompleted }} / {{ row.storyTotal }}</small></div></td>
            <td data-label="任务">{{ row.taskDone }} / {{ row.taskTotal }}</td><td data-label="操作"><button type="button" class="pms-link-button" @click="openIteration(row.id)">详情 →</button></td>
          </tr></tbody>
        </table></div>
      </section>
    </template>
    <div v-if="formOpen" class="pms-modal-backdrop" @click.self="formOpen = false">
      <section class="pms-modal" role="dialog" aria-modal="true" aria-labelledby="pms-iteration-form-title">
        <div class="pms-card-head"><div><h2 id="pms-iteration-form-title">{{ editingId ? '编辑迭代' : '新建迭代' }}</h2><p>独立迭代可不选项目；选择目标版本时会自动继承所属系统。</p></div><button type="button" class="pms-modal-close" aria-label="关闭" @click="formOpen = false">×</button></div>
        <div class="pms-form-grid">
          <label class="pms-field full"><span>迭代名称 <i class="pms-required">*</i></span><input v-model="form.name" maxlength="160" :disabled="saving" placeholder="例如：第一迭代：需求闭环"></label>
          <label class="pms-field full"><span>迭代目标</span><textarea v-model="form.goal" rows="2" :disabled="saving" placeholder="本次迭代希望达成的业务或交付目标"></textarea></label>
          <label class="pms-field"><span>迭代状态</span><select v-model="form.status" :disabled="saving"><option value="planned">计划中</option><option value="active">进行中</option><option value="completed">已完成</option><option value="cancelled">已取消</option></select></label>
          <label class="pms-field"><span>迭代负责人</span><select v-model="form.ownerId" :disabled="saving"><option value="">未指定</option><option v-for="p in options.persons" :key="p.id" :value="p.id">{{ p.name }}（{{ p.roleLabel }}）</option></select></label>
          <label class="pms-field"><span>所属项目</span><select v-model="form.projectId" :disabled="saving"><option value="">独立迭代</option><option v-for="p in options.projects" :key="p.id" :value="p.id">{{ p.code }} · {{ p.name }}</option></select></label>
          <label class="pms-field"><span>所属系统</span><select v-model="form.systemId" :disabled="saving" @change="systemChanged"><option value="">未关联系统</option><option v-for="s in systems" :key="s.id" :value="s.id">{{ s.name }}</option></select></label>
          <label class="pms-field"><span>目标版本</span><select v-model="form.versionId" :disabled="saving"><option value="">未关联版本</option><option v-for="v in versionOptions" :key="v.id" :value="v.id">{{ v.systemName }} {{ v.name }}（{{ v.statusLabel }}）</option></select></label>
          <label class="pms-field"><span>开始日期</span><input type="date" v-model="form.startDate" :disabled="saving"></label>
          <label class="pms-field"><span>结束日期</span><input type="date" v-model="form.endDate" :disabled="saving"></label>
          <fieldset class="pms-field full pms-story-picker"><legend>关联故事（{{ form.storyIds.length }} 个）</legend>
            <div v-if="!stories.length" class="pms-muted">暂无故事，可先在故事管理中创建。</div>
            <label v-for="story in stories" :key="story.id" :class="{ checked: form.storyIds.includes(story.id) }"><input type="checkbox" :value="story.id" v-model="form.storyIds"><span>{{ story.key }} · {{ story.title }}</span><small>{{ story.iteration ? `当前：${story.iteration.name}` : '未加入迭代' }}</small></label>
          </fieldset>
        </div>
        <div class="pms-form-actions"><button type="button" class="pms-btn primary" :disabled="saving" @click="save">{{ saving ? '保存中…' : editingId ? '保存迭代' : '创建迭代' }}</button><button type="button" class="pms-btn" :disabled="saving" @click="formOpen = false">取消</button></div>
      </section>
    </div>
  </div>
</template>
