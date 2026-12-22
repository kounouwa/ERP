<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { api } from '../erp-api'
import { money } from '../data'

const props = defineProps({ project: String, today: String })
const emit = defineEmits(['saved'])
const path = 'forecasts/projects/' + props.project + '/'
const kinds = { labor: '直接人工', expense: '直接费用', allocated: '间接分摊' }
let nextLine = 0
const newLine = (kind, sourceType = 'manual_amount') => ({
  key: ++nextLine, kind, sourceType, source: '', assumption: '', amount: '',
  person: '', workDate: '', hours: '', category: '', rule: '',
})
const defaultLines = () => Object.keys(kinds).map(kind => newLine(kind,
  kind === 'labor' && canPrice.value ? 'scheduled_hours' : 'manual_amount'))
const history = ref(null)
const historyError = ref('')
const loading = ref(false)
const version = ref('')
const detail = ref(null)
const detailLoading = ref(false)
const detailError = ref('')
const cutoff = ref(props.today)
const lines = ref([])
const saving = ref(false)
const saveError = ref('')
const confirmation = ref('')
const canPrice = computed(() => history.value?.canPricePeople && history.value.people.length > 0)
let pendingRequest

function requestId() {
  const bytes = crypto.getRandomValues(new Uint8Array(16))
  bytes[6] = (bytes[6] & 15) | 64
  bytes[8] = (bytes[8] & 63) | 128
  const hex = Array.from(bytes, byte => byte.toString(16).padStart(2, '0')).join('')
  return [hex.slice(0, 8), hex.slice(8, 12), hex.slice(12, 16), hex.slice(16, 20), hex.slice(20)].join('-')
}

function recordedTime(value) {
  return new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium', timeStyle: 'short', timeZone: 'Asia/Shanghai' })
    .format(new Date(value))
}

async function loadHistory(selected) {
  historyError.value = ''
  loading.value = true
  try {
    history.value = await api(path)
    version.value = String(selected ?? '')
    if (!lines.value.length) lines.value = defaultLines()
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
  if (!number) return
  try {
    const result = await api(path + number + '/')
    if (current) detail.value = result
  } catch (failure) {
    if (current) detailError.value = failure.message
  } finally {
    if (current) detailLoading.value = false
  }
})

function payloadLine(line) {
  const result = { kind: line.kind, sourceType: line.sourceType, source: line.source, assumption: line.assumption }
  if (line.sourceType === 'scheduled_hours') {
    return { ...result, person: Number(line.person), workDate: line.workDate, hours: line.hours }
  }
  if (line.kind === 'expense' && line.category) result.category = Number(line.category)
  if (line.kind === 'allocated' && line.rule) result.rule = Number(line.rule)
  return { ...result, amount: line.amount }
}

