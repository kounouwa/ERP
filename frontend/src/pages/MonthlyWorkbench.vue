<script setup>
import { ArrowUpRight, ChevronRight } from '@lucide/vue'
import { computed, nextTick, ref, watch } from 'vue'
import { api } from '../erp-api'
import { money } from '../data'
import { monthlyHelp, terms } from '../business-help'
import PageHelp from '../PageHelp.vue'
import MonthlyTasks from './MonthlyTasks.vue'
import MonthlyBudgetYear from './MonthlyBudgetYear.vue'
import ForecastHistory from './ForecastHistory.vue'

const props = defineProps({ account: Object, route: Object, active: Boolean, refresh: Number })
const query = computed(() => new URLSearchParams(props.route.search))
const currentMonth = () => new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai' }).format(new Date()).slice(0, 7)
const project = computed(() => query.value.get('project') || '')
const month = computed(() => query.value.get('month') || currentMonth())
const management = computed(() => props.account.role === 'management')
const section = computed(() => management.value ? 'alert' : ['close', 'budget', 'final', 'alert'].includes(query.value.get('section')) ? query.value.get('section') : 'close')
const today = () => new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai' }).format(new Date())
const options = ref([])
const data = ref(null)
const rows = ref([])
const baseline = ref('')
const budgetNote = ref('')
const actionNote = ref('')
const budgetMonth = ref('')
const editing = ref(false)
const busy = ref(false)
const pending = ref(false)
const error = ref('')
const success = ref('')
const version = ref(0)
const columns = [['software_revenue', '软件收入'], ['hardware_revenue', '硬件收入'], ['labor_cost', '人力成本'],
  ['procurement_cost', '采购成本'], ['other_cost', '其他成本'], ['unclassified_cost', '待分类 / 未分摊']]
const baseComparisonRows = [['revenue', '收入合计'], ['labor', '人力成本'], ['direct', '直接成本'], ['other', '其他 / 分摊成本'],
  ['cost', '成本合计'], ['gross', '毛利'], ['margin', '毛利率']]
const statuses = { draft: '待提交', submitted: '待财务审核', confirmed: '财务已确认', returned: '财务退回', stale: '依据已变化，需重新核对' }
const final = computed(() => data.value?.comparison)
const comparisonRows = computed(() => {
  const unclassified = Number(final.value?.budget?.unclassified || 0)
  if (unclassified <= 0) return baseComparisonRows
  return [['revenue', '收入合计'], ['unclassified', '待分类 / 未分摊预算'], ['cost', '成本合计'],
    ['gross', '毛利'], ['margin', '毛利率']]
})
const visibleBudget = computed(() => data.value?.draft || data.value?.returned || data.value?.frozen)
const alert = computed(() => data.value?.alert)
const overviewHelp = computed(() => [
  ...monthlyHelp.choose,
  ...(management.value ? monthlyHelp.managementAlert :
    props.account.role === 'finance' ? [...monthlyHelp.financeBudget, ...monthlyHelp.financeFinal] :
    [...monthlyHelp.leadBudget, ...monthlyHelp.leadFinal, ...monthlyHelp.leadAlert]),
])
const overviewAnchors = computed(() => {
  const month = '[data-guide=monthly-month]'
  if (data.value) return [month]
  if (management.value) return [month, '[data-guide=monthly-alert-directory]', '[data-guide=monthly-alert-directory]']
  if (props.account.role === 'finance') return [month, '[data-guide=monthly-budget-directory]', '[data-guide=monthly-budget-directory]',
    '[data-guide=monthly-final-directory]', '[data-guide=monthly-final-directory]']
  return [month, '[data-guide=monthly-budget-directory]', '[data-guide=monthly-budget-directory]',
    '[data-guide=monthly-budget-directory]', '[data-guide=monthly-final-directory]',
    '[data-guide=monthly-final-directory]', '[data-guide=monthly-alert-directory]']
})
const focusRow = computed(() => rows.value.find(row => row.month === budgetMonth.value))
const year = computed(() => Number(budgetMonth.value.slice(0, 4)))
const outsideProject = computed(() => {
  const { start, end } = data.value?.project || {}
  return (start && budgetMonth.value < start.slice(0, 7)) || (end && budgetMonth.value > end.slice(0, 7))
})
const frozenMonth = computed(() => data.value?.frozen?.lines.some(row => row.month === budgetMonth.value))
const canEditMonth = computed(() => editing.value && !outsideProject.value)
const retainMonth = computed(() => frozenMonth.value || data.value?.returned?.lines.some(row => row.month === budgetMonth.value))
const validAmounts = computed(() => rows.value.every(row => columns.every(([key]) => {
  const amount = row[key]
  return /^\d+(\.\d{1,2})?$/.test(String(amount)) && Number(amount) < 1e12
})))
const canSave = computed(() => !busy.value && rows.value.length && validAmounts.value && budgetNote.value.trim())
const budgetStatus = computed(() => data.value?.budgetSubmitted ? '待财务审核' : data.value?.draft ? '草稿' : data.value?.returned ? '已退回' : data.value?.frozen ? '当前冻结版本' : '待编制')
let loadedProject = ''
const formKey = () => JSON.stringify([rows.value, budgetNote.value])
const dirty = computed(() => Boolean(actionNote.value || editing.value && formKey() !== baseline.value))
defineExpose({ hasUnsavedChanges: () => dirty.value })

