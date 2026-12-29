<script setup>
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { api } from '../erp-api'
import { apiError, badgeClass, fetchOptions, fmtDate, fmtDateTime } from '../delivery-utils'
import DeliveryFlow from './DeliveryFlow.vue'

const props = defineProps({ kind: String, options: Object, route: Object, account: Object })
const emit = defineEmits(['options'])
const labels = {
  requirement: { title: '需求管理', sub: '接收、澄清、整合、排期、开发、验收和上线，让需求与项目、专题、故事、迭代和系统版本形成可追踪的交付闭环。', noun: '需求', create: '新建需求' },
  topic: { title: '专题管理', sub: '围绕跨项目或关键技术问题开展调研、方案评审与开发验证。', noun: '专题', create: '新建专题' },
  story: { title: '故事管理', sub: '用用户故事拆解交付，推进写卡、迭代计划、开发、测试、验收和发布。', noun: '故事', create: '新建故事' },
}
const meta = computed(() => labels[props.kind])
const plural = computed(() => ({ requirement: 'requirements', topic: 'topics', story: 'stories' }[props.kind]))
const options = computed(() => props.options || { persons: [], projects: [], systems: [], iterations: [], templates: [], flowStatuses: [], requirements: [], topics: [] })
const loading = ref(true)
const saving = ref(false)
const error = ref('')
const notice = ref('')
const items = ref([])
const counts = ref({})
const total = ref(0)
const filters = reactive({ q: '', status: '', priority: '' })
const createOpen = ref(false)
const editOpen = ref(false)
const selected = ref(null)
const form = reactive({})
const emptyForm = () => ({ title: '', description: '', priority: 'medium', status: 'in_progress', ownerId: '', templateId: '',
  systemId: '', projectId: '', background: '', acceptance: '', researchGoal: '', findings: '', decision: '',
  requirementId: '', topicId: '', iterationId: '' })
function resetForm() { Object.assign(form, emptyForm(), { ownerId: options.value.me?.id || '' }) }
const templates = computed(() => options.value.templates.filter(t => t.kind === props.kind && t.status === 'published'))
const statusTabs = computed(() => [
  { value: '', label: '全部', count: total.value },
  { value: 'in_progress', label: '进行中', count: counts.value.in_progress || 0 },
  { value: 'completed', label: '已完成', count: counts.value.completed || 0 },
  { value: 'blocked', label: '受阻', count: counts.value.blocked || 0 },
])

