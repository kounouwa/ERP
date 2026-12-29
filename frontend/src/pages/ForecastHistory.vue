<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { newSubmissionId } from '../submission'
import { api, downloadApi } from '../erp-api'
import { money } from '../data'

const props = defineProps({ project: String, today: String })
const emit = defineEmits(['saved'])
const path = 'forecasts/projects/' + props.project + '/'
const kinds = { labor: '直接人工', expense: '直接费用', allocated: '间接分摊' }
const statusLabels = { draft: '待财务复核', approved: '已复核', returned: '已退回' }
let nextLine = 0
const newLine = (kind, sourceType = 'manual_amount') => ({
  key: ++nextLine, kind, sourceType, noRemaining: false,
  source: '', assumption: '', amount: '', month: '',
  person: '', workDate: '', hours: '', category: '', rule: '',
})
const history = ref(null)
const historyError = ref('')
const loading = ref(false)
const version = ref('')
const detail = ref(null)
const detailLoading = ref(false)
const detailError = ref('')
const comparison = ref(null)
const comparisonLoading = ref(false)
const comparisonError = ref('')
const comparisonVersion = ref('')
const reasonDrafts = ref({})
const reasonSaving = ref('')
const baseline = ref(null)
const baselineError = ref('')
const baselineLoading = ref(false)
const cutoff = ref(props.today)
const lines = ref([])
const saving = ref(false)
const saveError = ref('')
const confirmation = ref('')
const reviewNote = ref('')
const batch = ref({ people: [], workDate: '', hours: '1' })
const canPrice = computed(() => history.value?.canPricePeople && history.value.people.length > 0)
const canSchedule = computed(() => (history.value?.canScheduleHours ?? history.value?.canPricePeople)
  && history.value.people.length > 0)
const defaultLines = () => Object.keys(kinds).map(kind => newLine(kind,
  kind === 'labor' && canSchedule.value ? 'scheduled_hours' : 'manual_amount'))
const hasBaseline = computed(() => baseline.value && !baseline.value.amountsRestricted)
let pendingRequest
let compareSequence = 0

function recordedTime(value) {
  return new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium', timeStyle: 'short', timeZone: 'Asia/Shanghai' })
    .format(new Date(value))
}
function nextMonth(value) {
  const [year, month] = value.slice(0, 7).split('-').map(Number)
  return (month === 12 ? `${year + 1}-01` : `${year}-${String(month + 1).padStart(2, '0')}`)
}
function nextDay(value) {
  const day = new Date(value + 'T00:00:00Z')
  day.setUTCDate(day.getUTCDate() + 1)
  return day.toISOString().slice(0, 10)
}
function setBatchDefaults() {
  batch.value.workDate = nextDay(cutoff.value)
  batch.value.people = []
}

async function loadBaseline() {
  baselineError.value = ''
  if (!history.value?.canCapture) {
    baseline.value = null
    return
  }
  baselineLoading.value = true
  try {
    baseline.value = await api(path + 'baseline/?' + new URLSearchParams({ cutoff: cutoff.value }))
  } catch (failure) {
    baseline.value = null
    baselineError.value = failure.message
  } finally {
    baselineLoading.value = false
  }
}

async function loadHistory(selected) {
  historyError.value = ''
  loading.value = true
  try {
    history.value = await api(path)
    version.value = String(selected ?? history.value.versions[0]?.version ?? '')
    if (!lines.value.length) {
      lines.value = defaultLines()
      setBatchDefaults()
    }
    await loadBaseline()
  } catch (failure) {
    historyError.value = failure.message
  } finally {
    loading.value = false
  }
}

onMounted(() => loadHistory())

watch(version, async (number, _, cleanup) => {
  let current = true
  cleanup(() => { current = false })
  detail.value = null
  detailError.value = ''
  detailLoading.value = Boolean(number)
  if (!number) {
    comparison.value = null
    return
  }
  try {
    const result = await api(path + number + '/')
    if (current) detail.value = result
  } catch (failure) {
    if (current) detailError.value = failure.message
  } finally {
    if (current) detailLoading.value = false
  }
  await loadComparison(number)
})

