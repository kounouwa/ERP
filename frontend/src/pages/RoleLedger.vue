<script setup>
import { Check, ClipboardCheck, Download, History, Pencil, Plus, X } from '@lucide/vue'
import { computed, ref } from 'vue'
import { nav } from '../data'
import { api } from '../erp-api'

const props = defineProps({ pageKey: String, account: Object, stages: Array })
const data = ref(null)
const error = ref('')
const message = ref('')
const dialog = ref(null)
const historyDialog = ref(null)
const historyState = ref(null)
const current = ref(null)
const values = ref({})
const saving = ref(false)
const dialogError = ref('')
const role = computed(() => props.account.role)
const canAccount = computed(() => ['finance', 'admin'].includes(role.value))
const section = computed(() => props.pageKey === 'home' ? 'projects' : props.pageKey)
const title = computed(() => role.value === 'management' ? '经营汇总' :
  nav.find(([key]) => key === props.pageKey)?.[2] || '工作台')
const cash = value => value == null ? '—' : Number(value).toLocaleString('zh-CN', { style: 'currency', currency: 'CNY' })
const field = (key, label, type = 'text', options = []) => ({ key, label, type, options })
const forms = {
  budget: ['编制新预算版本', field('amount', '预算金额', 'money'), field('note', '编制说明')],
  freeze: ['冻结选中预算版本'],
  entry: ['填报工时及费用', field('day', '发生日期', 'date'), field('stage', '项目阶段', 'stages'),
    field('task', '任务'), field('description', '工作内容'), field('minutes', '工时（分钟）', 'integer'), field('expense', '相关费用', 'money')],
  review: ['审核投入', field('decision', '审核结果', 'select', [['approved', '通过'], ['returned', '退回']]), field('note', '审核备注')],
  coordinate: ['记录资源协调', field('note', '协调安排')],
  post: ['核算并入账', field('rate', '适用小时费率', 'money')],
  close: ['确认项目决算'],
  allocate: ['间接成本分摊', field('reference', '来源单号'), field('department', '受益部门'),
    field('start', '开始日期', 'date'), field('end', '结束日期', 'date'), field('amount', '待分摊金额', 'money')],
}
forms.revise = ['修改并重新提交', ...forms.entry.slice(1)]
const fields = computed(() => {
  if (!current.value) return []
  const { action, row } = current.value
  const inputs = forms[action].slice(1)
  if (action !== 'review' || role.value !== 'admin') return inputs
  return [field('line', '审核线', 'select', row.reviewLines.map(line => [
    line, line === 'project_review' ? '项目线' : '行政线',
  ])), ...inputs]
})
const assigned = computed(() => data.value?.projects?.filter(project =>
  current.value?.action === 'budget' ? project.canBudget :
    ['entry', 'revise'].includes(current.value?.action) ? project.canEnter : true) || [])

async function load() {
  try {
    data.value = await api('ledger/')
    error.value = ''
  } catch (failure) {
    error.value = failure.message
  }
}
load()

function open(action, row = null) {
  current.value = { action, row }
  const project = row?.project ?? (action === 'close' ? row.id : assigned.value[0]?.id)
  values.value = { project, minutes: 0, expense: 0, ...(action === 'revise' ? row : {}) }
  if (action === 'review' && role.value === 'admin' && row.reviewLines.length === 1) values.value.line = row.reviewLines[0]
  if (row?.id && action !== 'close') values.value.id = row.id
  dialogError.value = ''
  dialog.value.showModal()
}

async function save() {
  saving.value = true
  dialogError.value = ''
  try {
    const { action } = current.value
    const result = await api('actions/' + action + '/', values.value)
    dialog.value.close()
    message.value = result.status === 'pending' ? '已保留为未分配成本，可用原单号按原参数重跑。' : '已保存。'
    await load()
  } catch (failure) {
    dialogError.value = failure.message
  } finally {
    saving.value = false
  }
}