function href(targetProject = project.value, targetMonth = month.value, targetSection = section.value) {
  const params = new URLSearchParams({ month: targetMonth, section: targetSection })
  if (targetProject) params.set('project', targetProject)
  return '/monthly/?' + params
}

function navigate(event, targetProject, targetMonth) {
  if (dirty.value && !window.confirm('切换后会丢失当前尚未保存的输入。继续切换？')) {
    event.target.value = event.target.type === 'month' ? month.value : project.value
    return
  }
  // Use the workspace link handler to retain history and the existing tab.
  const link = document.createElement('a')
  link.href = href(targetProject, targetMonth)
  event.currentTarget.parentElement.append(link)
  link.click()
  link.remove()
}

const tabs = [['close', '成本闭环'], ['budget', '预算编制'], ['final', '月度决算'], ['alert', '毛利预警']]
function confirmLeave(event) {
  if (dirty.value && !window.confirm('切换后会丢失当前尚未保存的输入。继续切换？')) event.preventDefault()
}

function prepareEditor(payload) {
  const draft = payload.draft || payload.returned
  const source = draft || payload.frozen
  rows.value = (source?.lines || []).map(row => ({ ...row }))
  budgetNote.value = draft?.note || ''
  baseline.value = formKey()
  if (loadedProject !== project.value || !budgetMonth.value) budgetMonth.value = month.value
  loadedProject = project.value
  editing.value = Boolean(payload.canSaveBudget && (payload.draft || !payload.frozen?.lines.length))
}

function blankRow(month) {
  return { month, note: '', ...Object.fromEntries(columns.map(([key]) => [key, '0.00'])) }
}

function addRow() {
  if (!canEditMonth.value || focusRow.value || rows.value.length >= 120) return
  rows.value = [...rows.value, blankRow(budgetMonth.value)].sort((a, b) => a.month.localeCompare(b.month))
  nextTick(() => document.querySelector('[data-guide=monthly-budget-amount]')?.focus())
}

function moveMonth(delta) {
  const current = Number(budgetMonth.value.slice(5)) - 1 + delta
  const newYear = year.value + Math.floor(current / 12)
  const newMonth = (current + 12) % 12 + 1
  if (newYear >= 1900 && newYear <= 9998) budgetMonth.value = newYear + '-' + String(newMonth).padStart(2, '0')
}