watch(cutoff, () => {
  setBatchDefaults()
  if (history.value?.canCapture) void loadBaseline()
})

async function loadComparison(selected) {
  if (!selected) {
    comparison.value = null
    return
  }
  const sequence = ++compareSequence
  comparisonLoading.value = true
  comparisonError.value = ''
  comparisonVersion.value = selected
  try {
    const result = await api(path + 'comparison/?' + new URLSearchParams({ version: selected }))
    if (sequence === compareSequence) {
      comparison.value = result
      reasonDrafts.value = Object.fromEntries(result.rows.map(row => [
        reasonKey(row), row.reason || '',
      ]))
    }
  } catch (failure) {
    if (sequence === compareSequence) {
      comparison.value = null
      comparisonError.value = failure.message
    }
  } finally {
    if (sequence === compareSequence) comparisonLoading.value = false
  }
}

function reasonKey(row) {
  return row.month + '|' + row.kind
}

async function saveReason(row) {
  if (!comparison.value?.version) return
  const key = reasonKey(row)
  const reason = String(reasonDrafts.value[key] || '').trim()
  if (!reason) {
    comparisonError.value = '请填写偏差原因。'
    return
  }
  reasonSaving.value = key
  comparisonError.value = ''
  try {
    await api(path + 'comparison/notes/', {
      version: comparison.value.version, month: row.month, kind: row.kind, reason,
    })
    await loadComparison(comparison.value.version)
  } catch (failure) {
    comparisonError.value = failure.message
  } finally {
    reasonSaving.value = ''
  }
}

function replaceAmounts(amounts, source, assumption, month) {
  const planMonth = month || nextMonth(cutoff.value)
  lines.value = Object.keys(kinds).map(kind => {
    const line = newLine(kind, 'manual_amount')
    line.amount = String(amounts[kind] ?? '0.00')
    line.source = source
    line.assumption = assumption
    line.month = planMonth
    return line
  })
}

function applyPlan() {
  if (!hasBaseline.value) return
  replaceAmounts(baseline.value.futurePlanByKind,
    '项目未来月成本计划（系统一键带入）',
    '按截止月之后的有效且未入账月成本计划汇总，三类金额与基准页可逐项核对。',
    baseline.value.futurePlanMonths?.[0]?.slice(0, 7))
}

function scaledAmounts(raw, target) {
  const keys = Object.keys(kinds)
  const weights = keys.map(key => Math.max(0, Number(raw[key] || 0)))
  const total = weights.reduce((sum, value) => sum + value, 0)
  const cents = Math.round(Number(target || 0) * 100)
  const result = {}
  if (!total) {
    keys.forEach(key => { result[key] = '0.00' })
    result.labor = (cents / 100).toFixed(2)
    return result
  }
  let used = 0
  keys.forEach((key, index) => {
    const share = index === keys.length - 1 ? cents - used : Math.round(cents * weights[index] / total)
    used += share
    result[key] = (share / 100).toFixed(2)
  })
  return result
}

function applyRemaining() {
  if (!hasBaseline.value || baseline.value.remainingBudget == null) return
  const plans = baseline.value.futurePlanByKind
  const actuals = baseline.value.actualByKind
  const planTotal = Number(baseline.value.futurePlanTotal || 0)
  const actualTotal = Object.values(actuals).reduce((sum, value) => sum + Number(value || 0), 0)
  const weights = planTotal > 0 ? plans : actualTotal > 0 ? actuals : null
  replaceAmounts(scaledAmounts(weights, baseline.value.remainingBudget),
    '最新冻结年度预算减去截止日累计已入账成本（系统一键带入）',
    planTotal > 0 ? '按未来月计划的三类结构比例分摊剩余预算，保留分币尾差。'
      : actualTotal > 0 ? '没有未来月计划时，按历史已入账成本的类别结构比例分摊剩余预算。'
        : '没有历史或计划类别结构时，剩余预算暂全部列入直接人工，请按剩余工作调整。')
}