const summaryHeaders = ['部门', '项目数', '冻结预算', '已入账成本', '已决算项目数', '决算差异']
const costHeaders = ['项目', '直接人工', '直接费用', '间接分摊', '已入账成本']
const headers = computed(() => ({
  projects: role.value === 'member' ? ['项目编号', '项目名称', '归属部门'] : ['项目编号', '项目名称', '归属部门', '冻结预算', '已入账成本'],
  budgets: ['版本编号', '项目', '预算金额', '编制说明', '状态'],
  timesheets: ['项目', '填报人', '日期', '阶段 / 任务', '工作内容', '分钟', '相关费用', '项目线', '行政线', '资源协调', '入账'],
  costs: costHeaders,
  'final-accounts': ['项目', '当前冻结预算', '决算成本', '决算差异', '决算基线'],
}[section.value] || []))
const rowSource = computed(() => data.value?.[({ budgets: 'budgets', timesheets: 'entries' })[section.value] || 'projects'] || [])
function cells(row) {
  switch (section.value) {
    case 'budgets': return ['B-' + row.id, row.code, cash(row.amount), row.note, row.frozen ? '已冻结' : '编制中']
    case 'timesheets': return [row.projectCode, row.author, row.day, row.stage + ' / ' + row.task, row.description, row.minutes,
      cash(row.expense), row.projectReview, row.resourceReview, row.resourceNote || '—', row.posted ? '已入账' : '未入账']
    case 'costs': return [row.name, cash(row.costs.labor), cash(row.costs.expense), cash(row.costs.allocated), cash(row.total)]
    case 'final-accounts': return [row.name, cash(row.baseline), cash(row.final?.amount), cash(row.final?.difference), row.final ? 'B-' + row.final.budget : '待决算']
    default: return role.value === 'member' ? [row.code, row.name, row.department] :
      [row.code, row.name, row.department, cash(row.baseline), cash(row.total)]
  }
}
const summaryCells = row => [row.department, row.projects, cash(row.budgets), cash(row.cost), row.finalized, cash(row.variance)]
const canCreate = computed(() => data.value?.projects?.some(project => section.value === 'budgets' ? project.canBudget : project.canEnter))
const historyLabels = {
  assignment: '项目分派', budget: '编制预算', freeze: '冻结预算', entry: '首次填报', revise: '退回后重提',
  review: '审核', coordinate: '资源协调', post: '入账', allocate: '执行分摊', recognized: '成本入账',
  close: '确认决算', legacy_baseline: '迁移时基线',
}
const fieldLabels = {
  project: '项目归属', author: '填报人', day: '发生日期', stage: '阶段', task: '任务', description: '工作内容',
  minutes: '工时分钟', expense: '费用', amount: '金额', note: '说明', rate: '小时费率', rule: '核算规则编号',
  approved_version_id: '双审通过版本 ID', budget_version_id: '冻结预算版本 ID', budget_amount: '冻结预算金额',
  source_version_id: '输入版本 ID', version_id: '版本 ID', budget_id: '预算记录 ID', difference: '决算差异',
  inputs: '分摊输入', beneficiaries: '分摊去向', costs: '纳入决算的成本', created_at: '编制时间',
  confirmed_at: '决算时间', frozen: '已冻结', department: '所属部门', code: '编号', name: '名称', lead: '项目负责人',
  alternate: '代理审核人', member_ids: '成员账号 ID', reference: '来源单号', status: '状态',
  project_review: '项目线', resource_review: '行政线', resource_note: '资源协调', posted: '已入账',
  review: '审核说明', category: '成本类别', reason: '未分摊原因', start: '起始日期', end: '结束日期',
}
const historyValue = value => value == null ? '—' : typeof value === 'boolean' ? (value ? '是' : '否') : value
async function showHistory(kind, id, versionId = null) {
  const previous = versionId ? historyState.value : null
  const state = { kind, loading: true, rows: [], error: '', previous }
  historyState.value = state
  const token = historyState.value
  if (!historyDialog.value.open) historyDialog.value.showModal()
  try {
    const result = await api('history/' + kind + '/' + id + '/' + (versionId ? versionId + '/' : ''))
    if (historyState.value === token && historyDialog.value.open) historyState.value = { ...state, loading: false, rows: result.versions }
  } catch (failure) {
    if (historyState.value === token && historyDialog.value.open) historyState.value = { ...state, loading: false, error: failure.message }
  }
}
function download(isSummary = role.value === 'management') {
  const escape = value => {
    const s = String(value)
    return '"' + (/^[\s]*[=+\-@]/.test(s) ? "'" + s : s).replaceAll('"', '""') + '"'
  }
  const records = isSummary ? data.value.summary.map(summaryCells) : rowSource.value.map(cells)
  const csv = [isSummary ? summaryHeaders : headers.value, ...records].map(row => row.map(escape).join(',')).join('\r\n')
  const url = URL.createObjectURL(new Blob(['\ufeff', csv], { type: 'text/csv;charset=utf-8' }))
  const link = document.createElement('a')
  link.href = url
  link.download = (isSummary ? 'department-summary' : section.value) + '.csv'
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
</script>

<template>
  <div class="breadcrumb"><a href="/">工作台</a> / {{ account.roleLabel }}</div>
  <div class="page-heading"><h1>{{ title }}</h1><span class="status">{{ account.roleLabel }}</span></div>
  <p v-if="error" class="role-error" role="alert">{{ error }} <button class="button" @click="load">重试</button></p>
  <p v-if="message" class="role-message" role="status">{{ message }}</p>
  <section v-if="data" class="surface">
    <div class="section-heading">
      <h2>{{ role === 'management' ? '部门经营汇总' : title + '明细' }}</h2>
      <div class="filters">
        <button v-if="section === 'budgets' && canCreate" class="button primary" @click="open('budget')"><Plus :size="16" />编制预算</button>
        <button v-if="section === 'timesheets' && canCreate" class="button primary" @click="open('entry')"><Plus :size="16" />填报投入</button>
        <button v-if="section === 'costs' && canAccount" class="button primary" @click="open('allocate')"><Plus :size="16" />执行分摊</button>
        <button v-if="role !== 'member'" class="button" @click="download()"><Download :size="16" />导出 CSV</button>
      </div>
    </div>
    <div class="table-scroll">
      <table v-if="role === 'management'">
        <thead><tr><th v-for="head in summaryHeaders" :key="head">{{ head }}</th></tr></thead>
        <tbody><tr v-for="row in data.summary" :key="row.department"><td v-for="(cell, i) in summaryCells(row)" :key="i">{{ cell }}</td></tr>
          <tr v-if="!data.summary.length"><td class="empty" :colspan="summaryHeaders.length">暂无项目数据</td></tr></tbody>
      </table>
      <table v-else>
        <thead><tr><th v-for="head in headers" :key="head">{{ head }}</th><th v-if="section !== 'costs' && !(section === 'projects' && role === 'member')">操作</th></tr></thead>
        <tbody>
          <tr v-for="row in rowSource" :key="row.id">
            <td v-for="(cell, i) in cells(row)" :key="i">{{ cell }}</td>
            <td v-if="section === 'projects' && role !== 'member'"><button class="button" @click="showHistory('project', row.id)"><History :size="15" />分派历史</button></td>
            <td v-if="section === 'budgets'" class="row-actions">
              <button v-if="canAccount && !row.frozen" class="button" @click="open('freeze', row)">冻结</button>
              <button class="button" @click="showHistory('budget', row.id)"><History :size="15" />版本</button>
            </td>
            <td v-if="section === 'timesheets'" class="row-actions">
              <button v-if="row.edit" class="button" @click="open('revise', row)"><Pencil :size="15" />修改</button>
              <button v-if="row.reviewLines?.length" class="button" @click="open('review', row)"><ClipboardCheck :size="15" />审核</button>
              <button v-if="row.coordinate" class="button" @click="open('coordinate', row)">协调</button>
              <button v-if="row.post" class="button" @click="open('post', row)">入账</button>
              <button class="button" @click="showHistory('entry', row.id)"><History :size="15" />版本</button>
              <details v-if="row.reviewNotes.length"><summary>审核记录</summary><p v-for="(review, i) in row.reviewNotes" :key="i">{{ review.line === 'project_review' ? '项目线' : '行政线' }}：{{ review.decision === 'approved' ? '通过' : '退回' }} {{ review.note }}</p></details>
            </td>
            <td v-if="section === 'final-accounts'">
              <button v-if="canAccount && !row.final" class="button" @click="open('close', row)"><Check :size="16" />确认决算</button>
              <button v-if="row.final" class="button" @click="showHistory('final', row.final.id)"><History :size="15" />决算依据</button>
            </td>
          </tr>
          <tr v-if="!rowSource.length"><td class="empty" :colspan="headers.length + 1">暂无可见记录</td></tr>
        </tbody>
      </table>
    </div>
  </section>
  <section v-if="data && pageKey === 'home' && role === 'admin'" class="surface role-extra">
    <div class="section-heading"><h2>部门经营汇总</h2><button class="button" @click="download(true)"><Download :size="16" />导出汇总 CSV</button></div>
    <div class="table-scroll"><table>
      <thead><tr><th v-for="head in summaryHeaders" :key="head">{{ head }}</th></tr></thead>
      <tbody>
        <tr v-for="row in data.summary" :key="row.department"><td v-for="(cell, i) in summaryCells(row)" :key="i">{{ cell }}</td></tr>
        <tr v-if="!data.summary.length"><td class="empty" :colspan="summaryHeaders.length">暂无项目数据</td></tr>
      </tbody>
    </table></div>
  </section>
  <section v-if="section === 'costs' && data?.costDetails?.length" class="surface role-extra">
    <div class="section-heading"><h2>成本归集明细</h2></div>
    <div class="table-scroll"><table><thead><tr><th>项目</th><th>成本类别</th><th>金额</th><th>操作</th></tr></thead>
      <tbody><tr v-for="row in data.costDetails" :key="row.id"><td>{{ row.project__code }}</td>
        <td>{{ { labor: '直接人工', expense: '直接费用', allocated: '间接分摊' }[row.kind] }}</td>
        <td>{{ cash(row.amount) }}</td><td><button class="button" @click="showHistory('cost', row.id)"><History :size="15" />归集依据</button></td>
      </tr></tbody>
    </table></div>
  </section>
  <section v-if="section === 'costs' && data?.allocations?.length" class="surface role-extra">
    <div class="section-heading"><h2>分摊批次</h2></div>
    <div class="table-scroll"><table><thead><tr><th>来源单号</th><th>部门</th><th>金额</th><th>期间</th><th>状态</th><th>操作</th></tr></thead>
      <tbody><tr v-for="row in data.allocations" :key="row.id"><td>{{ row.reference }}</td><td>{{ row.department }}</td><td>{{ cash(row.amount) }}</td><td>{{ row.start }} 至 {{ row.end }}</td><td>{{ row.status === 'pending' ? '未分配' : '已入账' }}</td><td><button class="button" @click="showHistory('allocation', row.id)"><History :size="15" />分摊依据</button></td></tr></tbody>
    </table></div>
  </section>
  <dialog ref="dialog" class="detail role-dialog">
    <form method="dialog"><button class="icon-button" aria-label="关闭操作"><X :size="18" /></button></form>
    <template v-if="current">
      <h2>{{ forms[current.action][0] }}</h2>
      <form class="role-form" @submit.prevent="save">
        <label v-if="['budget', 'entry'].includes(current.action)">项目<select v-model="values.project" required><option v-for="item in assigned" :key="item.id" :value="item.id">{{ item.code }} {{ item.name }}</option></select></label>
        <label v-for="{ key, label, type, options } in fields" :key="key">{{ label }}
          <select v-if="type === 'stages' || type === 'select'" v-model="values[key]" required><option v-for="[value, text] in type === 'stages' ? stages.map(stage => [stage, stage]) : options" :key="value" :value="value">{{ text }}</option></select>
          <input v-else v-model="values[key]" :type="type === 'money' || type === 'integer' ? 'number' : type" :step="type === 'money' ? '0.01' : undefined" :min="['money','integer'].includes(type) ? 0 : undefined" :max="type === 'integer' ? 1440 : undefined" :required="!(current.action === 'review' && key === 'note' && values.decision !== 'returned') && !(current.action === 'post' && !current.row.minutes)" maxlength="255">
        </label>
        <p v-if="dialogError" class="role-error" role="alert">{{ dialogError }}</p>
        <button class="button primary" type="submit" :disabled="saving">{{ ['freeze', 'close', 'post', 'allocate'].includes(current.action) ? '确认执行' : '保存' }}</button>
      </form>
    </template>
  </dialog>
  <dialog ref="historyDialog" class="detail role-dialog history-dialog">
    <form method="dialog"><button class="icon-button" aria-label="关闭版本"><X :size="18" /></button></form>
    <h2>历史版本</h2>
    <button v-if="historyState?.previous" class="button" @click="historyState = historyState.previous">返回上一层</button>
    <p v-if="historyState?.loading" role="status">正在加载…</p>
    <p v-if="historyState?.error" role="alert" class="role-error">{{ historyState.error }}</p>
    <details v-for="(version, i) in historyState?.rows" :key="version.id" :open="i === 0">
      <summary>第 {{ version.number }} 版 · {{ historyLabels[version.action] || version.action }} · #{{ version.id }}</summary>
      <p>{{ new Date(version.created_at).toLocaleString('zh-CN') }} · {{ version.actor?.name || '系统迁移' }}</p>
      <p v-if="version.payload.legacy">只记录迁移时可见的值。旧版本和当时未留存的归集依据不可复原。</p>
      <dl><template v-for="(value, key) in version.payload" :key="key">
        <template v-if="key !== 'legacy'">
          <dt>{{ fieldLabels[key] || key }}</dt>
          <dd><pre v-if="value && typeof value === 'object'">{{ JSON.stringify(value, null, 2) }}</pre><template v-else>{{ historyValue(value) }}</template></dd>
        </template>
      </template></dl>
      <div v-if="historyState.kind === 'final'" class="filters">
        <button v-if="version.payload.budget_version_id" class="button" @click="showHistory('budget', version.payload.budget_id, version.payload.budget_version_id)">查看冻结预算版本</button>
        <template v-if="canAccount">
          <button v-for="cost in (version.payload.costs || []).filter(item => item.version_id)" :key="cost.id" class="button" @click="showHistory('cost', cost.id, cost.version_id)">成本明细 #{{ cost.id }}</button>
        </template>
      </div>
      <div v-if="historyState.kind === 'cost' && canAccount && version.payload.source_version_id" class="filters">
        <button v-if="version.payload.entry_id" class="button" @click="showHistory('entry', version.payload.entry_id, version.payload.source_version_id)">查看入账投入版本</button>
        <button v-if="version.payload.allocation_id" class="button" @click="showHistory('allocation', version.payload.allocation_id, version.payload.source_version_id)">查看分摊批次版本</button>
      </div>
    </details>
  </dialog>
</template>