function changeBudgetMonth(event) {
  if (event.target.validity.valid && /^[0-9]{4}-[0-9]{2}$/.test(event.target.value)) budgetMonth.value = event.target.value
  else event.target.value = budgetMonth.value
}

watch(() => [project.value, month.value, section.value], () => { success.value = '' }, { flush: 'sync' })
watch(() => [props.active, project.value, month.value, section.value, version.value, props.refresh],
  async (current, previous, cleanup) => {
    if (!props.active) return
    if (dirty.value && current.slice(1, 5).every((value, index) => value === previous?.[index + 1])) return
    let live = true
    cleanup(() => { live = false })
    error.value = ''
    pending.value = true
    data.value = null
    actionNote.value = ''
    const [_, target, period] = current
    if (period !== previous?.[2]) budgetMonth.value = period
    try {
      const [list, detail] = await Promise.all([
        api('monthly/tasks/?month=' + encodeURIComponent(period)),
        target ? api('monthly/projects/' + target + '/?month=' + encodeURIComponent(period)) : null,
      ])
      if (!live) return
      options.value = list.projects
      data.value = detail
      if (detail) prepareEditor(detail)
    } catch (err) {
      if (live) error.value = err.message
    } finally {
      if (live) pending.value = false
    }
  }, { immediate: true })

async function act(action) {
  if (!data.value || busy.value) return
  busy.value = true
  error.value = ''
  success.value = ''
  try {
    const path = 'monthly/projects/' + project.value + '/'
    if (action === 'generate-baseline') {
      await api(path + action + '/', {})
    } else if (action === 'save-budget' || action === 'submit-budget') {
      const token = data.value.budgetToken
      await api(path + action + '/', action === 'save-budget' ? { token, lines: rows.value, note: budgetNote.value } : { token })
    } else if (action === 'freeze' || action === 'return-budget') {
      await api('actions/' + action + '/', { project: Number(project.value), id: data.value.draft.id,
        version: data.value.draft.version, note: actionNote.value })
    } else {
      const isAlert = action === 'feedback' || action === 'confirm-alert'
      await api(path + action + '/', { month: month.value, note: actionNote.value,
        token: isAlert ? alert.value.basis : final.value.token,
        ...(isAlert ? { feedback: alert.value.feedback?.id } : { review: final.value.review.current?.id ?? null }) })
    }
    success.value = { 'generate-baseline': '已按项目执行月份生成并保存冻结预算的月度明细。', 'save-budget': '草稿已保存。', 'submit-budget': '已提交财务审核。', freeze: '月度预算已冻结。',
      'return-budget': '已退回项目负责人。', 'submit-final': '差额原因已交财务审核。', 'confirm-final': '月度决算已确认。',
      'return-final': '已退回月度决算。', feedback: '反馈已记录。', 'confirm-alert': '沟通确认已记录。' }[action]
    baseline.value = formKey()
    actionNote.value = ''
    version.value++
  } catch (err) { error.value = err.message }
  finally { busy.value = false }
}

function value(row, key) {
  if (key === 'unclassified' && row !== final.value?.budget) return '—'
  return key === 'margin' && row?.[key] != null ? row[key] + '%' : money(row?.[key])
}
function variance(key) {
  if (key === 'unclassified') return '—'
  const { budget, actual } = final.value
  if (budget?.[key] == null || actual?.[key] == null) return '—'
  const delta = Number(actual[key]) - Number(budget[key])
  return key === 'margin' ? delta.toFixed(2) + ' 个百分点' : money(delta)
}
</script>

