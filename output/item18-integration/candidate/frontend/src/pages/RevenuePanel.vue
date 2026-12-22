<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import { api } from '../erp-api'
const props = defineProps({ account: Object, search: String })
const data = ref(null), error = ref(''), selected = ref(''), viewName = ref('')
const selectedProject = computed(() => data.value?.projects.find(project => String(project.id) === selected.value))
const evidence = ref([]), evidenceReference = ref(''), evidenceAmount = ref('')
const expectedOn = ref(new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai' }).format(new Date()))
const confirmedAmount = ref(''), recognizedOn = ref(expectedOn.value)
const correctionAmounts = ref({}), correctionReasons = ref({}), correctedOn = ref(expectedOn.value)
const requestKeys = ref({}), saving = ref(false)
const writable = computed(() => ['finance', 'admin'].includes(props.account.role))
const filters = ref({ year: String(new Date().getFullYear()), quarter: '', type: '', department: '', q: '' })
const views = ref(JSON.parse(localStorage.getItem('wderp-management-views') || '[]'))
const query = computed(() => { const p = new URLSearchParams(); Object.entries(filters.value).forEach(([k,v]) => { if (v) p.set(k,v) }); return p.toString() })
const load = async () => { try { data.value = await api('revenue/?' + query.value) } catch (e) { error.value = e.message } }
watch(() => props.account, load, { immediate: true })
watch(filters, load, { deep: true })
watch(selected, loadEvidence)
watch(() => [props.search, data.value, writable.value], async ([search, result, canWrite], previous) => {
  if (!canWrite || !search) return
  const params = new URLSearchParams(search)
  const id = params.get('revenueProject')
  if (!id) return
  const year = params.get('revenueMonth')?.slice(0, 4)
  if (year && filters.value.year !== year && search !== previous?.[0]) {
    filters.value.year = year
    filters.value.quarter = ''
    filters.value.type = ''
    filters.value.department = ''
    filters.value.q = ''
    return
  }
  if ((!previous || search !== previous[0] || !selected.value) && result?.projects.some(item => String(item.id) === id)) {
    selected.value = id
    await nextTick()
    document.getElementById('revenue-evidence')?.scrollIntoView({ block: 'start' })
  }
}, { immediate: true })
const cash = value => new Intl.NumberFormat('zh-CN', { style: 'currency', currency: 'CNY' }).format(Number(value || 0))
const saveView = () => { const name = viewName.value.trim(); if (!name) return; views.value = [...views.value.filter(x => x.name !== name), { name, filters: { ...filters.value } }]; localStorage.setItem('wderp-management-views', JSON.stringify(views.value)); viewName.value = '' }
const removeView = name => { views.value = views.value.filter(x => x.name !== name); localStorage.setItem('wderp-management-views', JSON.stringify(views.value)) }

async function loadEvidence(projectId) {
  evidence.value = []
  if (!projectId) return
  try { evidence.value = (await api('revenue/projects/' + projectId + '/')).evidence }
  catch (e) { error.value = e.message }
}

async function addEvidence() {
  if (saving.value || !selected.value || !evidenceReference.value || !evidenceAmount.value) return
  saving.value = true
  try {
    const project = data.value.projects.find(row => String(row.id) === selected.value)
    await api('revenue/actions/evidence/', { project: Number(selected.value),
      kind: project.method === '开票' ? 'invoice' : 'acceptance', reference: evidenceReference.value,
      amount: evidenceAmount.value, expectedOn: expectedOn.value })
    evidenceReference.value = ''; evidenceAmount.value = ''
    await load(); await loadEvidence(selected.value)
  } catch (e) { error.value = e.message }
  finally { saving.value = false }
}

async function confirmEvidence(item) {
  if (saving.value || Number(confirmedAmount.value) <= 0) return
  const key = requestKeys.value.confirm || (requestKeys.value.confirm = crypto.randomUUID())
  saving.value = true
  try {
    await api('revenue/actions/recognize/', { project: Number(selected.value), evidence: item.id,
      amount: confirmedAmount.value, recognizedOn: recognizedOn.value, requestKey: key })
    requestKeys.value.confirm = ''; confirmedAmount.value = ''
    await load(); await loadEvidence(selected.value)
  } catch (e) { if (e.status && e.status < 500) requestKeys.value.confirm = ''; error.value = e.message }
  finally { saving.value = false }
}

async function correctRecognition(row) {
  const amount = correctionAmounts.value[row.id]
  const reason = (correctionReasons.value[row.id] || '').trim()
  if (saving.value || Number(amount) <= 0 || !reason) return
  const key = requestKeys.value['correction-' + row.id] || (requestKeys.value['correction-' + row.id] = crypto.randomUUID())
  saving.value = true
  try {
    await api('revenue/actions/correction/', { project: Number(selected.value), recognition: row.id,
      amount, reason, correctedOn: correctedOn.value, requestKey: key })
    requestKeys.value['correction-' + row.id] = ''
    correctionAmounts.value[row.id] = ''; correctionReasons.value[row.id] = ''
    await load(); await loadEvidence(selected.value)
  } catch (e) { if (e.status && e.status < 500) requestKeys.value['correction-' + row.id] = ''; error.value = e.message }
  finally { saving.value = false }
}
</script>
<template>
<section class="surface management-panel"><div class="section-heading"><div><h2>总经理经营视图</h2><p>授权范围内的收入、预算、成本和人员投入</p></div><button class="button" @click="load">刷新数据</button></div>
<p v-if="error" role="alert">{{ error }}</p><template v-if="data">
<div class="management-metrics"><article class="metric"><span class="metric-label">累计已确认收入（全部期间）</span><strong>{{ cash(data.confirmedTotal) }}</strong></article><article class="metric metric-primary"><span class="metric-label">{{ filters.year }}{{ filters.quarter ? ' Q' + filters.quarter : ' 全年' }}期间收入</span><strong>{{ cash(data.periodRevenue) }}</strong><small>按收入确认日期汇总</small></article><article class="metric metric-primary"><span class="metric-label">期间总成本</span><strong>{{ cash(data.totalCost) }}</strong><small>按成本发生日期汇总</small></article><article class="metric metric-primary"><span class="metric-label">期间经营差额</span><strong>{{ cash(data.operatingDifference) }}</strong><small>期间收入减期间成本</small></article><article class="metric"><span>{{ filters.year }} 年预算</span><strong>{{ cash(data.annualBudget) }}</strong></article><article class="metric"><span>{{ filters.year }}{{ filters.quarter ? ' Q' + filters.quarter : ' 全年' }}预算</span><strong>{{ cash(data.quarterBudget) }}</strong><small>执行偏差 {{ cash(data.costVariance) }}</small></article><article v-for="month in data.forecast" :key="month.month" class="metric"><span>{{ month.month }}预测</span><strong>{{ cash(month.amount) }}</strong></article><article class="metric"><span>未来三个月合计</span><strong>{{ cash(data.forecastTotal) }}</strong></article></div>
<div class="dashboard-filters management-filters"><label>年度<input v-model="filters.year" type="number" min="1900" max="9999"></label><label>季度<select v-model="filters.quarter"><option value="">全年</option><option value="1">第一季度</option><option value="2">第二季度</option><option value="3">第三季度</option><option value="4">第四季度</option></select></label><label>类型<select v-model="filters.type"><option value="">全部类型</option><option value="delivery">客户交付</option><option value="platform">平台研发</option><option value="data">数据建设</option><option value="ai">AI 研发</option></select></label><label>部门<select v-model="filters.department"><option value="">全部部门</option><option v-for="d in data.departments" :key="d.department" :value="d.department">{{ d.department }}</option></select></label><label>姓名、工号或项目<input v-model="filters.q" placeholder="姓名、工号、编号或名称"></label></div>
<div class="view-manager"><label>视图名称<input v-model="viewName" maxlength="40"></label><button class="button" @click="saveView">保存视图</button><template v-for="view in views" :key="view.name"><button class="button" @click="Object.assign(filters, view.filters)">{{ view.name }}</button><button class="button button-quiet" @click="removeView(view.name)">删除 {{ view.name }}</button></template></div>
<section class="management-block"><h3>部门经营汇总</h3><div class="table-scroll"><table><thead><tr><th>部门</th><th>项目数</th><th>累计已确认收入</th><th>期间预算</th><th>期间实际成本</th><th>预算偏差</th></tr></thead><tbody><tr v-for="d in data.departments" :key="d.department"><td>{{ d.department }}</td><td>{{ d.projects }}</td><td>{{ cash(d.confirmed) }}</td><td>{{ cash(d.plan) }}</td><td>{{ cash(d.actualCost) }}</td><td>{{ cash(d.variance) }}</td></tr></tbody></table></div></section>
<section class="management-block"><h3>项目预算与人工核查</h3><div class="table-scroll"><table><thead><tr><th>编号</th><th>项目</th><th>部门</th><th>合同额</th><th>累计已确认</th><th>期间预算</th><th>期间实际成本</th><th>人工计划/实际</th><th>工时计划/实际</th><th>偏差依据</th></tr></thead><tbody><template v-for="p in data.projects" :key="p.id"><tr><td>{{ p.code }}</td><td><button class="link-button" @click="selected = selected === String(p.id) ? '' : String(p.id)">{{ p.name }}</button></td><td>{{ p.department }}</td><td>{{ cash(p.contract) }}</td><td>{{ cash(p.confirmed) }}</td><td>{{ cash(p.plan) }}</td><td>{{ cash(p.actualCost) }}</td><td>{{ cash(p.plannedLabor) }} / {{ cash(p.actualLabor) }}</td><td>{{ p.plannedHours }} / {{ p.actualHours }}</td><td>{{ Number(p.variance) > 0 ? '超预算 ' + cash(p.variance) : Number(p.actualHours) > Number(p.plannedHours) * 1.25 ? '工时高于计划 25%' : '正常' }}</td></tr><tr v-if="selected === String(p.id)"><td colspan="10"><b>项目人员索引</b> <span v-for="person in p.people" :key="person.employeeCode">{{ person.name }} · {{ person.employeeCode }} · {{ person.position }} · {{ person.role }} · {{ person.hours }} 小时　</span></td></tr></template><tr v-if="!data.projects.length"><td colspan="10">没有匹配项目</td></tr></tbody></table></div></section>
<section v-if="selected" id="revenue-evidence" class="management-block revenue-evidence"><h3>收入凭据与确认</h3>
<p v-if="selectedProject?.closed" class="quiet" role="status">该项目已最终决算，收入凭据、确认和冲销均为只读。</p>
<form v-if="writable && !selectedProject?.closed" class="dashboard-filters" @submit.prevent="addEvidence"><label>凭据编号<input v-model="evidenceReference" maxlength="100" required></label><label>凭据金额<input v-model="evidenceAmount" type="number" min="0.01" step="0.01" required></label><label>预计签收/开票日期<input v-model="expectedOn" type="date" required></label><button class="button primary" :disabled="saving">录入凭据</button></form>
<div class="table-scroll" tabindex="0" role="region" aria-label="收入凭据与确认明细"><table><thead><tr><th>凭据类型及编号</th><th>预计日期</th><th>凭据金额</th><th>已确认净额</th><th>剩余金额</th><th v-if="writable && !selectedProject?.closed">分次确认</th></tr></thead><tbody>
<template v-for="item in evidence" :key="item.id"><tr><td>{{ item.kind === 'invoice' ? '开票' : '客户签收/验收' }} · {{ item.reference }}</td><td>{{ item.expectedOn }}</td><td>{{ cash(item.amount) }}</td><td>{{ cash(item.confirmed) }}</td><td>{{ cash(item.remaining) }}</td><td v-if="writable && !selectedProject?.closed"><input v-model="confirmedAmount" type="number" min="0.01" :max="item.remaining" step="0.01" aria-label="本次确认金额"><input v-model="recognizedOn" type="date" aria-label="收入确认日期"><button class="button" :disabled="saving || Number(confirmedAmount) <= 0" @click="confirmEvidence(item)">确认收入</button></td></tr>
<template v-for="recognition in item.recognitions" :key="recognition.id"><tr><td colspan="2">确认记录 #{{ recognition.id }} · {{ recognition.recognizedOn }}</td><td>原确认 {{ cash(recognition.amount) }}</td><td>冲销 {{ cash(recognition.corrected) }}</td><td>净额 {{ cash(recognition.net) }}</td><td v-if="writable && !selectedProject?.closed" class="revenue-correction"><input v-model="correctionAmounts[recognition.id]" type="number" min="0.01" :max="recognition.net" step="0.01" aria-label="冲销金额"><input v-model="correctionReasons[recognition.id]" maxlength="255" placeholder="冲销原因" aria-label="冲销原因"><input v-model="correctedOn" type="date" aria-label="冲销日期"><button class="button" :disabled="saving || Number(correctionAmounts[recognition.id]) <= 0 || !correctionReasons[recognition.id]" @click="correctRecognition(recognition)">更正/冲销</button></td></tr><tr v-for="correction in recognition.corrections" :key="correction.id"><td colspan="6">冲销记录 #{{ correction.id }} · {{ correction.date }} · {{ correction.actor }} · {{ cash(correction.amount) }} · {{ correction.reason }}</td></tr></template></template>
<tr v-if="!evidence.length"><td :colspan="writable ? 6 : 5">尚未录入签收或开票凭据</td></tr></tbody></table></div></section>
</template></section></template>
