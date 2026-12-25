<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { api } from '../erp-api'
import { apiError, badgeClass, fetchOptions } from '../delivery-utils'

const props = defineProps({ options: Object, account: Object })
const emit = defineEmits(['options'])
const options = computed(() => props.options || { isAdmin: false })
const rows = ref([])
const loading = ref(true)
const saving = ref(false)
const error = ref('')
const notice = ref('')
const activeKind = ref('requirement')
const selectedId = ref(null)
const formOpen = ref(false)
const form = reactive({ kind: 'requirement', name: '', description: '', stages: [] })
const kinds = [{ value: 'requirement', label: '需求管理' }, { value: 'project', label: '项目管理' }, { value: 'topic', label: '专题管理' }, { value: 'story', label: '故事管理' }]
const visible = computed(() => rows.value.filter(t => t.kind === activeKind.value))
const selected = computed(() => rows.value.find(t => t.id === selectedId.value) || visible.value.find(t => t.isDefault) || visible.value[0])
async function load() {
  loading.value = true; error.value = ''
  try { if (!props.options) emit('options', await fetchOptions()); rows.value = (await api('delivery/templates/')).templates }
  catch (failure) { error.value = apiError(failure) } finally { loading.value = false }
}
function switchKind(kind) { activeKind.value = kind; selectedId.value = null }
function openCreate() {
  Object.assign(form, { kind: activeKind.value, name: '', description: '', stages: [{ name: '', description: '', requireOutput: false }] })
  formOpen.value = true; error.value = ''; notice.value = ''
}
function addStage() { form.stages.push({ name: '', description: '', requireOutput: false }) }
function removeStage(index) { if (form.stages.length > 1) form.stages.splice(index, 1) }
async function createTemplate() {
  if (!form.name.trim() || form.stages.some(s => !s.name.trim())) { error.value = '请填写模板名称及每个节点名称。'; return }
  saving.value = true; error.value = ''
  try { const result = await api('delivery/templates/', { kind: form.kind, name: form.name, description: form.description, stages: form.stages })
    formOpen.value = false; notice.value = `流程模板草稿已创建（v${result.template.version}）。发布后可设为默认模板。`; activeKind.value = form.kind; await load(); selectedId.value = result.template.id }
  catch (failure) { error.value = apiError(failure) } finally { saving.value = false }
}
async function act(template, action) {
  saving.value = true; error.value = ''; notice.value = ''
  try { await api(`delivery/templates/${template.id}/`, { action, ...(action === 'publish' ? { isDefault: template.status === 'draft' && !rows.value.some(t => t.kind === template.kind && t.isDefault) } : {}) })
    notice.value = { publish: '流程模板已发布。', default: '已设为该类型的默认模板，新事项将使用此流程。', archive: '草稿已归档。' }[action] || '操作成功。'; await load(); selectedId.value = template.id }
  catch (failure) { error.value = apiError(failure) } finally { saving.value = false }
}
onMounted(load)
</script>

