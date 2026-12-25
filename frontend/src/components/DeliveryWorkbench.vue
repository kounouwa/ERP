<script setup>
import { computed, onMounted, ref } from 'vue'
import { api } from '../erp-api'
import { actionLabels, apiError, badgeClass, fmtDate, fmtDateTime } from '../delivery-utils'

defineProps({ account: Object, active: Boolean })
const data = ref(null)
const loading = ref(true)
const error = ref('')
const filter = ref('all')
const showNotifications = ref(false)
const taskSaving = ref(null)
const tabs = computed(() => [
  { key: 'all', label: '全部', count: data.value?.actionItems?.length || 0 },
  { key: 'overdue', label: '逾期事项', count: data.value?.actionItems?.filter(i => i.urgency === 'overdue').length || 0 },
  { key: 'today', label: '今日到期', count: data.value?.actionItems?.filter(i => i.urgency === 'today').length || 0 },
  { key: 'issues', label: '项目问题', count: data.value?.actionItems?.filter(i => i.urgency === 'blocked').length || 0 },
  { key: 'soon', label: '近期到期', count: data.value?.actionItems?.filter(i => i.urgency === 'soon').length || 0 },
])
const filteredActions = computed(() => {
  const rows = data.value?.actionItems || []
  if (filter.value === 'all') return rows
  if (filter.value === 'issues') return rows.filter(row => row.urgency === 'blocked')
  return rows.filter(row => row.urgency === filter.value)
})
const urgencyLabel = { overdue: '已逾期', today: '今日到期', blocked: '项目问题', soon: '即将到期' }
async function load() {
  loading.value = true; error.value = ''
  try { data.value = await api('delivery/overview/') } catch (failure) { error.value = apiError(failure) } finally { loading.value = false }
}
async function completeTask(task) {
  taskSaving.value = task.id
  try { await api(`delivery/tasks/${task.id}/`, { status: 'done' }); await load() } catch (failure) { error.value = apiError(failure) } finally { taskSaving.value = null }
}
async function markRead() {
  try { await api('delivery/notifications/', { id: 'all' }); await load() } catch (failure) { error.value = apiError(failure) }
}
onMounted(load)
</script>

