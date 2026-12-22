<script setup>
import { computed, ref, watch } from 'vue'
import { api } from '../erp-api'

const props = defineProps({ projects: Array, account: Object })
const projectId = ref('')
const detail = ref(null)
const milestones = ref([])
const plans = ref([])
const error = ref('')
const saving = ref(false)
const editableProjects = computed(() => props.projects.filter(project => project.id && project.companyId))
const currentProject = computed(() => editableProjects.value.find(project => String(project.id) === projectId.value))
const nextMonth = () => {
  const now = new Date()
  return new Date(Date.UTC(now.getFullYear(), now.getMonth() + 1, 1)).toISOString().slice(0, 10)
}

async function load() {
  if (!projectId.value) return
  error.value = ''
  try {
    detail.value = await api('projects/' + projectId.value + '/planning/')
    milestones.value = detail.value.milestones.map(row => ({ ...row, due_on: row.due_on, amount: String(row.amount), weight: String(row.weight), progress: String(row.progress) }))
    plans.value = detail.value.monthlyPlans.filter(row => !row.actual).map(row => ({
      ...row, month: row.month, labor_cost: String(row.labor_cost), direct_cost: String(row.direct_cost), allocated_cost: String(row.allocated_cost),
    }))
  } catch (exception) { error.value = exception.message }
}

watch(() => props.projects, rows => {
  if (!projectId.value || !rows.some(row => String(row.id) === projectId.value)) {
    projectId.value = String(rows.find(row => row.canBudget)?.id || rows.find(row => row.companyId)?.id || '')
  }
}, { immediate: true })
watch(projectId, load, { immediate: true })

function addMilestone() {
  milestones.value.push({ name: '', due_on: nextMonth(), amount: '0.00', weight: '0', progress: '0', evidence: '' })
}
function addPlan() {
  const month = new Date(nextMonth())
  if (plans.value.some(row => row.month === month.toISOString().slice(0, 10))) return
  plans.value.push({ month: month.toISOString().slice(0, 10), labor_cost: '7000.00', direct_cost: '2500.00', allocated_cost: '1000.00' })
  plans.value.sort((a, b) => a.month.localeCompare(b.month))
}

async function saveMilestones() {
  if (saving.value) return
  saving.value = true
  error.value = ''
  try {
    await api('projects/' + projectId.value + '/planning/milestones/', { items: milestones.value.map(row => ({
      id: row.id, name: row.name, dueOn: row.due_on, amount: row.amount, weight: row.weight,
      progress: row.progress, evidence: row.evidence,
    })) })
    await load()
  } catch (exception) { error.value = exception.message }
  finally { saving.value = false }
}

async function savePlans() {
  if (saving.value) return
  saving.value = true
  error.value = ''
  try {
    await api('projects/' + projectId.value + '/planning/monthly-plans/', { items: plans.value.map(row => ({
      month: row.month, laborCost: row.labor_cost, directCost: row.direct_cost, allocatedCost: row.allocated_cost,
    })) })
    await load()
  } catch (exception) { error.value = exception.message }
  finally { saving.value = false }
}

</script>

<template>
  <section v-if="editableProjects.length" class="surface ledger-panel planning-panel">
    <div class="section-heading"><div><h2>项目计划维护</h2><p>财务可维护未来月成本计划及合同里程碑</p></div><label>项目<select v-model="projectId"><option v-for="item in editableProjects" :key="item.id" :value="String(item.id)">{{ item.code }} · {{ item.name }}</option></select></label></div>
    <p v-if="error" class="role-error" role="alert">{{ error }}</p>
    <template v-if="detail">
      <section class="planning-section"><div class="section-heading"><h3>里程碑</h3><div><span>合同 {{ detail.project.contract }} 元</span><button v-if="detail.canEdit" class="button" @click="addMilestone">新增里程碑</button><button v-if="detail.canEdit" class="button primary" :disabled="saving" @click="saveMilestones">保存里程碑</button></div></div>
        <div class="planning-table-scroll"><table><thead><tr><th>名称</th><th>日期</th><th>金额</th><th>权重</th><th>进度</th><th>凭据</th><th>操作</th></tr></thead><tbody><tr v-for="(row, index) in milestones" :key="row.id || 'new-' + index"><td><input v-model="row.name" maxlength="120" :disabled="!detail.canEdit"></td><td><input v-model="row.due_on" type="date" :disabled="!detail.canEdit"></td><td><input v-model="row.amount" type="number" min="0.01" step="0.01" :disabled="!detail.canEdit"></td><td><input v-model="row.weight" type="number" min="0" max="100" step="0.0001" :disabled="!detail.canEdit"></td><td><input v-model="row.progress" type="number" min="0" max="100" step="0.01" :disabled="!detail.canEdit"></td><td><input v-model="row.evidence" maxlength="255" :disabled="!detail.canEdit"></td><td><button v-if="detail.canEdit" class="button button-quiet" @click="milestones.splice(index, 1)">移除</button></td></tr><tr v-if="!milestones.length"><td colspan="7">暂无里程碑</td></tr></tbody></table></div>
      </section>
      <section class="planning-section"><div class="section-heading"><h3>未来月成本计划</h3><div><button v-if="detail.canEdit" class="button" @click="addPlan">新增月份</button><button v-if="detail.canEdit" class="button primary" :disabled="saving" @click="savePlans">保存月计划</button></div></div>
        <div class="planning-table-scroll"><table><thead><tr><th>月份</th><th>人工</th><th>直接费用</th><th>分摊</th><th>合计</th><th>操作</th></tr></thead><tbody><tr v-for="(row, index) in plans" :key="row.id || 'new-' + index"><td><input v-model="row.month" type="date" min="2020-01-01" :disabled="!detail.canEdit"></td><td><input v-model="row.labor_cost" type="number" min="0" step="0.01" :disabled="!detail.canEdit"></td><td><input v-model="row.direct_cost" type="number" min="0" step="0.01" :disabled="!detail.canEdit"></td><td><input v-model="row.allocated_cost" type="number" min="0" step="0.01" :disabled="!detail.canEdit"></td><td>{{ (Number(row.labor_cost || 0) + Number(row.direct_cost || 0) + Number(row.allocated_cost || 0)).toFixed(2) }}</td><td><button v-if="detail.canEdit" class="button button-quiet" @click="plans.splice(index, 1)">移除</button></td></tr><tr v-if="!plans.length"><td colspan="6">暂无未入账月份计划</td></tr></tbody></table></div>
      </section>
      <p v-if="!detail.canEdit" class="quiet">该项目已经最终决算，计划记录为只读。</p>
    </template>
  </section>
</template>