<template>
  <div class="pms-page">
    <div class="pms-page-heading"><div><h1 class="pms-title">流程模板</h1><p>按流程类型维护可发布版本，配置节点顺序、节点说明和节点成果要求，为需求、项目、专题和故事提供统一交付过程。</p></div>
      <div class="pms-heading-actions"><button type="button" class="pms-btn" :disabled="loading" @click="load">↻ 刷新</button><button v-if="options.isAdmin" type="button" class="pms-btn primary" @click="openCreate">＋ 新建模板</button></div></div>
    <div v-if="error" class="pms-alert error" role="alert">{{ error }}</div><div v-if="notice" class="pms-alert ok" role="status">{{ notice }}</div>
    <div v-if="!options.isAdmin" class="pms-alert info">流程模板为管理员配置项；当前账号可查看已发布版本。</div>
    <div class="pms-tabs-row pms-template-kinds" role="tablist"><button v-for="k in kinds" :key="k.value" type="button" role="tab" :aria-selected="activeKind === k.value" :class="{ active: activeKind === k.value }" @click="switchKind(k.value)">{{ k.label }}<span>{{ rows.filter(t => t.kind === k.value).length }}</span></button></div>
    <div v-if="loading && !rows.length" class="pms-loading">正在加载流程模板…</div>
    <div v-else class="pms-template-layout">
      <aside class="pms-card pms-template-list"><div class="pms-card-head"><div><h2>模板版本</h2><p>{{ kinds.find(k => k.value === activeKind)?.label }}流程</p></div></div>
        <div v-if="!visible.length" class="pms-empty small">该类型还没有流程模板。</div>
        <button v-for="t in visible" :key="t.id" type="button" class="pms-template-item" :class="{ active: selected?.id === t.id }" @click="selectedId = t.id">
          <span class="pms-template-item-top"><strong>{{ t.name }}</strong><span class="pms-badge" :class="`tone-${badgeClass(t.status)}`">{{ t.statusLabel }}</span></span>
          <small>v{{ t.version }} · {{ t.stageCount }} 个节点<span v-if="t.isDefault" class="pms-default-tag">默认</span></small>
        </button>
      </aside>
      <div class="pms-dashboard-main">
        <section v-if="selected" class="pms-card">
          <div class="pms-card-head"><div><h2>{{ selected.name }} <small>v{{ selected.version }}</small></h2><p>{{ selected.description || '暂无流程说明' }}</p></div>
            <div class="pms-inline-actions">
              <button v-if="options.isAdmin && selected.status === 'draft'" type="button" class="pms-btn small primary" :disabled="saving" @click="act(selected, 'publish')">发布模板</button>
              <button v-if="options.isAdmin && !selected.isDefault && selected.status !== 'archived'" type="button" class="pms-btn small" :disabled="saving" @click="act(selected, 'default')">设为默认</button>
              <button v-if="options.isAdmin && selected.status === 'draft'" type="button" class="pms-btn small ghost-danger" :disabled="saving" @click="act(selected, 'archive')">归档</button>
            </div>
          </div>
          <div class="pms-template-meta"><span>适用类型：<b>{{ selected.kindLabel }}</b></span><span>节点数量：<b>{{ selected.stageCount }}</b></span><span>状态：<b>{{ selected.statusLabel }}</b></span><span v-if="selected.isDefault">★ 当前默认模板</span></div>
          <div class="pms-template-flow"><template v-for="(stage, index) in selected.stages" :key="stage.id">
            <div class="pms-template-stage"><span class="pms-node-status">{{ index + 1 }}</span><div><strong>{{ stage.name }}</strong><p>{{ stage.description || '暂无节点说明' }}</p><small v-if="stage.requireOutput">需填写节点说明 / 成果</small></div></div>
            <span v-if="index < selected.stages.length - 1" class="pms-template-arrow" aria-hidden="true">→</span>
          </template></div>
          <p class="pms-muted">已发布模板不可直接修改节点，需创建新版本；新事项按启动时的模板版本生成流程节点，已发起事项不受后续默认模板变化影响。</p>
        </section>
        <section v-else class="pms-card pms-empty">请选择一个流程模板查看节点配置。</section>
      </div>
    </div>
    <div v-if="formOpen" class="pms-modal-backdrop" @click.self="formOpen = false"><section class="pms-modal" role="dialog" aria-modal="true">
      <div class="pms-card-head"><div><h2>新建流程模板</h2><p>保存为草稿并配置节点；发布后可设为默认模板。</p></div><button class="pms-modal-close" aria-label="关闭" @click="formOpen = false">×</button></div>
      <div class="pms-form-grid"><label class="pms-field"><span>适用类型</span><select v-model="form.kind" :disabled="saving"><option v-for="k in kinds" :key="k.value" :value="k.value">{{ k.label }}</option></select></label>
        <label class="pms-field"><span>模板名称 <i class="pms-required">*</i></span><input v-model="form.name" maxlength="80" :disabled="saving" placeholder="例如：专项需求流程"></label>
        <label class="pms-field full"><span>流程说明</span><textarea v-model="form.description" rows="2" :disabled="saving"></textarea></label>
      </div>
      <div class="pms-stage-editor"><div class="pms-card-head"><div><h3>流程节点</h3><p>按顺序配置节点；可标记需要说明或成果的节点。</p></div><button type="button" class="pms-btn small" @click="addStage">＋ 添加节点</button></div>
        <div v-for="(stage, index) in form.stages" :key="index" class="pms-stage-row"><span class="pms-node-status">{{ index + 1 }}</span><input v-model="stage.name" maxlength="80" placeholder="节点名称" :disabled="saving"><input v-model="stage.description" maxlength="300" placeholder="节点说明（选填）" :disabled="saving"><label class="pms-check-inline"><input type="checkbox" v-model="stage.requireOutput" :disabled="saving">需填写成果</label><button type="button" class="pms-link-button danger" :disabled="form.stages.length === 1" @click="removeStage(index)">移除</button></div></div>
      <div class="pms-form-actions"><button type="button" class="pms-btn primary" :disabled="saving" @click="createTemplate">{{ saving ? '保存中…' : '保存草稿' }}</button><button type="button" class="pms-btn" @click="formOpen = false">取消</button></div>
    </section></div>
  </div>
</template>