function addBatch() {
  if (saving.value) return
  if (!batch.value.people.length) {
    saveError.value = '请至少选择一名项目成员。'
    return
  }
  if (!batch.value.workDate || batch.value.workDate <= cutoff.value) {
    saveError.value = '预计工作日期必须晚于预测截止日。'
    return
  }
  const hours = Number(batch.value.hours)
  if (!(hours > 0)) {
    saveError.value = '请输入大于零的每人预计工时。'
    return
  }
  const room = 30 - lines.value.length
  if (room <= 0) {
    saveError.value = '估算明细最多 30 条。'
    return
  }
  saveError.value = ''
  for (const id of batch.value.people.slice(0, room)) {
    const person = history.value.people.find(item => String(item.id) === String(id))
    if (!person) continue
    const line = newLine('labor', 'scheduled_hours')
    line.person = String(person.id)
    line.workDate = batch.value.workDate
    line.hours = String(hours)
    line.source = '项目成员剩余工时排期（批量生成）'
    line.assumption = '按项目成员剩余工作和有效费率估算。'
    line.month = batch.value.workDate.slice(0, 7)
    lines.value.push(line)
  }
  batch.value.people = []
}

function toggleNoRemaining(line) {
  if (line.noRemaining) {
    line.amount = '0'
    line.sourceType = 'manual_amount'
  }
}

function payloadLine(line) {
  const result = { kind: line.kind, sourceType: line.sourceType, source: line.source, assumption: line.assumption }
  if (line.noRemaining) return { kind: line.kind, sourceType: 'manual_amount', noRemaining: true, amount: '0' }
  if (line.sourceType === 'scheduled_hours') {
    return { ...result, person: Number(line.person), workDate: line.workDate, hours: line.hours }
  }
  if (line.month) result.month = line.month
  if (line.kind === 'expense' && line.category) result.category = Number(line.category)
  if (line.kind === 'allocated' && line.rule) result.rule = Number(line.rule)
  return { ...result, amount: line.amount || '0' }
}

async function save() {
  if (saving.value) return
  confirmation.value = ''
  saveError.value = ''
  saving.value = true
  const data = { cutoff: cutoff.value, estimates: lines.value.map(payloadLine) }
  const signature = JSON.stringify(data)
  try {
    if (pendingRequest?.signature !== signature) pendingRequest = { signature, id: newSubmissionId() }
    const result = await api(path + 'capture/', { ...data, requestId: pendingRequest.id })
    pendingRequest = undefined
    lines.value = defaultLines()
    confirmation.value = result.eac == null
      ? (result.reviewStatus === 'draft' ? '已保存草稿版本 ' : '已记录版本 ') + result.version +
        '。金额仅限具有逐人金额权限的财务人员查看；' + (result.reviewStatus === 'draft' ? '等待财务复核锁定。' : '')
      : '已记录版本 ' + result.version + '，预计完工成本 ' + money(result.eac) + '。'
    emit('saved')
    await loadHistory(result.version)
  } catch (failure) {
    saveError.value = failure.message
  } finally {
    saving.value = false
  }
}

async function review(decision) {
  if (saving.value || !detail.value) return
  confirmation.value = ''
  saveError.value = ''
  saving.value = true
  try {
    const result = await api(path + detail.value.version + '/review/', {
      decision, note: reviewNote.value,
    })
    reviewNote.value = ''
    confirmation.value = decision === 'approved'
      ? '已复核并锁定版本 ' + result.version + '。'
      : '已退回版本 ' + result.version + '，填报人可修改后提交新版本。'
    emit('saved')
    await loadHistory(result.version)
    if (version.value === String(result.version)) {
      // The selected version does not change when finance reviews it, so the
      // version watcher will not fire. Refresh the detail explicitly to remove
      // the review controls and show the locked state.
      detailLoading.value = true
      detailError.value = ''
      try {
        detail.value = await api(path + result.version + '/')
      } catch (failure) {
        detailError.value = failure.message
      } finally {
        detailLoading.value = false
      }
      await loadComparison(result.version)
    }
  } catch (failure) {
    saveError.value = failure.message
  } finally {
    saving.value = false
  }
}

