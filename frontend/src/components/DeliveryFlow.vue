<script setup>
import { computed, reactive, ref, watch } from 'vue'
import { api } from '../erp-api'
import { apiError, badgeClass, fmtDate, fmtDateTime } from '../delivery-utils'

const props = defineProps({
  nodes: { type: Array, default: () => [] },
  tasks: { type: Array, default: () => [] },
  comments: { type: Array, default: () => [] },
  options: Object,
  targetType: String,
  targetId: Number,
})
const emit = defineEmits(['refresh'])
const selectedId = ref(null)
const saving = ref(false)
const error = ref('')
const notice = ref('')
const showTask = ref(false)
const returnOpen = ref(false)
const returnReason = ref('')
const commentBody = ref('')
const form = reactive({ ownerId: '', startDate: '', endDate: '', notes: '', deliverable: '' })
const taskForm = reactive({ title: '', ownerId: '', dueDate: '', priority: 'medium' })

const current = computed(() => props.nodes.find(node => node.status !== 'completed') || props.nodes[props.nodes.length - 1])
const selected = computed(() => props.nodes.find(node => node.id === selectedId.value) || current.value)
const selectedTasks = computed(() => props.tasks.filter(task => task.node?.id === selected.value?.id))
function fill() {
  const node = selected.value
  if (!node) return
  form.ownerId = node.owner?.id || ''
  form.startDate = node.startDate || ''
  form.endDate = node.endDate || ''
  form.notes = node.notes || ''
  form.deliverable = node.deliverable || ''
  error.value = ''
  notice.value = ''
  returnOpen.value = false
  showTask.value = false
  returnReason.value = ''
  commentBody.value = ''
}
watch(() => selected.value?.id, () => { selectedId.value = selected.value?.id ?? null; fill() }, { immediate: true })
watch(() => props.nodes, () => { fill(); if (!props.nodes.some(node => node.id === selectedId.value)) selectedId.value = current.value?.id ?? null }, { deep: true })
watch(() => props.options?.me?.id, id => { taskForm.ownerId = id || '' })

async function saveNode() {
  if (!selected.value) return
  saving.value = true; error.value = ''; notice.value = ''
  try {
    await api(`delivery/nodes/${selected.value.id}/update/`, { ownerId: form.ownerId || null, startDate: form.startDate || null,
      endDate: form.endDate || null, notes: form.notes, deliverable: form.deliverable })
    notice.value = '节点信息已保存。'
    emit('refresh')
  } catch (failure) { error.value = apiError(failure) } finally { saving.value = false }
}
async function completeNode() {
  if (!selected.value) return
  saving.value = true; error.value = ''; notice.value = ''
  try {
    await api(`delivery/nodes/${selected.value.id}/complete/`, { notes: form.notes, deliverable: form.deliverable })
    notice.value = '节点已完成，流程已推进。'
    emit('refresh')
  } catch (failure) { error.value = apiError(failure) } finally { saving.value = false }
}
async function returnNode() {
  if (!returnReason.value.trim()) { error.value = '请填写退回原因。'; return }
  saving.value = true; error.value = ''; notice.value = ''
  try {
    await api(`delivery/nodes/${selected.value.id}/return/`, { notes: returnReason.value })
    returnOpen.value = false
    notice.value = '节点已退回。'
    emit('refresh')
  } catch (failure) { error.value = apiError(failure) } finally { saving.value = false }
}
async function addTask() {
  if (!taskForm.title.trim()) { error.value = '请填写任务名称。'; return }
  saving.value = true; error.value = ''; notice.value = ''
  try {
    await api('delivery/tasks/', { title: taskForm.title, ownerId: taskForm.ownerId || null, dueDate: taskForm.dueDate || null,
      priority: taskForm.priority, targetType: props.targetType, targetId: props.targetId, nodeId: selected.value.id })
    taskForm.title = ''; taskForm.dueDate = ''; showTask.value = false
    notice.value = '节点任务已创建。'
    emit('refresh')
  } catch (failure) { error.value = apiError(failure) } finally { saving.value = false }
}
async function toggleTask(task) {
  error.value = ''
  try {
    await api(`delivery/tasks/${task.id}/`, { status: task.status === 'done' ? 'todo' : 'done' })
    emit('refresh')
  } catch (failure) { error.value = apiError(failure) }
}
async function addComment() {
  if (!commentBody.value.trim()) { error.value = '请填写评论内容。'; return }
  saving.value = true; error.value = ''; notice.value = ''
  try {
    await api('delivery/comments/', { targetType: props.targetType, targetId: props.targetId, body: commentBody.value })
    commentBody.value = ''
    notice.value = '评论已发表。'
    emit('refresh')
  } catch (failure) { error.value = apiError(failure) } finally { saving.value = false }
}
</script>