async function save() {
  if (saving.value) return
  confirmation.value = ''
  saveError.value = ''
  saving.value = true
  const data = { cutoff: cutoff.value, estimates: lines.value.map(payloadLine) }
  const signature = JSON.stringify(data)
  try {
    if (pendingRequest?.signature !== signature) pendingRequest = { signature, id: requestId() }
    const result = await api(path + 'capture/', { ...data, requestId: pendingRequest.id })
    pendingRequest = undefined
    lines.value = defaultLines()
    confirmation.value = result.eac == null
      ? '已记录版本 ' + result.version + '。金额仅限具有逐人金额权限的财务人员查看。'
      : '已记录版本 ' + result.version + '，预计完工成本 ' + money(result.eac) + '。'
    emit('saved')
    await loadHistory(result.version)
  } catch (failure) {
    saveError.value = failure.message
  } finally {
    saving.value = false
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
          <option v-for="item in history.versions" :key="item.id" :value="String(item.version)">版本 {{ item.version }} · 截至 {{ item.cutoff }} · {{ recordedTime(item.recordedAt) }} 录入</option>
        </select>
      </label>
      <p v-else>此项目暂无预测数据。</p>
      <p v-if="detailLoading" role="status">正在读取版本明细…</p>
      <p v-if="detailError" role="alert">{{ detailError }}</p>
      <div v-if="detail" class="forecast-detail">
        <p>版本 {{ detail.version }} · 截至 <time :datetime="detail.cutoff">{{ detail.cutoff }}</time> · {{ detail.recordedBy }} 于 {{ recordedTime(detail.recordedAt) }} 录入</p>
        <dl class="forecast-metrics">
          <div><dt>累计已入账实际成本</dt><dd>{{ money(detail.actual) }}</dd></div>
          <div><dt>剩余工作估算</dt><dd>{{ money(detail.remaining) }}</dd></div>
          <div><dt>该版本预计完工成本</dt><dd>{{ money(detail.eac) }}</dd></div>
        </dl>
        <p v-if="detail.hasRestrictedEstimates" class="quiet">此版本的预测金额及组成均受逐人金额权限限制。</p>
        <div v-if="detail.estimates.length" class="table-scroll">
          <table aria-label="剩余工作估算明细">
            <thead><tr><th scope="col">类别</th><th scope="col">方式与来源</th><th scope="col">假设</th><th scope="col">估算金额</th></tr></thead>
            <tbody><tr v-for="(line, index) in detail.estimates" :key="index">
              <th scope="row">{{ kinds[line.kind] }}<template v-if="line.category"> · {{ line.category.name }}</template></th>
              <td>
                {{ line.sourceType === 'scheduled_hours' ? '有效费率计价' : '财务录入金额' }}<template v-if="line.source"> · {{ line.source }}</template>
                <small v-if="line.rate" class="forecast-basis">{{ line.personName }} · {{ line.workDate }} · {{ line.hours }} 小时 × {{ line.rate.hourlyRate }} 元/小时 · 费率记录 #{{ line.rate.id }}<template v-if="line.rate.version"> · 费率版本 #{{ line.rate.version }}</template></small>
                <small v-else-if="line.sourceType === 'scheduled_hours' && detail.hasRestrictedRate" class="forecast-basis">{{ line.personName }} · {{ line.workDate }}。计价工时、费率及文字依据受费率查看权限限制。</small>
                <small v-if="line.rule" class="forecast-basis">{{ line.rule.name }} · 规则版本 #{{ line.rule.version }}</small>
              </td>
              <td>{{ line.assumption ?? '—' }}</td><td>{{ money(line.amount) }}</td>
            </tr></tbody>
          </table>
        </div>
        <details v-if="detail.actualSources?.length" class="forecast-source-list">
          <summary>查看累计实际的入账依据</summary>
          <div class="table-scroll"><table aria-label="累计实际的入账依据">
            <thead><tr><th scope="col">成本记录</th><th scope="col">发生日期</th><th scope="col">成本类别</th><th scope="col">金额</th></tr></thead>
            <tbody><tr v-for="row in detail.actualSources" :key="row.id">
              <th scope="row">#{{ row.id }}<template v-if="row.source_version_id"> · 来源版本 #{{ row.source_version_id }}</template></th>
              <td>{{ row.occurred_on }}</td><td>{{ kinds[row.kind] }}</td><td>{{ money(row.amount) }}</td>
            </tr></tbody>
          </table></div>
        </details>
      </div>
      <details v-if="history.canCapture" class="forecast-capture">
        <summary>记录新预测</summary>
        <form @submit.prevent="save">
          <p class="quiet">按截止日之后的剩余工作填写三类估算。确认某类无剩余时填写零和确认依据。保存后生成独立历史版本。</p>
          <fieldset :disabled="saving" class="forecast-form-fields">
            <legend class="sr-only">新预测输入</legend>
            <label>预测截止日<input v-model="cutoff" type="date" min="1900-01-01" :max="today" required></label>
            <template v-for="[kind, label] in Object.entries(kinds)" :key="kind">
              <fieldset v-for="(line, index) in lines.filter(item => item.kind === kind)" :key="line.key" class="forecast-estimate">
                <legend>{{ label }} {{ index + 1 }}</legend>
                <label v-if="kind === 'labor' && canPrice">人工估算方式<select v-model="line.sourceType">
                  <option value="scheduled_hours">预计工时 × 有效费率</option><option value="manual_amount">财务录入金额</option>
                </select></label>
                <template v-if="line.sourceType === 'scheduled_hours'">
                  <label>项目人员<select v-model="line.person" required><option value="">请选择</option><option v-for="person in history.people" :key="person.id" :value="person.id">{{ person.name }}</option></select></label>
                  <label>预计工作日期<input v-model="line.workDate" type="date" required></label>
                  <label>预计工时<input v-model="line.hours" inputmode="decimal" placeholder="小时" required></label>
                </template>
                <template v-else>
                  <label>剩余估算金额（元）<input v-model="line.amount" inputmode="decimal" required></label>
                  <label v-if="kind === 'expense'">费用类别<select v-model="line.category" :required="Number(line.amount) > 0">
                    <option value="">请选择（金额为零可留空）</option><option v-for="item in history.categories" :key="item.id" :value="item.id">{{ item.code }} · {{ item.name }}</option>
                  </select></label>
                  <label v-if="kind === 'allocated'">分摊规则（可选，仅作依据）<select v-model="line.rule">
                    <option value="">仅记录估算来源</option><option v-for="item in history.rules" :key="item.id" :value="item.id">{{ item.code }} · {{ item.name }} · {{ item.department }}</option>
                  </select></label>
                </template>
                <label>估算来源或资料引用<input v-model="line.source" maxlength="160" required></label>
                <label>估算假设或零金额原因<textarea v-model="line.assumption" maxlength="300" rows="2" required></textarea></label>
                <button v-if="index > 0" type="button" class="button" @click="lines = lines.filter(item => item.key !== line.key)">移除{{ label }} {{ index + 1 }}</button>
              </fieldset>
              <button type="button" class="button forecast-add" :disabled="lines.length >= 30" @click="lines.push(newLine(kind, kind === 'labor' && canPrice ? 'scheduled_hours' : 'manual_amount'))">添加{{ label }}估算</button>
            </template>
            <button type="submit" class="button primary">{{ saving ? '正在记录…' : '保存新预测版本' }}</button>
          </fieldset>
          <p v-if="saveError" role="alert">{{ saveError }}</p>
          <p v-if="confirmation" role="status">{{ confirmation }}</p>
        </form>
      </details>
      <p v-else class="quiet">新预测需要已确认归属且未归档、未决算的项目。</p>
    </template>
  </div>
</template>