<template>
  <div class="monthly-workbench">
    <div class="monthly-title section-heading"><div><h1>{{ management ? '项目毛利预警' : '月度项目工作' }}</h1>
      <p>{{ management ? '在已授权项目中查看预警、读取负责人反馈并确认沟通。' : '查看项目全年预算、滚动成本预测（EAC）与月度决算，在同一页完成预算、预测和月结核对。' }}</p></div>
      <button class="button" type="button" data-guide="monthly-refresh" :disabled="pending || busy || dirty" @click="version++">刷新数据</button></div>
    <div class="monthly-help-bar">
      <a class="button page-help-trigger monthly-flow-link" href="/guide/#monthly-project-flow">月度项目工作完整流程</a>
      <PageHelp :active="active" :title="management ? '预警待办与筛选' : '月度待办与筛选'" :steps="data ? monthlyHelp.choose : overviewHelp" :anchors="overviewAnchors" target="monthly-overview-help" />
      <PageHelp v-if="!management && section === 'close'" :active="active" title="月度成本闭环" :steps="monthlyHelp.close" :anchors="['[data-tutorial=monthly-close-tab], [data-guide=monthly-month]', '[data-tutorial=monthly-close-switch], [data-tutorial=monthly-budget-tab], [data-tutorial=monthly-final-tab], [data-guide=monthly-month]']" target="monthly-close-help" />
      <PageHelp v-if="!management" :active="active" title="月度预算" :steps="account.role === 'finance' ? monthlyHelp.financeBudget : monthlyHelp.leadBudget" :terms="[terms.frozen, terms.margin]" :anchors="['[data-guide=monthly-project], [data-guide=monthly-month]', '[data-guide=monthly-budget-amount], [data-guide=monthly-budget-year], [data-guide=monthly-budget-freeze], [data-tutorial=monthly-budget-tab]', '[data-tutorial=monthly-budget-save], [data-tutorial=monthly-budget-tab]']" related="/guide/#monthly-project-flow" target="monthly-budget-directory" />
      <PageHelp v-if="!management" :active="active" title="月度决算" :steps="account.role === 'lead' ? monthlyHelp.leadFinal : monthlyHelp.financeFinal" :terms="[terms.final, terms.actual, terms.allocation]" :anchors="['[data-tutorial=monthly-final-tab], [data-guide=monthly-month]', '[data-guide=monthly-final-note], [data-tutorial=monthly-final-tab]']" related="/guide/#monthly-project-flow" target="monthly-final-directory" />
      <PageHelp :active="active" title="毛利预警" :steps="management ? monthlyHelp.managementAlert : account.role === 'lead' ? monthlyHelp.leadAlert : ['核对冻结预算毛利与警戒线。在授权范围内查看负责人反馈及沟通记录。']" :terms="[terms.margin, terms.alert]" :anchors="['[data-guide=monthly-alert-note], [data-guide=monthly-alert-history], [data-tutorial=monthly-alert-tab], [data-guide=monthly-month]', '[data-guide=monthly-alert-note], [data-guide=monthly-alert-history]']" target="monthly-alert-directory" />
    </div>
    <div class="surface monthly-selectors">
      <label>项目<select aria-label="项目" :data-guide="!pending && (options.length || data) ? 'monthly-project' : undefined" :value="project" @change="navigate($event, $event.target.value, month)">
        <option value="">{{ management ? '选择有预警的项目' : '选择项目' }}</option>
        <option v-if="project && !options.some(option => String(option.id) === project)" :value="project">当前项目 #{{ project }}</option>
        <option v-for="option in options" :value="String(option.id)" :key="option.id">{{ option.code }} {{ option.name }}</option>
      </select></label>
      <p v-if="!pending && !options.length && !project && !error" class="field-hint">{{ management ? '该月暂无授权毛利预警，可换月查看。' : '该月暂无可选授权项目，可换月或刷新。' }}</p>
      <label v-if="section !== 'budget' || !project">月份<input aria-label="月份" :data-guide="pending ? undefined : 'monthly-month'" type="month" :value="month" @change="navigate($event, project, $event.target.value)"></label>
    </div>
    <p v-if="error" class="notice role-error" role="alert">{{ error }} <button class="text-button" @click="version++">刷新数据</button></p>
    <p v-if="success" class="monthly-success" role="status">{{ success }}</p>
    <p v-if="pending" role="status">正在读取项目数据…</p>
    <MonthlyTasks v-if="!project" :account="account" :active="active" :refresh="refresh + version" :month="month" />

    <template v-if="data">
      <section class="surface monthly-project">
        <div><span>{{ data.project.code }}</span><h2>{{ data.project.name }}</h2></div>
        <dl v-if="!management"><div><dt>项目负责人</dt><dd>{{ data.project.lead }}</dd></div>
          <div><dt>合同金额（台账）</dt><dd>{{ money(data.project.contract) }}</dd></div>
          <div><dt>计划成本（台账）</dt><dd>{{ money(data.project.plannedCost) }}</dd></div>
          <div><dt>项目类型</dt><dd>{{ data.project.projectType }}</dd></div>
          <div><dt>收入确认方式</dt><dd>{{ data.project.revenueMethod }}</dd></div>
          <div><dt>项目周期</dt><dd>{{ data.project.start || '未登记' }} 至 {{ data.project.end || '未登记' }}</dd></div></dl>
      </section>
      <nav v-if="!management" class="monthly-tabs" aria-label="月度工作步骤">
        <a v-for="[key, label] in tabs" :key="key" :data-tutorial="'monthly-' + key + '-tab'" :href="href(project, section === 'budget' ? budgetMonth : month, key)" :aria-current="section === key ? 'page' : undefined" @click="confirmLeave">{{ label }}</a>
      </nav>

      <section v-if="section === 'close'" class="surface ledger-panel monthly-panel monthly-close-intro">
        <div class="section-heading"><div><h2>{{ month }} 月度成本确认单</h2><p>预算基线 → 滚动预测（EAC）→ 月度决算，在同一页完成；仍可切换到只看预算或只看决算。</p></div>
          <div class="dialog-actions" data-tutorial="monthly-close-switch"><a :href="href(project, month, 'budget')" class="button" @click="confirmLeave">只看预算</a><a :href="href(project, month, 'final')" class="button" @click="confirmLeave">只看决算</a></div></div>
        <ol class="monthly-steps"><li>核对预算基线与待处理记录</li><li>更新剩余工作估算并提交财务复核</li><li>填写差额原因并提交月结</li></ol>
        <p class="quiet">本页不改变成本口径：预算仍是基线，EAC 是滚动预测，月度决算确认当月实际与预算差异。</p>
      </section>
      <section v-if="['budget', 'close'].includes(section)" class="surface ledger-panel monthly-panel annual-budget-panel">
        <div class="section-heading annual-budget-heading">
          <div><h2>全年收支预算</h2><p>{{ budgetStatus }} · {{ visibleBudget ? 'B-' + visibleBudget.id : '预算版本保存后生成' }}</p></div>
          <a v-if="final" :href="href(project, budgetMonth, 'final')" class="button" @click="confirmLeave">查看所选月决算</a>
        </div>
        <p>预算单位为元。合同金额和计划成本来自项目档案，供编制参照。月度金额由负责人按项目依据填写，台账金额不分摊到各月。系统未登记预算金额的含税口径，请按合同和财务要求核对。</p>
        <p v-if="data.returned" class="notice">退回原因　{{ data.returned.returnedReason }}</p>
        <p v-if="data.frozen">冻结基线 B-{{ data.frozen.id }}{{ data.frozen.lines.length ? ' · 已保留用于月度决算' : ' · 年度总额版本，暂无固化月度明细' }}</p>
        <p v-if="data.frozen && !data.frozen.lines.length" class="notice">系统已按项目执行月份把年度冻结总额等比拆分，月度对照可直接读取，不再被 blocked。可一键固化为后续可修订的月度明细。<button v-if="data.canGenerateBaseline" type="button" class="button" :disabled="busy" @click="act('generate-baseline')">一键生成月度明细</button></p>
        <div class="annual-budget-toolbar">
          <button class="button" type="button" :disabled="busy || budgetMonth === '1900-01'" @click="moveMonth(-1)">上个月</button>
          <label>查看或编辑月份<input type="month" aria-label="预算月份" data-guide="monthly-month" :value="budgetMonth" min="1900-01" max="9998-12" :disabled="busy" @change="changeBudgetMonth"></label>
          <button class="button" type="button" :disabled="busy || budgetMonth === '9998-12'" @click="moveMonth(1)">下个月</button>
        </div>
        <section class="annual-budget-detail" aria-labelledby="budget-month-title">
          <div class="section-heading"><div><h3 id="budget-month-title">{{ budgetMonth }} 月预算</h3><p>{{ frozenMonth ? '该月已有冻结基线，修订另存新版本' : outsideProject ? '超出项目登记周期' : focusRow ? budgetStatus : '尚未录入' }}</p></div>
            <button v-if="data.canSaveBudget && !editing && !outsideProject" class="button" type="button" @click="editing = true">从{{ data.returned ? '退回' : '冻结' }}版本新建草稿</button>
          </div>
          <form v-if="editing" id="annual-budget-form" @submit.prevent="act('save-budget')">
            <template v-if="canEditMonth && focusRow">
              <div class="annual-budget-fields">
                <label v-for="([key, label], index) in columns" :key="key">{{ label }}（元）<input type="number" :data-guide="index === 0 ? 'monthly-budget-amount' : undefined" min="0" max="999999999999.99" step="0.01" inputmode="decimal" required :disabled="busy" v-model="focusRow[key]"></label>
              </div>
              <label class="monthly-note">本月说明<input maxlength="255" :disabled="busy" v-model="focusRow.note"></label>
              <button v-if="!retainMonth" class="text-button" type="button" :disabled="busy" @click="rows = rows.filter(row => row !== focusRow)">移除该月草稿行</button>
            </template>
            <p v-else-if="canEditMonth"><button class="button" type="button" :disabled="busy || rows.length >= 120" data-guide="monthly-budget-add" @click="addRow">录入该月预算</button></p>
            <p v-else-if="frozenMonth" class="field-hint">冻结基线保留用于月度对照，预算修订须另存草稿并再次审核。</p>
            <label class="monthly-note">预算编制或调整说明<textarea data-guide="monthly-budget-note" v-model="budgetNote" maxlength="255" required :disabled="busy" rows="2"></textarea></label>
            <p class="field-hint">金额填 0 或正数，最多两位小数。切换月份会保留本页编辑，保存会提交全部已录入月份的草稿。填写空白或非法金额的位置后可保存。</p>
            <div class="monthly-actions"><button class="button primary" :disabled="!canSave" data-tutorial="monthly-budget-save">保存预算草稿</button>
              <button v-if="data.draft" type="button" data-guide="monthly-budget-submit" class="button" :disabled="busy || formKey() !== baseline" @click="act('submit-budget')">提交财务审核</button>
              <span class="field-hint" role="status">{{ dirty ? '有尚未保存的编辑' : data.draft ? '当前草稿已保存' : '' }}</span>
            </div>
          </form>
          <p v-else-if="focusRow?.note">本月说明　{{ focusRow.note }}</p>
          <p v-else-if="!focusRow && !outsideProject && !data.canSaveBudget">等待负责人编制或提交该月预算。</p>
        </section>
        <div class="annual-budget-caption"><h3>{{ year }} 年预算明细</h3><p>按月份查看。表格可横向滚动，首列保持可见。毛利率按收入计算，收入为零时显示「—」。</p></div>
        <MonthlyBudgetYear :year="year" :period="budgetMonth" :rows="rows" :frozen="data.frozen?.lines || []" :columns="columns" :start="data.project.start" :end="data.project.end" @select="budgetMonth = $event" />
        <p v-if="!editing && visibleBudget?.note">版本说明　{{ visibleBudget.note }}</p>
        <form v-if="data.canReviewBudget" @submit.prevent="act('return-budget')">
          <label class="monthly-note">退回原因 <span class="field-hint">退回时必填，最多 255 字。</span><textarea v-model="actionNote" maxlength="255" rows="2" required></textarea></label>
          <div class="monthly-actions"><button type="button" class="button primary" data-guide="monthly-budget-freeze" :disabled="busy" @click="act('freeze')">冻结预算</button>
            <button class="button" :disabled="busy || !actionNote.trim()">退回预算</button></div>
        </form>
      </section>
      <section v-if="section === 'close'" class="surface ledger-panel monthly-panel monthly-forecast-panel">
        <div class="section-heading"><div><h2>成本预测（EAC）</h2><p>项目负责人可保存草稿，财务复核后锁定；预测与实际偏差、原因和版本历史都在这里回查。</p></div></div>
        <ForecastHistory :key="project" :project="project" :today="today()" @saved="version++" />
      </section>
      <section v-if="['final', 'close'].includes(section)" class="surface ledger-panel monthly-panel">
        <div class="section-heading"><div><h2>{{ month }} 月度决算</h2><p>{{ statuses[final.review.status] }}</p></div></div>
        <ol v-if="account.role === 'lead'" class="monthly-steps"><li>协调工时、费用和收入凭据</li><li>核对冻结预算与已入账实际</li><li>填写差额原因并提交</li></ol>
        <ol v-else class="monthly-steps"><li>完成投入入账和收入确认</li><li>核对差额原因与依据</li><li>确认或退回本月决算</li></ol>
        <p v-if="final?.budget && Number(final.budget.unclassified) > 0" class="notice">该月预算包含待分类 / 未分摊预算 {{ money(final.budget.unclassified) }} 元；财务确认成本类别前仅参与总预算对照，不参与人力、直接和其他成本的分类差异评价。</p>
        <div class="table-scroll table-responsive" tabindex="0" role="region" aria-label="预算实际对照"><table class="monthly-comparison"><thead><tr><th>项目</th><th>冻结预算</th><th>已确认 / 已入账实际</th><th>差额</th><th v-if="final.estimate">成本估算</th></tr></thead>
          <tbody><tr v-for="[key,label] in comparisonRows" :key="key"><th scope="row" class="cell-primary">{{ label }}</th><td data-label="冻结预算">{{ value(final.budget, key) }}</td><td data-label="已确认 / 已入账实际">{{ value(final.actual, key) }}</td><td data-label="差额">{{ variance(key) }}</td><td v-if="final.estimate" data-label="成本估算">{{ value(final.estimate, key) }}</td></tr></tbody></table></div>
        <p v-if="final.budget">冻结比较依据 #{{ final.budgetId }} · 预算软件收入 {{ money(final.budget.software) }} · 硬件收入 {{ money(final.budget.hardware) }}。</p>
        <p>实际依据　收入确认及冲销 {{ final.counts.revenueRecords }} 笔 · 成本入账 {{ final.counts.costRecords }} 笔。实际直接成本取已入账直接费用。</p>
        <p v-if="final.actual.cost == null">当前权限下隐藏涉及个人金额的成本和毛利。</p>
        <p v-if="final.blocked" class="notice">{{ !final.monthEnded ? '本月结束后可提交。' : !final.budget ? '需先冻结该月预算。' : '' }} 待处理投入 {{ final.counts.pendingEntries }} 项（可入账 {{ final.counts.readyToPost }} 项），待确认收入凭据 {{ final.counts.pendingRevenue }} 项，待分摊 {{ final.counts.pendingAllocations }} 项，发生日期待核对成本 {{ final.counts.undated }} 项。</p>
        <div class="monthly-source-links"><a v-if="account.menus.includes('timesheets')" :href="'/timesheets/?project=' + project + (account.role === 'finance' ? '&queue=post' : '')">工时与费用 <ArrowUpRight :size="15" /></a><a v-if="account.role !== 'lead'" :href="'/?revenueProject=' + project + '&revenueMonth=' + month + '#revenue-evidence'">收入凭据与确认 <ArrowUpRight :size="15" /></a><a v-if="account.role !== 'lead' && account.menus.includes('costs')" href="/costs/">财务核算 <ArrowUpRight :size="15" /></a></div>
        <form v-if="final.canSubmit || final.canDecide" @submit.prevent="act(final.canSubmit ? 'submit-final' : 'confirm-final')">
          <label class="monthly-note">{{ final.canSubmit ? '差额原因' : '审核说明' }}<span class="field-hint">必填，最多 500 字。</span><textarea data-guide="monthly-final-note" v-model="actionNote" maxlength="500" rows="3" required></textarea></label>
          <div class="monthly-actions"><button class="button primary" :disabled="busy || !actionNote.trim()">{{ final.canSubmit ? final.review.status === 'submitted' ? '更新差额原因' : '提交差额原因' : '确认月度决算' }}</button>
            <button v-if="final.canDecide" type="button" class="button" :disabled="busy || !actionNote.trim()" @click="act('return-final')">退回月度决算</button></div>
        </form>
        <p v-if="final.review.status === 'confirmed'"><a v-if="account.role !== 'lead' && !data.projectClosed" href="/costs/">如需全项目结项，前往财务核算办理项目决算 <ChevronRight :size="15" /></a><span v-else>本月说明和财务确认已留痕。</span></p>
        <details v-if="final.review.notes.length" open><summary>差额原因及审核记录</summary><ul class="monthly-history"><li v-for="item in final.review.notes" :key="item.id"><b>{{ statuses[item.action] }} · {{ item.actor }}</b><span>{{ new Date(item.at).toLocaleString('zh-CN') }}{{ item.current ? '' : ' · 依据已变化' }}</span><p>{{ item.note }}</p></li></ul></details>
      </section>

      <section v-if="section === 'alert'" class="surface ledger-panel monthly-panel">
        <div class="section-heading"><div><h2>{{ month }} 毛利预警</h2><p v-if="alert">{{ alert.confirmed ? '已确认沟通' : alert.feedback ? '已有负责人反馈' : '待负责人反馈' }}</p></div></div>
        <p v-if="!alert">该月当前没有预算毛利预警。预警源于已冻结月度预算和管理员配置的警戒线。</p>
        <template v-else>
          <ol class="monthly-steps"><li>核对冻结预算毛利与警戒线</li><li>项目负责人记录原因和安排</li><li>授权管理层确认沟通</li></ol>
          <div class="monthly-totals"><b>预算毛利率 {{ value(data.comparison.budget, 'margin') }}</b><b>预算毛利 {{ money(data.comparison.budget.gross) }}</b><b>警戒线 {{ alert.threshold }}%</b></div>
          <form v-if="(account.role === 'lead' && !alert.feedback) || (management && alert.feedback && !alert.confirmed)" @submit.prevent="act(management ? 'confirm-alert' : 'feedback')">
            <label class="monthly-note">{{ management ? '沟通情况与确认说明' : '原因、应对措施与沟通安排' }}<span class="field-hint">必填，最多 500 字。</span><textarea data-guide="monthly-alert-note" required maxlength="500" rows="3" v-model="actionNote"></textarea></label>
            <button class="button primary" :disabled="busy || !actionNote.trim()">{{ management ? '确认已沟通' : '提交负责人反馈' }}</button>
          </form>
          <details v-if="alert.history.length" open><summary data-guide="monthly-alert-history">反馈与沟通记录</summary><ul class="monthly-history"><li v-for="item in alert.history" :key="item.id"><b>{{ item.kind === 'feedback' ? '负责人反馈' : '管理层确认' }} · {{ item.actor }}</b><span>{{ new Date(item.at).toLocaleString('zh-CN') }}{{ item.current ? '' : ' · 历史判定依据' }}</span><p>{{ item.note }}</p></li></ul></details>
        </template>
      </section>
    </template>
  </div>
</template>
