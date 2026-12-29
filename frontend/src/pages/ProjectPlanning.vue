<script setup>
import { computed, ref, watch } from 'vue'
import { api } from '../erp-api'
import { pageHelp, terms } from '../business-help'
import PageHelp from '../PageHelp.vue'

const props = defineProps({ projects: Array, account: Object, active: Boolean })
const projectId = ref('')
const detail = ref(null)
const milestones = ref([])
const plans = ref([])
const error = ref('')
const saving = ref(false)
const result = ref('')
const editableProjects = computed(() => props.projects.filter(project => project.id && project.companyId))
const nextMonth = () => {
  const now = new Date()
  return new Date(Date.UTC(now.getFullYear(), now.getMonth() + 1, 1)).toISOString().slice(0, 10)
}

async function load() {
  const id = projectId.value
  if (!id) return
  error.value = ''
  try {
    const response = await api('projects/' + id + '/planning/')
    if (id !== projectId.value) return
    detail.value = response
    milestones.value = detail.value.milestones.map(row => ({ ...row, due_on: row.due_on, amount: String(row.amount), weight: String(row.weight), progress: String(row.progress) }))
    plans.value = detail.value.monthlyPlans.filter(row => !row.actual).map(row => ({
      ...row, month: row.month, labor_cost: String(row.labor_cost), direct_cost: String(row.direct_cost), allocated_cost: String(row.allocated_cost),
    }))
  } catch (exception) { if (id === projectId.value) error.value = exception.message }
}

watch(() => props.projects, rows => {
  if (!projectId.value || !rows.some(row => String(row.id) === projectId.value)) {
    projectId.value = String(rows.find(row => row.canBudget)?.id || rows.find(row => row.companyId)?.id || '')
  }
}, { immediate: true })
watch(projectId, () => {
  detail.value = null
  result.value = ''
  void load()
}, { immediate: true })

function addMilestone() {
  const { start, end } = detail.value.project
  const initial = nextMonth()
  const date = start && initial < start ? start : end && initial > end ? end : initial
  milestones.value.push({ name: '', due_on: date, amount: '', weight: '0', progress: '0', evidence: '' })
}
function addPlan() {
  plans.value.push({ month: '', labor_cost: '0.00', direct_cost: '0.00', allocated_cost: '0.00' })
}

async function saveMilestones() {
  if (saving.value) return
  saving.value = true
  error.value = ''
  result.value = ''
  try {
    await api('projects/' + projectId.value + '/planning/milestones/', { items: milestones.value.map(row => ({
      id: row.id, name: row.name, dueOn: row.due_on, amount: row.amount, weight: row.weight,
      progress: row.progress, evidence: row.evidence,
    })) })
    await load()
    if (!error.value) result.value = '里程碑已保存。'
  } catch (exception) { error.value = exception.message }
  finally { saving.value = false }
}

async function savePlans() {
  if (saving.value) return
  saving.value = true
  error.value = ''
  result.value = ''
  try {
    const saved = await api('projects/' + projectId.value + '/planning/monthly-plans/', { items: plans.value.map(row => ({
      month: row.month, laborCost: row.labor_cost, directCost: row.direct_cost, allocatedCost: row.allocated_cost,
    })) })
    await load()
    if (!error.value) result.value = '月计划已保存。' + (saved.warnings?.length ? ' 金额提示：' + saved.warnings.join('；') + '。该提示不阻断保存。' : '')
  } catch (exception) { error.value = exception.message }
  finally { saving.value = false }
}

</script>

