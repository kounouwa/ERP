<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { api } from '../erp-api'
import { apiError, badgeClass, fetchOptions, fmtDate, fmtDateTime } from '../delivery-utils'

const props = defineProps({ options: Object, account: Object })
const emit = defineEmits(['options'])
const options = computed(() => props.options || { persons: [] })
const rows = ref([])
const loading = ref(true)
const saving = ref(false)
const error = ref('')
const notice = ref('')
const systemOpen = ref(false)
const versionOpen = ref(false)
const systemForm = reactive({ id: null, name: '', description: '', ownerId: '' })
const versionForm = reactive({ systemId: null, id: null, name: '', status: 'planned', releaseDate: '', changeLog: '' })
const stats = computed(() => {
  const versions = rows.value.flatMap(s => s.versions)
  return { systems: rows.value.length, versions: versions.length, released: versions.filter(v => v.status === 'released').length,
    developing: versions.filter(v => v.status === 'developing').length }
})
async function load() {
  loading.value = true; error.value = ''
  try { if (!props.options) emit('options', await fetchOptions()); rows.value = (await api('delivery/systems/')).systems }
  catch (failure) { error.value = apiError(failure) } finally { loading.value = false }
}
function openSystem(row) {
  Object.assign(systemForm, { id: row?.id || null, name: row?.name || '', description: row?.description || '', ownerId: row?.owner?.id || options.value.me?.id || '' })
  systemOpen.value = true; error.value = ''; notice.value = ''
}
async function saveSystem() {
  if (!systemForm.name.trim()) { error.value = '请填写系统名称。'; return }
  saving.value = true; error.value = ''
  try {
    const payload = { name: systemForm.name, description: systemForm.description, ownerId: systemForm.ownerId || null }
    if (systemForm.id) await api(`delivery/systems/${systemForm.id}/`, payload); else await api('delivery/systems/', payload)
    systemOpen.value = false; notice.value = systemForm.id ? '系统信息已更新。' : '业务系统已创建。'; await load()
  } catch (failure) { error.value = apiError(failure) } finally { saving.value = false }
}
function openVersion(system, version) {
  Object.assign(versionForm, { systemId: system.id, id: version?.id || null, name: version?.name || '', status: version?.status || 'planned',
    releaseDate: version?.releaseDate || '', changeLog: version?.changeLog || '' })
  versionOpen.value = true; error.value = ''; notice.value = ''
}
async function saveVersion() {
  if (!versionForm.name.trim()) { error.value = '请填写版本号。'; return }
  saving.value = true; error.value = ''
  try {
    const payload = { name: versionForm.name, status: versionForm.status, releaseDate: versionForm.releaseDate || null, changeLog: versionForm.changeLog }
    if (versionForm.id) await api(`delivery/versions/${versionForm.id}/`, payload)
    else await api(`delivery/systems/${versionForm.systemId}/versions/`, payload)
    versionOpen.value = false; notice.value = versionForm.id ? '版本信息已更新。' : '系统版本已创建。'; await load()
  } catch (failure) { error.value = apiError(failure) } finally { saving.value = false }
}
async function deleteVersion(version) {
  if (!window.confirm(`确定删除版本 ${version.name}？关联迭代会保留并清除版本关联。`)) return
  error.value = ''
  try { await api(`delivery/versions/${version.id}/`, { action: 'delete' }); notice.value = '版本已删除。'; await load() }
  catch (failure) { error.value = apiError(failure) }
}
onMounted(load)
</script>