<template>
  <section class="pms-card pms-flow-card">
    <div class="pms-card-head">
      <div><h2>事项流程</h2><p>流程节点按顺序推进，节点完成后才能进入下一节点。</p></div>
      <span class="pms-soft-count">{{ nodes.length }} 个节点</span>
    </div>
    <div class="pms-flow-strip" role="list" aria-label="流程节点">
      <button v-for="node in nodes" :key="node.id" type="button" role="listitem"
        class="pms-flow-node" :class="[`is-${node.status}`, { 'is-selected': selected?.id === node.id }]"
        :aria-pressed="selected?.id === node.id" @click="selectedId = node.id">
        <span class="pms-node-status" aria-hidden="true">{{ node.status === 'completed' ? '✓' : node.status === 'returned' ? '!' : node.position }}</span>
        <span class="pms-flow-node-body">
          <strong>{{ node.name }}</strong>
          <span>节点负责人 {{ node.owner?.name || '未设置' }}</span>
          <span>节点排期 {{ node.endDate ? `${fmtDate(node.startDate)} → ${fmtDate(node.endDate)}` : '未设置' }}</span>
        </span>
      </button>
    </div>
    <p class="pms-scroll-hint">可横向滚动查看全部节点</p>

    <div v-if="selected" class="pms-node-workspace">
      <div class="pms-node-title-row">
        <div>
          <span class="pms-dot" :class="`tone-${badgeClass(selected.status)}`"></span>
          <h2>{{ selected.name }}</h2>
          <span class="pms-badge" :class="`tone-${badgeClass(selected.status)}`">{{ selected.statusLabel }}</span>
        </div>
        <button type="button" class="pms-btn primary" :disabled="saving || selected.status === 'completed'" @click="completeNode">
          {{ saving ? '处理中…' : '完成节点' }}
        </button>
      </div>
      <p class="pms-node-desc">{{ selected.description || '请填写本节点的执行情况与产出。' }}</p>
      <div v-if="error" class="pms-alert error" role="alert">{{ error }}</div>
      <div v-if="notice" class="pms-alert ok" role="status">{{ notice }}</div>
      <div class="pms-node-meta">
        <label class="pms-field"><span>节点负责人</span>
          <select v-model="form.ownerId" :disabled="saving"><option value="">未设置</option>
            <option v-for="person in options?.persons || []" :key="person.id" :value="person.id">{{ person.name }}（{{ person.username }}）</option>
          </select>
        </label>
        <label class="pms-field"><span>开始日期</span><input type="date" v-model="form.startDate" :disabled="saving"></label>
        <label class="pms-field"><span>截止日期</span><input type="date" v-model="form.endDate" :disabled="saving"></label>
      </div>
      <div class="pms-evidence-panel">
        <label class="pms-field full"><span>节点说明 / 成果 <i v-if="selected.requireOutput" class="pms-required">*</i></span>
          <textarea rows="3" v-model="form.notes" :disabled="saving" placeholder="记录结论、交付内容或待办说明…"></textarea>
        </label>
        <label class="pms-field full"><span>产出链接</span>
          <input type="text" v-model="form.deliverable" maxlength="500" :disabled="saving" placeholder="https://…（选填）">
        </label>
        <div class="pms-form-actions">
          <button type="button" class="pms-btn" :disabled="saving" @click="saveNode">保存节点信息</button>
          <button v-if="selected.status !== 'pending' && selected.status !== 'completed'" type="button" class="pms-btn ghost-danger" :disabled="saving" @click="returnOpen = !returnOpen">退回节点</button>
          <span v-if="selected.completedAt" class="pms-muted">完成于 {{ fmtDateTime(selected.completedAt) }} · {{ selected.completedBy?.name || '—' }}</span>
        </div>
        <div v-if="returnOpen" class="pms-inline-form danger">
          <input v-model="returnReason" placeholder="请填写退回原因与期望补齐的内容" :disabled="saving">
          <button type="button" class="pms-btn ghost-danger" :disabled="saving" @click="returnNode">确认退回</button>
        </div>
      </div>
    </div>
  </section>

  <div class="pms-detail-grid">
    <section class="pms-card">
      <div class="pms-card-head"><div><h2>节点任务</h2><p>挂在当前流程节点上的执行任务。</p></div>
        <button type="button" class="pms-btn small" @click="showTask = !showTask">{{ showTask ? '取消' : '＋ 添加任务' }}</button>
      </div>
      <div v-if="showTask" class="pms-inline-create">
        <input v-model="taskForm.title" maxlength="200" placeholder="任务名称" :disabled="saving">
        <select v-model="taskForm.ownerId" :disabled="saving"><option value="">未指定负责人</option>
          <option v-for="p in options?.persons || []" :key="p.id" :value="p.id">{{ p.name }}</option></select>
        <input v-model="taskForm.dueDate" type="date" :disabled="saving">
        <select v-model="taskForm.priority" :disabled="saving"><option value="low">低优先级</option><option value="medium">中优先级</option><option value="high">高优先级</option><option value="urgent">紧急</option></select>
        <button type="button" class="pms-btn primary" :disabled="saving" @click="addTask">保存任务</button>
      </div>
      <div v-if="!selectedTasks.length" class="pms-empty small">当前节点暂无任务，点击「添加任务」拆解执行步骤。</div>
      <ul v-else class="pms-task-list">
        <li v-for="task in selectedTasks" :key="task.id" :class="{ done: task.status === 'done' }">
          <button type="button" class="pms-task-check" :aria-label="task.status === 'done' ? '标记为待办' : '标记为已完成'" @click="toggleTask(task)">{{ task.status === 'done' ? '✓' : '' }}</button>
          <div class="pms-task-main"><strong>{{ task.title }}</strong><span>{{ task.owner?.name || '未分配' }} · {{ task.dueDate ? `截止 ${fmtDate(task.dueDate)}` : '未设截止日' }}</span></div>
          <span class="pms-badge" :class="`tone-${badgeClass(task.status === 'done' ? 'done' : task.priority === 'urgent' || task.overdue ? 'overdue' : 'medium')}`">{{ task.overdue ? '已逾期' : task.statusLabel }}</span>
        </li>
      </ul>
    </section>

    <section class="pms-card">
      <div class="pms-card-head"><div><h2>协作评论</h2><p>讨论、评审意见和 @成员 通知都保留在这里。</p></div><span class="pms-soft-count">{{ comments.length }} 条</span></div>
      <div v-if="!comments.length" class="pms-empty small">还没有评论，写下第一条评审意见吧。</div>
      <ul v-else class="pms-comment-list">
        <li v-for="comment in comments" :key="comment.id">
          <span class="pms-avatar">{{ (comment.author?.name || '?').slice(0, 1) }}</span>
          <div><strong>{{ comment.author?.name }}</strong><small>{{ fmtDateTime(comment.createdAt) }}</small><p>{{ comment.body }}</p></div>
        </li>
      </ul>
      <div class="pms-comment-box">
        <textarea rows="2" v-model="commentBody" maxlength="3000" :disabled="saving" placeholder="写下评论，输入 @用户名 可通知相关同事（Ctrl+Enter 发送）" @keydown.ctrl.enter.prevent="addComment"></textarea>
        <button type="button" class="pms-btn primary small" :disabled="saving" @click="addComment">发表评论</button>
      </div>
    </section>
  </div>
</template>