<template>
  <section id="project-planning" class="surface ledger-panel planning-panel">
    <div class="section-heading"><div><h2>项目计划维护</h2><p>财务可维护项目成本计划及合同里程碑</p></div><label v-if="editableProjects.length">计划归属项目<select data-tutorial="planning-project" v-model="projectId" :disabled="saving"><option v-for="item in editableProjects" :key="item.id" :value="String(item.id)">{{ item.code }} · {{ item.name }}</option></select></label></div>
    <PageHelp title="项目计划维护" :active="active" :steps="pageHelp.planning" :terms="[terms.actual, terms.allocation]" :anchors="['[data-tutorial=planning-project]', '[data-tutorial=planning-month-input], [data-tutorial=planning-month]']" />
    <p v-if="!editableProjects.length" role="status">当前没有可维护项目。先核对项目归属、负责人和授权范围。</p>
    <p v-if="error" class="role-error" role="alert">{{ error }}</p>
    <p v-if="result" role="status">{{ result }}</p>
    <template v-if="detail">
      <p>合同金额 {{ detail.project.contract }} 元 · 项目周期 {{ detail.project.start || '未登记' }} 至 {{ detail.project.end || '未登记' }}</p>
      <section class="planning-section"><div class="section-heading"><h3>里程碑</h3><div><button v-if="detail.canEdit" class="button" @click="addMilestone">新增里程碑</button><button v-if="detail.canEdit" class="button primary" :disabled="saving" @click="saveMilestones">保存里程碑</button></div></div>
        <p class="field-hint">名称、日期、正金额必填。金额合计等于合同额；权重合计填 0% 或 100%。</p>
        <p class="scroll-hint">左右滑动表格可编辑全部列。</p><div class="planning-table-scroll scroll-x" tabindex="0" role="region" aria-label="里程碑表格"><table><thead><tr><th>名称</th><th>日期</th><th>金额（元）</th><th>权重（%）</th><th>进度（%）</th><th>凭据</th><th>操作</th></tr></thead><tbody><tr v-for="(row, index) in milestones" :key="row.id || 'new-' + index"><td><input v-model="row.name" :aria-label="'里程碑名称 ' + (index + 1)" maxlength="120" :disabled="!detail.canEdit"></td><td><input v-model="row.due_on" :aria-label="'里程碑日期 ' + (index + 1)" type="date" :min="detail.project.start" :max="detail.project.end" :disabled="!detail.canEdit"></td><td><input v-model="row.amount" :aria-label="'里程碑金额（元） ' + (index + 1)" type="number" min="0.01" step="0.01" :disabled="!detail.canEdit"></td><td><input v-model="row.weight" :aria-label="'里程碑权重（%） ' + (index + 1)" type="number" min="0" max="100" step="0.0001" :disabled="!detail.canEdit"></td><td><input v-model="row.progress" :aria-label="'里程碑进度（%） ' + (index + 1)" type="number" min="0" max="100" step="0.01" :disabled="!detail.canEdit"></td><td><input v-model="row.evidence" :aria-label="'里程碑凭据 ' + (index + 1)" maxlength="255" :disabled="!detail.canEdit"></td><td><button v-if="detail.canEdit" class="button button-quiet" @click="milestones.splice(index, 1)">移除</button></td></tr><tr v-if="!milestones.length"><td colspan="7">暂无里程碑</td></tr></tbody></table></div>
      </section>
      <section class="planning-section"><div class="section-heading"><h3>未来月成本计划</h3><div><button v-if="detail.canEdit" class="button" data-tutorial="planning-month" @click="addPlan">新增月份</button><button v-if="detail.canEdit" class="button primary" :disabled="saving" @click="savePlans">保存月计划</button></div></div>
        <p class="field-hint">每月一行，选择项目周期内的月份。各项为非负金额，最多两位小数，合计可为任意非负金额；系统默认对低于 10,000 元或高于 50,000 元的月份仅给出软提醒，管理员可在「系统管理」调整提示区间。月计划将作为 EAC 滚动预测的后续月基准。</p>
        <p class="scroll-hint">左右滑动表格可编辑全部列。</p><div class="planning-table-scroll scroll-x" tabindex="0" role="region" aria-label="月成本计划表格"><table><thead><tr><th>月份</th><th>人工（元）</th><th>直接费用（元）</th><th>分摊（元）</th><th>合计（元）</th><th>操作</th></tr></thead><tbody><tr v-for="(row, index) in plans" :key="row.id || 'new-' + index"><td><input data-tutorial="planning-month-input" :value="row.month.slice(0, 7)" :aria-label="'计划月份 ' + (index + 1)" type="month" :min="detail.project.start?.slice(0, 7)" :max="detail.project.end?.slice(0, 7)" :disabled="!detail.canEdit" @input="row.month = $event.target.value ? $event.target.value + '-01' : ''"></td><td><input v-model="row.labor_cost" :aria-label="'人工（元） ' + (index + 1)" type="number" min="0" step="0.01" :disabled="!detail.canEdit"></td><td><input v-model="row.direct_cost" :aria-label="'直接费用（元） ' + (index + 1)" type="number" min="0" step="0.01" :disabled="!detail.canEdit"></td><td><input v-model="row.allocated_cost" :aria-label="'分摊（元） ' + (index + 1)" type="number" min="0" step="0.01" :disabled="!detail.canEdit"></td><td>{{ (Number(row.labor_cost || 0) + Number(row.direct_cost || 0) + Number(row.allocated_cost || 0)).toFixed(2) }}</td><td><button v-if="detail.canEdit" class="button button-quiet" @click="plans.splice(index, 1)">移除</button></td></tr><tr v-if="!plans.length"><td colspan="6">暂无未入账月份计划</td></tr></tbody></table></div>
      </section>
      <p v-if="!detail.canEdit" class="quiet">该项目已经最终决算，计划记录为只读。</p>
    </template>
  </section>
</template>