async function ensureOptions() {
  if (!props.options) emit('options', await fetchOptions())
}
async function load() {
  loading.value = true; error.value = ''
  try {
    await ensureOptions()
    const query = new URLSearchParams()
    for (const [key, value] of Object.entries(filters)) if (value) query.set(key, value)
    const suffix = query.toString() ? `?${query}` : ''
    const result = await api(`delivery/${plural.value}/${suffix}`)
    items.value = result.items; counts.value = result.counts; total.value = result.itemsTotal
    const open = new URLSearchParams(props.route?.search || window.location.search).get('open')
    if (open && !selected.value) await openItem(open)
  } catch (failure) { error.value = apiError(failure) } finally { loading.value = false }
}
function resetFilters() { Object.assign(filters, { q: '', status: '', priority: '' }); load() }
async function openItem(id) {
  error.value = ''; notice.value = ''
  try { const result = await api(`delivery/${plural.value}/${id}/`); selected.value = result.item; editOpen.value = false }
  catch (failure) { error.value = apiError(failure) }
}
async function refreshSelected() {
  if (!selected.value) return
  try { selected.value = (await api(`delivery/${plural.value}/${selected.value.id}/`)).item } catch (failure) { error.value = apiError(failure) }
}
function openCreate() { resetForm(); createOpen.value = true; editOpen.value = false; error.value = ''; notice.value = '' }
function payloadFromForm() {
  const payload = { title: form.title, description: form.description, priority: form.priority, status: form.status,
    ownerId: form.ownerId || null, projectId: form.projectId || null, systemId: form.systemId || null }
  if (props.kind === 'requirement') Object.assign(payload, { background: form.background, acceptance: form.acceptance })
  if (props.kind === 'topic') Object.assign(payload, { researchGoal: form.researchGoal, findings: form.findings, decision: form.decision })
  if (props.kind === 'story') Object.assign(payload, { acceptance: form.acceptance, requirementId: form.requirementId || null,
    topicId: form.topicId || null, iterationId: form.iterationId || null })
  return payload
}
async function createItem() {
  if (!form.title.trim()) { error.value = `请填写${meta.value.noun}标题。`; return }
  saving.value = true; error.value = ''; notice.value = ''
  try {
    const payload = payloadFromForm(); if (form.templateId) payload.templateId = Number(form.templateId)
    const result = await api(`delivery/${plural.value}/`, payload)
    createOpen.value = false; selected.value = result.item; notice.value = `${meta.value.noun}已创建并发起流程。`
    await load()
  } catch (failure) { error.value = apiError(failure) } finally { saving.value = false }
}
function startEdit() {
  const item = selected.value
  Object.assign(form, emptyForm(), {
    title: item.title, description: item.description, priority: item.priority, status: item.status,
    ownerId: item.owner?.id || '', systemId: item.system?.id || '', projectId: item.project?.id || '',
    background: item.background || '', acceptance: item.acceptance || '', researchGoal: item.researchGoal || '',
    findings: item.findings || '', decision: item.decision || '',
    requirementId: item.requirement?.id || '', topicId: item.topic?.id || '', iterationId: item.iteration?.id || '',
  })
  editOpen.value = true; notice.value = ''; error.value = ''
}
async function saveEdit() {
  if (!form.title.trim()) { error.value = '标题不能为空。'; return }
  saving.value = true; error.value = ''; notice.value = ''
  try {
    const result = await api(`delivery/${plural.value}/${selected.value.id}/`, payloadFromForm())
    selected.value = result.item; editOpen.value = false; notice.value = '修改已保存。'; await load()
  } catch (failure) { error.value = apiError(failure) } finally { saving.value = false }
}
function backToList() { selected.value = null; editOpen.value = false; notice.value = ''; error.value = ''; load() }
function setStatus(value) { filters.status = value; load() }
watch(() => props.kind, () => { selected.value = null; load() })
onMounted(load)
</script>

