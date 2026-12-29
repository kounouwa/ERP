<script setup>
import PageHelp from '../PageHelp.vue'
import { ancillaryHelp } from '../page-tutorials'
import { computed, ref, watch } from 'vue'
import { api } from '../erp-api'
import { money } from '../data'
import ForecastHistory from './ForecastHistory.vue'

const props = defineProps({ filters: Object, active: Boolean, projects: Array, today: String })
const summary = ref(null)
const loading = ref(false)
const error = ref('')
const refresh = ref(0)
const historyProject = ref('')
const historyOptions = computed(() => props.projects.filter(([id]) =>
  !props.filters.project || String(id) === props.filters.project))
const forecasts = computed(() => new Map(summary.value?.rows.map(row => [String(row.project), row])))
const dateRange = computed(() => {
  const first = summary.value?.firstForecastCutoff
  const last = summary.value?.lastForecastCutoff
  return first && first !== last ? first + ' 至 ' + last : first
})

watch(() => [props.filters.project, props.filters.year, props.filters.month, refresh.value], async (_, __, cleanup) => {
  let current = true
  cleanup(() => { current = false })
  summary.value = null
  error.value = ''
  loading.value = true
  const query = new URLSearchParams({ year: props.filters.year })
  if (props.filters.month) query.set('month', props.filters.month)
  if (props.filters.project) query.set('project', props.filters.project)
  try {
    const result = await api('forecasts/?' + query)
    if (current) summary.value = result
  } catch (failure) {
    if (current) error.value = failure.status === 503
      ? '数据库结构尚未就绪，请联系管理员完成已批准的数据库升级。'
      : failure.message
  } finally {
    if (current) loading.value = false
  }
}, { immediate: true })

watch([() => props.filters.project, historyOptions], ([project, options]) => {
  if (project) historyProject.value = options.some(([id]) => String(id) === project) ? project : ''
  else if (!options.some(([id]) => String(id) === historyProject.value)) historyProject.value = ''
}, { immediate: true })
</script>

<template>
  <section id="completion-forecast" class="surface ledger-panel forecast-panel" aria-labelledby="forecast-title">
    <h2 id="forecast-title">预计完工成本</h2>
    <PageHelp title="预计完工成本" :active="active" :steps="ancillaryHelp.forecast" :anchors="['[data-tutorial=forecast-project]', '[data-tutorial=forecast-cutoff], [data-tutorial=forecast-project]']" />
    <p class="quiet">预测以项目截止日累计已入账实际成本加上同一版本的剩余工作估算计算。所选期间采用截至期末已记录的各项目最新预测。</p>
    <p v-if="loading" role="status">正在读取预计完工成本…</p>
    <p v-else-if="error" role="alert">预计完工成本读取失败。{{ error }}</p>
    <template v-else-if="summary">
      <p role="status">统计截止 <time :datetime="summary.cutoff">{{ summary.cutoff }}</time> · {{ summary.forecastCount }} / {{ summary.projectCount }} 个项目有预测<span v-if="dateRange"> · 预测日期 {{ dateRange }}</span></p>
      <dl v-if="summary.totals" class="forecast-metrics">
        <div><dt>累计已入账实际成本</dt><dd>{{ money(summary.totals.actual) }}</dd></div>
        <div><dt>剩余工作估算</dt><dd>{{ money(summary.totals.remaining) }}</dd></div>
        <div><dt>预计完工成本合计</dt><dd>{{ money(summary.totals.eac) }}</dd></div>
      </dl>
      <p v-else-if="summary.amountsRestricted && summary.forecastCount">预测金额仅限具有逐人金额权限的财务人员查看。</p>
      <p v-else>暂无预测数据</p>
      <div v-if="historyOptions.length && summary.forecastCount" class="table-scroll table-responsive">
        <table aria-label="项目预计完工成本">
          <thead><tr><th scope="col">项目</th><th scope="col">预测截止日</th><th scope="col">累计实际</th><th scope="col">剩余估算</th><th scope="col">预计完工成本</th></tr></thead>
          <tbody>
            <tr v-for="[id, code, name] in historyOptions" :key="id">
              <th scope="row" class="cell-primary">{{ code }} · {{ name }}</th>
              <template v-if="forecasts.has(String(id)) && !forecasts.get(String(id)).amountsRestricted">
                <td data-label="预测截止日">{{ forecasts.get(String(id)).cutoff }}</td>
                <td data-label="累计实际">{{ money(forecasts.get(String(id)).actual) }}</td>
                <td data-label="剩余估算">{{ money(forecasts.get(String(id)).remaining) }}</td>
                <td data-label="预计完工成本">{{ money(forecasts.get(String(id)).eac) }}</td>
              </template>
              <td v-else-if="forecasts.has(String(id))" colspan="4">预测金额受限</td>
              <td v-else colspan="4">暂无预测数据</td>
            </tr>
          </tbody>
        </table>
      </div>
    </template>
    <label v-if="historyOptions.length" class="forecast-project-select">历史和录入项目
      <select v-model="historyProject" data-tutorial="forecast-project">
        <option value="">选择项目</option>
        <option v-for="[id, code, name] in historyOptions" :key="id" :value="String(id)">{{ code }} · {{ name }}</option>
      </select>
    </label>
    <ForecastHistory v-if="historyProject" :key="historyProject" :project="historyProject" :today="today" @saved="refresh++" />
  </section>
</template>