<template>
  <div class="pms-page">
    <div class="pms-page-heading"><div><h1 class="pms-title">系统版本管理</h1><p>维护业务系统、版本、发布日期、状态和变更记录；迭代通过目标版本关联到系统。</p></div>
      <div class="pms-heading-actions"><button type="button" class="pms-btn" :disabled="loading" @click="load">↻ 刷新</button><button type="button" class="pms-btn primary" @click="openSystem(null)">＋ 新建系统</button></div></div>
    <div v-if="error" class="pms-alert error" role="alert">{{ error }}</div><div v-if="notice" class="pms-alert ok" role="status">{{ notice }}</div>
    <div class="pms-stat-grid four">
      <div class="pms-stat-card"><span class="pms-stat-icon tone-blue">▦</span><div><span class="pms-stat-label">业务系统</span><strong>{{ stats.systems }}</strong><small>纳入版本管理的系统</small></div></div>
      <div class="pms-stat-card"><span class="pms-stat-icon tone-violet">◈</span><div><span class="pms-stat-label">版本总数</span><strong>{{ stats.versions }}</strong><small>计划中、开发中、已发布和已归档</small></div></div>
      <div class="pms-stat-card"><span class="pms-stat-icon tone-amber">◔</span><div><span class="pms-stat-label">开发中</span><strong>{{ stats.developing }}</strong><small>正在开发的版本</small></div></div>
      <div class="pms-stat-card"><span class="pms-stat-icon tone-green">✓</span><div><span class="pms-stat-label">已发布</span><strong>{{ stats.released }}</strong><small>正式发布的版本</small></div></div>
    </div>
    <div v-if="loading && !rows.length" class="pms-loading">正在加载系统版本…</div>
    <div v-else-if="!rows.length" class="pms-card pms-empty"><strong>还没有业务系统</strong><p>点击「新建系统」登记系统，再为它维护版本记录。</p></div>
    <div v-else class="pms-system-grid">
      <section v-for="system in rows" :key="system.id" class="pms-card pms-system-card">
        <div class="pms-card-head"><div><h2>{{ system.name }}</h2><p>{{ system.description || '暂无系统说明' }}</p></div>
          <div class="pms-inline-actions"><button type="button" class="pms-btn tiny" @click="openSystem(system)">编辑系统</button><button type="button" class="pms-btn tiny primary" @click="openVersion(system, null)">＋ 新增版本</button></div></div>
        <div class="pms-system-meta"><span>负责人：{{ system.owner?.name || '未指定' }}</span><span>关联需求 {{ system.requirementCount }}</span><span>关联故事 {{ system.storyCount }}</span></div>
        <div v-if="!system.versions.length" class="pms-empty small">该系统还没有版本记录。</div>
        <div v-else class="pms-table-scroll table-responsive"><table class="pms-table compact"><thead><tr><th>版本号</th><th>状态</th><th>发布日期</th><th>关联迭代</th><th>变更说明</th><th>操作</th></tr></thead>
          <tbody><tr v-for="version in system.versions" :key="version.id">
            <td class="cell-primary" data-label="版本号"><strong>{{ version.name }}</strong></td><td data-label="状态"><span class="pms-badge" :class="`tone-${badgeClass(version.status)}`">{{ version.statusLabel }}</span></td>
            <td data-label="发布日期">{{ fmtDate(version.releaseDate) }}</td>
            <td data-label="关联迭代"><span v-if="version.iterations.length" class="pms-version-iters"><a v-for="it in version.iterations" :key="it.id" :href="`/iterations/?open=${it.id}`">{{ it.name }}</a></span><span v-else class="pms-muted">—</span></td>
            <td data-label="变更说明"><small class="pms-change-log">{{ version.changeLog || '—' }}</small></td>
            <td data-label="操作"><div class="pms-inline-actions"><button type="button" class="pms-link-button" @click="openVersion(system, version)">编辑</button><button type="button" class="pms-link-button danger" @click="deleteVersion(version)">删除</button></div></td>
          </tr></tbody></table></div>
      </section>
    </div>
    <div v-if="systemOpen" class="pms-modal-backdrop" @click.self="systemOpen = false"><section class="pms-modal small" role="dialog" aria-modal="true">
      <div class="pms-card-head"><div><h2>{{ systemForm.id ? '编辑业务系统' : '新建业务系统' }}</h2><p>登记系统名称、说明和负责人。</p></div><button class="pms-modal-close" aria-label="关闭" @click="systemOpen = false">×</button></div>
      <div class="pms-form-grid"><label class="pms-field full"><span>系统名称 <i class="pms-required">*</i></span><input v-model="systemForm.name" maxlength="120" :disabled="saving" placeholder="例如：企业协作平台"></label>
        <label class="pms-field full"><span>系统说明</span><textarea v-model="systemForm.description" rows="3" :disabled="saving"></textarea></label>
        <label class="pms-field full"><span>系统负责人</span><select v-model="systemForm.ownerId" :disabled="saving"><option value="">未指定</option><option v-for="p in options.persons" :key="p.id" :value="p.id">{{ p.name }}（{{ p.roleLabel }}）</option></select></label></div>
      <div class="pms-form-actions"><button class="pms-btn primary" type="button" :disabled="saving" @click="saveSystem">{{ saving ? '保存中…' : '保存系统' }}</button><button class="pms-btn" type="button" @click="systemOpen = false">取消</button></div>
    </section></div>
    <div v-if="versionOpen" class="pms-modal-backdrop" @click.self="versionOpen = false"><section class="pms-modal small" role="dialog" aria-modal="true">
      <div class="pms-card-head"><div><h2>{{ versionForm.id ? '编辑版本' : '新增版本' }}</h2><p>维护版本号、状态、发布日期及变更记录。</p></div><button class="pms-modal-close" aria-label="关闭" @click="versionOpen = false">×</button></div>
      <div class="pms-form-grid"><label class="pms-field"><span>版本号 <i class="pms-required">*</i></span><input v-model="versionForm.name" maxlength="64" :disabled="saving" placeholder="例如：v1.0"></label>
        <label class="pms-field"><span>版本状态</span><select v-model="versionForm.status" :disabled="saving"><option value="planned">计划中</option><option value="developing">开发中</option><option value="released">已发布</option><option value="archived">已归档</option></select></label>
        <label class="pms-field"><span>发布日期</span><input type="date" v-model="versionForm.releaseDate" :disabled="saving"></label>
        <label class="pms-field full"><span>版本变更说明</span><textarea v-model="versionForm.changeLog" rows="4" :disabled="saving" placeholder="记录本版本的新增能力、修复与注意事项…"></textarea></label></div>
      <div class="pms-form-actions"><button class="pms-btn primary" type="button" :disabled="saving" @click="saveVersion">{{ saving ? '保存中…' : '保存版本' }}</button><button class="pms-btn" type="button" @click="versionOpen = false">取消</button></div>
    </section></div>
  </div>
</template>