<template>
  <div class="pms-page">
    <div class="pms-page-heading">
      <div><h1 class="pms-title">我的工作台</h1><p>集中查看我负责和参与的项目、任务与近期动态。</p></div>
      <div class="pms-heading-actions">
        <button type="button" class="pms-btn" @click="showNotifications = !showNotifications">通知<span v-if="data?.unread" class="pms-count-dot">{{ data.unread }}</span></button>
        <button type="button" class="pms-btn" :disabled="loading" @click="load">↻ 刷新</button>
        <a class="pms-btn primary" href="/requirements/">＋ 新建需求</a>
      </div>
    </div>
    <div v-if="error" class="pms-alert error" role="alert">{{ error }}</div>
    <div v-if="showNotifications" class="pms-card pms-notification-panel">
      <div class="pms-card-head"><div><h2>我的通知</h2><p>任务指派、流程推进、评论提及都会出现在这里。</p></div>
        <button v-if="data?.unread" type="button" class="pms-btn small" @click="markRead">全部标为已读</button></div>
      <div v-if="!data?.notifications?.length" class="pms-empty small">暂时没有通知。</div>
      <ul v-else class="pms-notification-list">
        <li v-for="note in data.notifications" :key="note.id" :class="{ unread: !note.read }">
          <span class="pms-badge" :class="`tone-${badgeClass(note.kind === 'task' ? 'blue' : 'violet')}`">{{ note.kindLabel }}</span>
          <a :href="note.link || '/'">{{ note.message }}</a><small>{{ fmtDateTime(note.createdAt) }}</small>
        </li>
      </ul>
    </div>
    <div v-if="loading && !data" class="pms-loading">正在加载工作台…</div>
    <template v-else-if="data">
      <h2 class="pms-section-title">工作概览</h2>
      <p class="pms-section-sub">用一眼可读的摘要掌握今天的工作重点。</p>
      <div class="pms-stat-grid five">
        <div v-for="card in data.cards" :key="card.key" class="pms-stat-card">
          <span class="pms-stat-icon" :class="`tone-${card.tone}`" aria-hidden="true">{{ { todo: '◷', doing: '◔', soon: '▣', projects: '♙', overdue: '!' }[card.key] }}</span>
          <div><span class="pms-stat-label">{{ card.label }}</span><strong>{{ card.value }}</strong><small>{{ card.hint }}</small></div>
        </div>
      </div>
      <div class="pms-dashboard-grid">
        <div class="pms-dashboard-main">
          <section class="pms-card">
            <div class="pms-card-head"><div><h2>项目行动中心</h2><p>优先处理逾期任务、今日到期事项和当前项目问题。</p></div></div>
            <div class="pms-tabs-row" role="tablist" aria-label="行动事项筛选">
              <button v-for="tab in tabs" :key="tab.key" type="button" role="tab" :aria-selected="filter === tab.key"
                :class="{ active: filter === tab.key }" @click="filter = tab.key">{{ tab.label }}<span v-if="tab.count">{{ tab.count }}</span></button>
            </div>
            <div v-if="!filteredActions.length" class="pms-empty">当前没有需要优先处理的行动事项。</div>
            <ul v-else class="pms-action-list">
              <li v-for="item in filteredActions" :key="item.id">
                <span class="pms-action-icon" :class="item.urgency">▣</span>
                <div class="pms-action-main"><span class="pms-action-kicker">{{ urgencyLabel[item.urgency] }} · {{ item.kindLabel }}</span>
                  <strong>{{ item.title }}</strong><span>{{ item.context }}<template v-if="item.dueDate"> · 截止 {{ fmtDate(item.dueDate) }}</template></span></div>
                <a :href="item.href">去处理 →</a>
              </li>
            </ul>
          </section>
          <div class="pms-two-col">
            <section class="pms-card">
              <div class="pms-card-head"><div><h2>我的任务</h2><p>按任务状态和截止时间排列。</p></div><span class="pms-soft-count">{{ data.myTasks.length }} 条</span></div>
              <div v-if="!data.myTasks.length" class="pms-empty small">还没有任务。可以在需求、故事或项目节点中拆解任务。</div>
              <ul v-else class="pms-mytask-list">
                <li v-for="task in data.myTasks" :key="task.id">
                  <div class="pms-mytask-main"><strong>{{ task.title }}</strong><span>{{ task.target?.title || task.iteration?.name || '独立任务' }}<template v-if="task.node"> · {{ task.node.name }}</template></span></div>
                  <div class="pms-mytask-tags"><span class="pms-badge" :class="`tone-${badgeClass(task.status)}`">{{ task.statusLabel }}</span><span class="pms-badge" :class="`tone-${badgeClass(task.priority)}`">{{ task.priorityLabel }}</span></div>
                  <span class="pms-date" :class="{ overdue: task.overdue }">{{ fmtDate(task.dueDate) }}</span>
                  <button v-if="task.status !== 'done'" type="button" class="pms-btn tiny" :disabled="taskSaving === task.id" @click="completeTask(task)">完成</button>
                  <a v-if="task.target" class="pms-link" :href="task.target.href">查看</a>
                </li>
              </ul>
            </section>
            <section class="pms-card">
              <div class="pms-card-head"><div><h2>项目进展</h2><p>我负责或参与的项目当前进度。</p></div><span class="pms-soft-count">{{ data.cards.find(c => c.key === 'projects')?.value || 0 }} 个</span></div>
              <div v-if="!data.projects.length" class="pms-empty small">当前账号没有可见的交付项目。</div>
              <ul v-else class="pms-progress-list">
                <li v-for="project in data.projects" :key="project.id">
                  <div class="pms-progress-head"><a :href="`/projects/?view=portfolio&open=${project.id}`">{{ project.title }}</a>
                    <span class="pms-badge" :class="`tone-${badgeClass(project.health)}`">{{ project.healthLabel }}</span></div>
                  <small>{{ project.businessLine || project.department || '—' }} · 项目经理 {{ project.lead?.name || '—' }}</small>
                  <div class="pms-progress-line"><span :style="{ width: project.progress.percent + '%' }"></span></div>
                  <span class="pms-progress-caption">{{ project.progress.currentNode?.name || '—' }} · {{ project.progress.percent }}%</span>
                </li>
              </ul>
            </section>
          </div>
        </div>
        <aside class="pms-dashboard-side">
          <section class="pms-card">
            <div class="pms-card-head"><div><h2>最近动态</h2><p>研发交付协作记录。</p></div></div>
            <div v-if="!data.recentActivity.length" class="pms-empty small">还没有协作动态。</div>
            <ul v-else class="pms-activity-list compact">
              <li v-for="item in data.recentActivity.slice(0, 8)" :key="item.id">
                <span class="pms-activity-dot"></span><div><strong>{{ actionLabels[item.action] || item.action }}</strong><p>{{ item.summary }}</p><small>{{ item.actor?.name || '系统' }} · {{ fmtDateTime(item.createdAt) }}</small></div>
              </li>
            </ul>
          </section>
          <section class="pms-card pms-tip-card">
            <h2>快速开始</h2>
            <div class="pms-quick-links"><a href="/projects/?view=portfolio">企业项目看板 →</a><a href="/requirements/">需求管理 →</a><a href="/stories/">故事管理 →</a><a href="/iterations/">迭代计划 →</a><a href="/system-versions/">系统版本管理 →</a></div>
          </section>
        </aside>
      </div>
    </template>
  </div>
</template>