<template>
  <div class="pms-page">
    <template v-if="selected">
      <button type="button" class="pms-back" @click="backToList">← 返回{{ meta.title }}</button>
      <div class="pms-page-heading"><div><h1 class="pms-title">{{ selected.title }}</h1>
        <p>{{ selected.key }} · {{ selected.kindLabel }} · 流程模板 {{ selected.template.name }} v{{ selected.template.version }}</p></div>
        <div class="pms-heading-actions"><button type="button" class="pms-btn" @click="startEdit">编辑</button><button type="button" class="pms-btn" @click="refreshSelected">↻ 刷新</button></div></div>
      <div v-if="error" class="pms-alert error" role="alert">{{ error }}</div>
      <div v-if="notice" class="pms-alert ok" role="status">{{ notice }}</div>
      <div v-if="editOpen" class="pms-card pms-form-card">
        <div class="pms-card-head"><div><h2>编辑{{ meta.noun }}</h2><p>维护标题、描述、负责人、优先级、状态与关联关系。</p></div></div>
        <div class="pms-form-grid">
          <label class="pms-field full"><span>标题 <i class="pms-required">*</i></span><input v-model="form.title" maxlength="200" :disabled="saving"></label>
          <label class="pms-field"><span>负责人</span><select v-model="form.ownerId" :disabled="saving"><option value="">未指定</option><option v-for="p in options.persons" :key="p.id" :value="p.id">{{ p.name }}</option></select></label>
          <label class="pms-field"><span>优先级</span><select v-model="form.priority" :disabled="saving"><option value="low">低</option><option value="medium">中</option><option value="high">高</option><option value="urgent">紧急</option></select></label>
          <label class="pms-field"><span>状态</span><select v-model="form.status" :disabled="saving"><option v-for="s in options.flowStatuses" :key="s.value" :value="s.value">{{ s.label }}</option></select></label>
          <label class="pms-field"><span>所属系统</span><select v-model="form.systemId" :disabled="saving"><option value="">未关联系统</option><option v-for="s in options.systems" :key="s.id" :value="s.id">{{ s.name }}</option></select></label>
          <label class="pms-field"><span>关联项目</span><select v-model="form.projectId" :disabled="saving"><option value="">未关联项目</option><option v-for="p in options.projects" :key="p.id" :value="p.id">{{ p.code }} · {{ p.name }}</option></select></label>
          <template v-if="kind === 'story'">
            <label class="pms-field"><span>来源需求</span><select v-model="form.requirementId" :disabled="saving"><option value="">未关联需求</option><option v-for="i in options.requirements" :key="i.id" :value="i.id">{{ i.key }} · {{ i.title }}</option></select></label>
            <label class="pms-field"><span>来源专题</span><select v-model="form.topicId" :disabled="saving"><option value="">未关联专题</option><option v-for="i in options.topics" :key="i.id" :value="i.id">{{ i.key }} · {{ i.title }}</option></select></label>
            <label class="pms-field"><span>所属迭代</span><select v-model="form.iterationId" :disabled="saving"><option value="">未加入迭代</option><option v-for="i in options.iterations" :key="i.id" :value="i.id">{{ i.name }}</option></select></label>
          </template>
          <template v-if="kind === 'requirement'">
            <label class="pms-field full"><span>背景与目标</span><textarea rows="2" v-model="form.background" :disabled="saving"></textarea></label>
            <label class="pms-field full"><span>验收标准</span><textarea rows="2" v-model="form.acceptance" :disabled="saving"></textarea></label>
          </template>
          <template v-if="kind === 'topic'">
            <label class="pms-field full"><span>调研目标</span><textarea rows="2" v-model="form.researchGoal" :disabled="saving"></textarea></label>
            <label class="pms-field full"><span>调研结论</span><textarea rows="2" v-model="form.findings" :disabled="saving"></textarea></label>
            <label class="pms-field full"><span>决策或下一步</span><textarea rows="2" v-model="form.decision" :disabled="saving"></textarea></label>
          </template>
          <template v-if="kind === 'story'">
            <label class="pms-field full"><span>验收标准</span><textarea rows="2" v-model="form.acceptance" :disabled="saving"></textarea></label>
          </template>
          <label class="pms-field full"><span>描述</span><textarea rows="3" v-model="form.description" :disabled="saving"></textarea></label>
        </div>
        <div class="pms-form-actions"><button type="button" class="pms-btn primary" :disabled="saving" @click="saveEdit">保存修改</button><button type="button" class="pms-btn" :disabled="saving" @click="editOpen = false">取消</button></div>
      </div>
      <section class="pms-hero-card">
        <div class="pms-hero-top"><h1>{{ selected.title }}</h1><span class="pms-badge" :class="`tone-${badgeClass(selected.status)}`">{{ selected.statusLabel }}</span><span class="pms-badge" :class="`tone-${badgeClass(selected.priority)}`">{{ selected.priorityLabel }}优先级</span></div>
        <div class="pms-hero-meta"><span><b>{{ meta.noun }}负责人：</b>{{ selected.owner?.name || '未设置' }}</span><span><b>所属系统：</b>{{ selected.system?.name || '未关联' }}</span><span><b>关联项目：</b>{{ selected.project?.name || '未关联' }}</span></div>
        <div v-if="kind === 'story'" class="pms-hero-meta"><span><b>来源需求：</b>{{ selected.requirement?.title || '—' }}</span><span><b>来源专题：</b>{{ selected.topic?.title || '—' }}</span><span><b>所属迭代：</b>{{ selected.iteration?.name || '未加入迭代' }}</span></div>
        <div class="pms-hero-progress"><span><b>流程进度 {{ selected.progress.percent }}%</b><small>当前节点 {{ selected.progress.currentNode?.name || '—' }}</small></span><div class="pms-progress-line"><span :style="{ width: selected.progress.percent + '%' }"></span></div><span class="pms-soft-count">{{ selected.progress.completed }} / {{ selected.progress.total }} 个节点</span></div>
        <p v-if="selected.description" class="pms-hero-desc">{{ selected.description }}</p>
        <div v-if="kind === 'requirement'" class="pms-info-panels"><div><b>背景与目标</b><p>{{ selected.background || '—' }}</p></div><div><b>验收标准</b><p>{{ selected.acceptance || '—' }}</p></div></div>
        <div v-if="kind === 'topic'" class="pms-info-panels"><div><b>调研目标</b><p>{{ selected.researchGoal || '—' }}</p></div><div><b>调研结论</b><p>{{ selected.findings || '—' }}</p></div><div><b>决策或下一步</b><p>{{ selected.decision || '—' }}</p></div></div>
        <div v-if="kind === 'story'" class="pms-info-panels"><div><b>验收标准</b><p>{{ selected.acceptance || '—' }}</p></div></div>
      </section>
      <DeliveryFlow :nodes="selected.nodes" :tasks="selected.tasks" :comments="selected.comments" :options="options" :target-type="kind" :target-id="selected.id" @refresh="refreshSelected" />
      <section v-if="selected.activity?.length" class="pms-card">
        <div class="pms-card-head"><div><h2>操作记录</h2><p>流程与协作修改留痕。</p></div></div>
        <ul class="pms-activity-list compact"><li v-for="log in selected.activity.slice(0, 8)" :key="log.id"><span class="pms-activity-dot"></span><div><strong>{{ log.summary }}</strong><small>{{ log.actor?.name || '系统' }} · {{ fmtDateTime(log.createdAt) }}</small></div></li></ul>
      </section>
    </template>
    <template v-else>
      <div class="pms-page-heading"><div><h1 class="pms-title">{{ meta.title }}</h1><p>{{ meta.sub }}</p></div>
        <div class="pms-heading-actions"><button type="button" class="pms-btn" :disabled="loading" @click="load">↻ 刷新</button><button type="button" class="pms-btn primary" @click="createOpen ? createOpen = false : openCreate()">{{ meta.create }}</button></div></div>
      <div v-if="error" class="pms-alert error" role="alert">{{ error }}</div>
      <div v-if="notice" class="pms-alert ok" role="status">{{ notice }}</div>
      <div v-if="createOpen" class="pms-card pms-form-card">
        <div class="pms-card-head"><div><h2>{{ meta.create }}</h2><p>创建后将按默认流程模板生成节点，可在详情中维护负责人、排期和成果。</p></div></div>
        <div class="pms-form-grid">
          <label class="pms-field full"><span>标题 <i class="pms-required">*</i></span><input v-model="form.title" maxlength="200" :disabled="saving" :placeholder="`请输入${meta.noun}标题`"></label>
          <label class="pms-field"><span>负责人</span><select v-model="form.ownerId" :disabled="saving"><option value="">未指定</option><option v-for="p in options.persons" :key="p.id" :value="p.id">{{ p.name }}（{{ p.roleLabel }}）</option></select></label>
          <label class="pms-field"><span>优先级</span><select v-model="form.priority" :disabled="saving"><option value="low">低</option><option value="medium">中</option><option value="high">高</option><option value="urgent">紧急</option></select></label>
          <label class="pms-field"><span>流程模板</span><select v-model="form.templateId" :disabled="saving"><option value="">默认模板</option><option v-for="t in templates" :key="t.id" :value="t.id">{{ t.name }} v{{ t.version }}</option></select></label>
          <label class="pms-field"><span>所属系统</span><select v-model="form.systemId" :disabled="saving"><option value="">未关联系统</option><option v-for="s in options.systems" :key="s.id" :value="s.id">{{ s.name }}</option></select></label>
          <label class="pms-field"><span>关联项目</span><select v-model="form.projectId" :disabled="saving"><option value="">未关联项目</option><option v-for="p in options.projects" :key="p.id" :value="p.id">{{ p.code }} · {{ p.name }}</option></select></label>
          <template v-if="kind === 'story'">
            <label class="pms-field"><span>来源需求</span><select v-model="form.requirementId" :disabled="saving"><option value="">未关联需求</option><option v-for="i in options.requirements" :key="i.id" :value="i.id">{{ i.key }} · {{ i.title }}</option></select></label>
            <label class="pms-field"><span>来源专题</span><select v-model="form.topicId" :disabled="saving"><option value="">未关联专题</option><option v-for="i in options.topics" :key="i.id" :value="i.id">{{ i.key }} · {{ i.title }}</option></select></label>
            <label class="pms-field"><span>所属迭代</span><select v-model="form.iterationId" :disabled="saving"><option value="">未加入迭代</option><option v-for="i in options.iterations" :key="i.id" :value="i.id">{{ i.name }}</option></select></label>
          </template>
          <label v-if="kind === 'requirement'" class="pms-field full"><span>背景与目标</span><textarea rows="2" v-model="form.background" :disabled="saving" placeholder="需求来源、背景、要解决的问题与目标…"></textarea></label>
          <label v-if="kind === 'requirement' || kind === 'story'" class="pms-field full"><span>验收标准</span><textarea rows="2" v-model="form.acceptance" :disabled="saving" placeholder="可验证的验收条件…"></textarea></label>
          <label v-if="kind === 'topic'" class="pms-field full"><span>调研目标</span><textarea rows="2" v-model="form.researchGoal" :disabled="saving" placeholder="要回答的问题与调研边界…"></textarea></label>
          <label class="pms-field full"><span>描述</span><textarea rows="2" v-model="form.description" :disabled="saving" placeholder="补充说明…"></textarea></label>
        </div>
        <div class="pms-form-actions"><button type="button" class="pms-btn primary" :disabled="saving" @click="createItem">{{ saving ? '保存中…' : '创建并发起流程' }}</button><button type="button" class="pms-btn" :disabled="saving" @click="createOpen = false">取消</button></div>
      </div>
      <div class="pms-stat-grid four">
        <button v-for="tab in statusTabs" :key="tab.value" type="button" class="pms-stat-card clickable" :class="{ selected: filters.status === tab.value }" @click="setStatus(tab.value)">
          <span class="pms-stat-icon" :class="tab.value === 'completed' ? 'tone-green' : tab.value === 'blocked' ? 'tone-red' : 'tone-blue'">▦</span><div><span class="pms-stat-label">{{ tab.label }}</span><strong>{{ tab.count }}</strong><small>{{ tab.value ? `查看${tab.label}${meta.noun}` : `当前筛选 ${total} 条` }}</small></div>
        </button>
      </div>
      <section class="pms-card">
        <form class="pms-filter-row" @submit.prevent="load">
          <input v-model="filters.q" placeholder="搜索标题或描述…" aria-label="搜索关键词">
          <select v-model="filters.priority" aria-label="优先级"><option value="">全部优先级</option><option value="urgent">紧急</option><option value="high">高</option><option value="medium">中</option><option value="low">低</option></select>
          <select v-model="filters.status" aria-label="状态"><option value="">全部状态</option><option v-for="s in options.flowStatuses" :key="s.value" :value="s.value">{{ s.label }}</option></select>
          <button type="submit" class="pms-btn small primary">查询</button><button type="button" class="pms-btn small" @click="resetFilters">重置</button>
        </form>
        <div v-if="loading" class="pms-loading">正在加载{{ meta.title }}…</div>
        <div v-else-if="!items.length" class="pms-empty"><strong>暂无{{ meta.noun }}</strong><p>点击右上角「{{ meta.create }}」开始第一条需求交付闭环。</p></div>
        <div v-else class="pms-table-scroll table-responsive"><table class="pms-table">
          <thead><tr><th>{{ meta.noun }}编号 / 名称</th><th>所属系统 / 项目</th><th>负责人</th><th>状态</th><th>优先级</th><th>流程进度</th><th>当前节点</th><th>更新时间</th><th>操作</th></tr></thead>
          <tbody><tr v-for="item in items" :key="item.id">
            <td class="cell-primary" data-label="编号 / 名称"><div class="pms-entity-title"><strong>{{ item.title }}</strong><small>{{ item.key }} · {{ item.progress.completed }}/{{ item.progress.total }} 节点</small></div></td>
            <td data-label="所属系统 / 项目">{{ item.system?.name || '—' }}<small class="pms-cell-note">{{ item.project?.name || '未关联项目' }}</small></td>
            <td data-label="负责人">{{ item.owner?.name || '未指定' }}</td><td data-label="状态"><span class="pms-badge" :class="`tone-${badgeClass(item.status)}`">{{ item.statusLabel }}</span></td>
            <td data-label="优先级"><span class="pms-badge" :class="`tone-${badgeClass(item.priority)}`">{{ item.priorityLabel }}</span></td>
            <td data-label="流程进度"><div class="pms-progress-cell"><div class="pms-progress-line"><span :style="{ width: item.progress.percent + '%' }"></span></div><small>{{ item.progress.percent }}%</small></div></td>
            <td data-label="当前节点">{{ item.progress.currentNode?.name || '—' }}</td><td data-label="更新时间"><small>{{ fmtDateTime(item.updatedAt) }}</small></td>
            <td data-label="操作"><button type="button" class="pms-link-button" @click="openItem(item.id)">查看 →</button></td>
          </tr></tbody>
        </table></div>
      </section>
    </template>
  </div>
</template>