async function exportComparison() {
  if (!comparison.value?.version) return
  try {
    await downloadApi(path + 'comparison/csv/?' + new URLSearchParams({ version: comparison.value.version }),
      `预测实际偏差-${props.project}.csv`)
  } catch (failure) {
    comparisonError.value = failure.message
  }
}
</script>

<template>
  <div class="forecast-records">
    <h3>预测版本历史</h3>
    <p v-if="loading" role="status">正在读取预测历史…</p>
    <p v-if="historyError" role="alert">{{ historyError }} <button type="button" class="button" @click="loadHistory()">重试</button></p>
    <template v-if="history">
      <label v-if="history.versions.length" class="forecast-project-select">历史版本
        <select v-model="version">
          <option value="">选择版本</option>
          <option v-for="item in history.versions" :key="item.id" :value="String(item.version)">版本 {{ item.version }} · {{ statusLabels[item.reviewStatus] || item.reviewStatus }} · 截至 {{ item.cutoff }} · {{ recordedTime(item.recordedAt) }} 录入</option>
        </select>
      </label>
      <p v-else>此项目暂无预测数据。</p>
      <p v-if="detailLoading" role="status">正在读取版本明细…</p>
      <p v-if="detailError" role="alert">{{ detailError }}</p>
      <div v-if="detail" class="forecast-detail">
        <p>版本 {{ detail.version }} · 截至 <time :datetime="detail.cutoff">{{ detail.cutoff }}</time> · {{ detail.recordedBy }} 于 {{ recordedTime(detail.recordedAt) }} 录入 · <span class="status">{{ statusLabels[detail.reviewStatus] || detail.reviewStatus }}</span></p>
        <p v-if="detail.reviewedAt" class="quiet">复核：{{ detail.reviewedBy }} · {{ recordedTime(detail.reviewedAt) }}<template v-if="detail.reviewNote"> · {{ detail.reviewNote }}</template></p>
        <dl class="forecast-metrics">
          <div><dt>截至版本截止日累计已入账</dt><dd>{{ money(detail.actual) }}</dd></div>
          <div><dt>剩余工作估算</dt><dd>{{ money(detail.remaining) }}</dd></div>
          <div><dt>该版本预计完工成本</dt><dd>{{ money(detail.eac) }}</dd></div>
        </dl>
        <p v-if="detail.hasRestrictedEstimates" class="quiet">此版本的预测金额及组成均受逐人金额权限限制；仍可查看状态、提交草稿或由财务复核。</p>
        <div v-if="detail.estimates.length" class="table-scroll table-responsive">
          <table aria-label="剩余工作估算明细">
            <thead><tr><th scope="col">类别</th><th scope="col">预计月份</th><th scope="col">方式与来源</th><th scope="col">假设</th><th scope="col">估算金额</th></tr></thead>
            <tbody><tr v-for="(line, index) in detail.estimates" :key="index">
              <th scope="row" class="cell-primary">{{ kinds[line.kind] }}<template v-if="line.category"> · {{ line.category.name }}</template></th>
              <td data-label="预计月份">{{ line.month || '—' }}</td>
              <td data-label="方式与来源">
                {{ line.sourceType === 'scheduled_hours' ? '有效费率计价' : '金额估算' }}<template v-if="line.source"> · {{ line.source }}</template>
                <small v-if="line.rate" class="forecast-basis">{{ line.personName }} · {{ line.workDate }} · {{ line.hours }} 小时 × {{ line.rate.hourlyRate }} 元/小时 · 费率记录 #{{ line.rate.id }}<template v-if="line.rate.version"> · 费率版本 #{{ line.rate.version }}</template></small>
                <small v-else-if="line.sourceType === 'scheduled_hours' && detail.hasRestrictedRate" class="forecast-basis">{{ line.personName }} · {{ line.workDate }}。计价工时、费率及文字依据受费率查看权限限制。</small>
                <small v-if="line.rule" class="forecast-basis">{{ line.rule.name }} · 规则版本 #{{ line.rule.version }}</small>
              </td>
              <td data-label="假设">{{ line.assumption ?? '—' }}</td><td data-label="估算金额">{{ money(line.amount) }}</td>
            </tr></tbody>
          </table>
        </div>
        <form v-if="detail.canReview" class="forecast-review" @submit.prevent="review('approved')">
          <label>财务复核说明（通过可选，退回必填，最多 300 字）
            <textarea v-model="reviewNote" maxlength="300" rows="2"></textarea>
          </label>
          <div class="dialog-actions">
            <button type="submit" class="button primary" :disabled="saving">{{ saving ? '处理中…' : '复核通过并锁定' }}</button>
            <button type="button" class="button" :disabled="saving || !reviewNote.trim()" @click="review('returned')">退回修改</button>
          </div>
        </form>
        <details v-if="detail.actualSources?.length" class="forecast-source-list">
          <summary>查看累计实际的入账依据</summary>
          <div class="table-scroll table-responsive"><table aria-label="累计实际的入账依据">
            <thead><tr><th scope="col">成本记录</th><th scope="col">发生日期</th><th scope="col">成本类别</th><th scope="col">金额</th></tr></thead>
            <tbody><tr v-for="row in detail.actualSources" :key="row.id">
              <th scope="row" class="cell-primary">#{{ row.id }}<template v-if="row.source_version_id"> · 来源版本 #{{ row.source_version_id }}</template></th>
              <td data-label="发生日期">{{ row.occurred_on }}</td><td data-label="成本类别">{{ kinds[row.kind] }}</td><td data-label="金额">{{ money(row.amount) }}</td>
            </tr></tbody>
          </table></div>
        </details>
      </div>

      <section class="forecast-comparison" aria-labelledby="forecast-comparison-title">
        <div class="section-heading"><div><h4 id="forecast-comparison-title">预测与实际偏差</h4><p class="quiet">同一版本按预计月份和成本类别，同屏查看剩余估算、截止日后已入账、待入账、偏差与执行率。</p></div>
          <button v-if="comparison && !comparison.amountsRestricted" type="button" class="button" @click="exportComparison">导出对照 CSV</button></div>
        <p v-if="comparisonLoading" role="status">正在读取预测与实际对照…</p>
        <p v-else-if="comparisonError" role="alert">{{ comparisonError }}</p>
        <template v-else-if="comparison">
          <p v-if="comparison.amountsRestricted" class="quiet">当前账号没有逐人金额查看权限，预测与实际对照金额不显示；请由有权限的财务人员查看。项目负责人仍可提交或修改预测草稿。</p>
          <template v-else-if="comparison.summary">
            <dl class="forecast-metrics">
              <div><dt>版本截止日累计已入账</dt><dd>{{ money(comparison.summary.actualToCutoff) }}</dd></div>
              <div><dt>剩余工作估算</dt><dd>{{ money(comparison.summary.forecastRemaining) }}</dd></div>
              <div><dt>截止日后已入账</dt><dd>{{ money(comparison.summary.actualAfterCutoff) }}</dd></div>
              <div><dt>待入账</dt><dd>{{ money(comparison.summary.pending) }}</dd></div>
              <div><dt>偏差（剩余-已入账-待入账）</dt><dd>{{ money(comparison.summary.variance) }}</dd></div>
              <div><dt>执行率</dt><dd>{{ comparison.summary.execution == null ? '—' : comparison.summary.execution + '%' }}</dd></div>
            </dl>
            <p class="quiet">{{ comparison.basis }} 待入账投入 {{ comparison.pendingEntries }} 条<template v-if="comparison.unvaluedPendingEntries">（其中 {{ comparison.unvaluedPendingEntries }} 条因缺少唯一有效费率未计价）</template>。</p>
            <p class="scroll-hint">左右滑动表格可查看全部列并修改偏差原因。</p>
            <div v-if="comparison.rows.length" class="table-scroll scroll-x">
              <table aria-label="预测与实际偏差明细">
                <thead><tr><th scope="col">月份</th><th scope="col">成本类别</th><th scope="col">剩余估算</th><th scope="col">截止日后已入账</th><th scope="col">待入账</th><th scope="col">偏差</th><th scope="col">执行率</th><th scope="col">偏差原因</th></tr></thead>
                <tbody><tr v-for="row in comparison.rows" :key="row.month + row.kind">
                  <td>{{ row.month }}</td><th scope="row">{{ row.label }}</th><td>{{ money(row.forecast) }}</td><td>{{ money(row.actual) }}</td><td>{{ money(row.pending) }}</td><td>{{ money(row.variance) }}</td><td>{{ row.execution == null ? '—' : row.execution + '%' }}</td>
                  <td><div class="variance-reason"><input v-model="reasonDrafts[reasonKey(row)]" :aria-label="row.month + ' ' + row.label + ' 偏差原因'" maxlength="500" placeholder="说明偏差原因或应对措施"><button type="button" class="button button-quiet" :disabled="reasonSaving === reasonKey(row)" @click="saveReason(row)">{{ reasonSaving === reasonKey(row) ? '保存中…' : '保存原因' }}</button><small v-if="row.reasonBy">最近更新：{{ row.reasonBy }}</small></div></td>
                </tr></tbody>
              </table>
            </div>
            <p v-else class="quiet">该版本截止日之后暂无预测或实际发生额。</p>
          </template>
        </template>
      </section>

      <details v-if="history.canCapture" class="forecast-capture" :open="!history.versions.length">
        <summary>{{ history.canScheduleHours && !history.canPricePeople ? '提交预测草稿（财务复核后锁定）' : '记录新预测' }}</summary>
        <form @submit.prevent="save">
          <p class="quiet">按截止日之后的剩余工作填写三类估算。金额为零的类别可勾选“无剩余”，无需填写长文本依据；保存后生成独立历史版本。{{ history.canScheduleHours && !history.canPricePeople ? '项目负责人版本先保存为草稿，由财务复核锁定。' : '' }}</p>
          <fieldset :disabled="saving" class="forecast-form-fields">
            <legend class="sr-only">新预测输入</legend>
            <p class="field-hint">预测版本号 · 系统自动生成</p>
            <label>预测截止日<input data-tutorial="forecast-cutoff" v-model="cutoff" type="date" min="1900-01-01" :max="today" required></label>
            <section v-if="history.canCapture" class="forecast-baseline" aria-labelledby="forecast-baseline-title">
              <h4 id="forecast-baseline-title">从剩余预算或月计划带入</h4>
              <p v-if="baselineLoading" role="status">正在读取预算和月计划基准…</p>
              <p v-else-if="baselineError" role="alert">{{ baselineError }}</p>
              <template v-else-if="baseline">
                <p v-if="baseline.amountsRestricted" class="quiet">当前权限不显示剩余预算金额；仍可手工填写预测草稿，财务复核时核对。</p>
                <template v-else>
                  <dl class="forecast-metrics">
                    <div><dt>最新冻结年度预算</dt><dd>{{ money(baseline.frozenBudget) }}</dd></div>
                    <div><dt>截止日累计已入账</dt><dd>{{ money(baseline.actualTotal) }}</dd></div>
                    <div><dt>剩余预算</dt><dd>{{ money(baseline.remainingBudget) }}</dd></div>
                    <div><dt>后续月计划合计</dt><dd>{{ money(baseline.futurePlanTotal) }}</dd></div>
                  </dl>
                  <p class="quiet">后续月计划：直接人工 {{ money(baseline.futurePlanByKind.labor) }} · 直接费用 {{ money(baseline.futurePlanByKind.expense) }} · 间接分摊 {{ money(baseline.futurePlanByKind.allocated) }}。{{ baseline.basis }}</p>
                  <div class="dialog-actions">
                    <button type="button" class="button" :disabled="baseline.remainingBudget == null" @click="applyRemaining">按剩余预算带入三类估算</button>
                    <button type="button" class="button" :disabled="Number(baseline.futurePlanTotal) <= 0" @click="applyPlan">按后续月计划带入</button>
                  </div>
                </template>
              </template>
            </section>

            <section v-if="canSchedule" class="forecast-batch" aria-labelledby="forecast-batch-title">
              <h4 id="forecast-batch-title">按成员批量排预计工时</h4>
              <p v-if="!canPrice" class="quiet">项目负责人可按成员和预计工时提交排期，金额由系统按有效费率计算并交财务复核。</p>
              <div class="forecast-batch-fields">
                <label>预计工作日期<input v-model="batch.workDate" type="date" :min="today" required></label>
                <label>每人预计工时（小时）<input v-model="batch.hours" type="number" min="0.01" step="0.01" required></label>
              </div>
              <fieldset class="forecast-batch-people"><legend>选择项目成员（可多选）</legend>
                <label v-for="person in history.people" :key="person.id"><input v-model="batch.people" type="checkbox" :value="String(person.id)"> {{ person.name }}</label>
              </fieldset>
              <button type="button" class="button" :disabled="!batch.people.length || lines.length >= 30" @click="addBatch">生成本次人工估算行</button>
            </section>

            <template v-for="[kind, label] in Object.entries(kinds)" :key="kind">
              <fieldset v-for="(line, index) in lines.filter(item => item.kind === kind)" :key="line.key" class="forecast-estimate">
                <legend>{{ label }} {{ index + 1 }}</legend>
                <label v-if="kind === 'labor' && canSchedule && !line.noRemaining">人工估算方式<select v-model="line.sourceType">
                  <option value="scheduled_hours">预计工时 × 有效费率</option><option value="manual_amount">金额估算</option>
                </select></label>
                <label class="forecast-no-remaining"><input type="checkbox" v-model="line.noRemaining" @change="toggleNoRemaining(line)"> 无剩余工作（零估算，自动生成确认依据）</label>
                <template v-if="line.sourceType === 'scheduled_hours' && !line.noRemaining">
                  <label>项目人员<select v-model="line.person" required><option value="">请选择</option><option v-for="person in history.people" :key="person.id" :value="person.id">{{ person.name }}</option></select></label>
                  <label>预计工作日期<input v-model="line.workDate" type="date" required></label>
                  <label>预计工时<input v-model="line.hours" inputmode="decimal" placeholder="小时" required></label>
                </template>
                <template v-else-if="!line.noRemaining">
                  <label>剩余估算金额（元）<input v-model="line.amount" inputmode="decimal" required></label>
                  <label>预计发生月份<input v-model="line.month" type="month"></label>
                  <label v-if="kind === 'expense'">费用类别<select v-model="line.category">
                    <option value="">未分类</option><option v-for="item in history.categories" :key="item.id" :value="item.id">{{ item.code }} · {{ item.name }}</option>
                  </select></label>
                  <label v-if="kind === 'allocated'">分摊规则（可选，仅作依据）<select v-model="line.rule">
                    <option value="">仅记录估算来源</option><option v-for="item in history.rules" :key="item.id" :value="item.id">{{ item.code }} · {{ item.name }} · {{ item.department }}</option>
                  </select></label>
                </template>
                <template v-if="!line.noRemaining && (line.sourceType === 'scheduled_hours' || Number(line.amount) > 0)">
                  <label>估算来源或资料引用<input v-model="line.source" maxlength="160" required></label>
                  <label>估算假设或零金额原因<textarea v-model="line.assumption" maxlength="300" rows="2" required></textarea></label>
                </template>
                <p v-if="line.noRemaining" class="field-hint">已确认该类剩余工作为零，提交后由系统记录确认依据。</p>
                <button v-if="index > 0" type="button" class="button" @click="lines = lines.filter(item => item.key !== line.key)">移除{{ label }} {{ index + 1 }}</button>
              </fieldset>
              <button type="button" class="button forecast-add" :disabled="lines.length >= 30" @click="lines.push(newLine(kind, kind === 'labor' && canSchedule ? 'scheduled_hours' : 'manual_amount'))">添加{{ label }}估算</button>
            </template>
            <button type="submit" class="button primary">{{ saving ? '正在保存…' : history.canScheduleHours && !history.canPricePeople ? '保存预测草稿' : '保存新预测版本' }}</button>
          </fieldset>
          <p v-if="saveError" role="alert">{{ saveError }}</p>
          <p v-if="confirmation" role="status">{{ confirmation }}</p>
        </form>
      </details>
      <p v-else class="quiet">新预测需要已确认归属且未归档、未决算的项目。</p>
    </template>
  </div>
</template>
