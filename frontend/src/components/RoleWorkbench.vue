<script setup>
import { computed, ref, watch } from 'vue'
import { api } from '../erp-api'
import MemberHomePanels from './MemberHomePanels.vue'
import ResourceHomePanels from './ResourceHomePanels.vue'

const props = defineProps({ account: Object, data: Object, active: Boolean, refresh: Number })
const summary = ref(null)
const loading = ref(false)
const error = ref('')
const monthlyTaskCount = ref(null)
const role = computed(() => props.account?.role || '')
const roleLabel = computed(() => ({
  member: '项目成员', lead: '项目负责人', resource: '资源/部门负责人',
  finance: '财务', management: '管理层', admin: '系统管理员',
}[role.value] || role.value))
const todayText = computed(() => new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai' }).format(new Date()))
const budgetReviewCount = computed(() => (props.data?.budgets || [])
  .filter(row => row.canReview && !row.withdrawn).length)
const hours = minutes => (Number(minutes || 0) / 60).toFixed(2)
const count = key => Number(summary.value?.counts?.[key] || 0)

async function load() {
  if (!props.active) return
  loading.value = true
  error.value = ''
  try {
    summary.value = await api('workbench/')
  } catch (failure) {
    error.value = failure.message
  } finally {
    loading.value = false
  }
  if (props.account?.menus?.includes('monthly')) {
    try {
      const result = await api('monthly/tasks/?month=' + (summary.value?.month || todayText.value.slice(0, 7)))
      monthlyTaskCount.value = result.tasks.length
    } catch {
      monthlyTaskCount.value = null
    }
  } else {
    monthlyTaskCount.value = null
  }
}

watch(() => [props.active, props.refresh, props.account?.role], () => { void load() }, { immediate: true })

const cards = computed(() => {
  if (!summary.value) return []
  const daily = summary.value.daily || {}
  const todayCard = {
    label: '今日工时', value: hours(daily.usedMinutes), unit: '小时',
    note: `剩余 ${hours(daily.remainingMinutes)} 小时 · 每日上限 ${hours(daily.limitMinutes)} 小时`,
    href: '/timesheets/', tone: daily.remainingMinutes === 0 ? 'warn' : '',
  }
  const reviewCard = (pendingProjectReviews, pendingResourceReviews) => ({
    label: '待我审核', value: pendingProjectReviews + pendingResourceReviews, unit: '条',
    note: pendingProjectReviews && pendingResourceReviews
      ? `项目线 ${pendingProjectReviews} · 部门线 ${pendingResourceReviews}`
      : pendingProjectReviews ? '项目线审核' : pendingResourceReviews ? '部门线复核' : '当前无待审核',
    href: '/timesheets/?queue=review', tone: pendingProjectReviews + pendingResourceReviews ? 'primary' : '',
  })
  if (role.value === 'member') return [
    todayCard,
    { label: '被退回待重提', value: count('returnedEntries'), unit: '条', note: '修改后可重新提交',
      href: '/timesheets/?queue=returned', tone: count('returnedEntries') ? 'warn' : '' },
    { label: '本人未入账', value: count('myOpenEntries'), unit: '条', note: '含待审核、待入账和退回',
      href: '/timesheets/' },
    { label: '本月已填工时', value: summary.value.counts.myMonthHours, unit: '小时', note: '本月内全部本人记录',
      href: '/timesheets/' },
  ]
  if (role.value === 'lead') return [
    reviewCard(count('pendingProjectReviews'), count('pendingResourceReviews')),
    { label: '被退回待重提', value: count('returnedEntries'), unit: '条', note: '修改后可重新提交',
      href: '/timesheets/?queue=returned', tone: count('returnedEntries') ? 'warn' : '' },
    { label: '月度待办', value: monthlyTaskCount.value ?? '—', unit: monthlyTaskCount.value == null ? '' : '项',
      note: '预算、月结与预警', href: '/monthly/', tone: monthlyTaskCount.value ? 'primary' : '' },
    { label: '成本预测（EAC）', value: '填写 / 查看', note: '剩余估算、预测与实际偏差',
      href: '#completion-forecast' },
    { label: '授权项目', value: count('assignedProjects'), unit: '个', note: '可查看的项目范围', href: '/projects/' },
  ]
  if (role.value === 'resource') return [
    { label: '项目线待审', value: count('pendingProjectReviews'), unit: '条', note: '我负责的有效项目',
      href: '/timesheets/?queue=review', tone: count('pendingProjectReviews') ? 'primary' : '' },
    { label: '部门线待复核', value: count('pendingResourceReviews'), unit: '条', note: '跨部门发生的投入',
      href: '/timesheets/?queue=review', tone: count('pendingResourceReviews') ? 'primary' : '' },
    todayCard,
    { label: '组织与项目资料', value: '查看', note: '部门、成员、阶段与费率',
      href: '/organization/' },
  ]
  if (role.value === 'finance') return [
    { label: '待入账', value: count('toPost'), unit: '条', note: '已满足审批与归属条件',
      href: '/timesheets/?queue=post', tone: count('toPost') ? 'primary' : '' },
    { label: '预算待审核', value: budgetReviewCount.value, unit: '份', note: '可冻结或退回的预算版本',
      href: '/budgets/', tone: budgetReviewCount.value ? 'warn' : '' },
    { label: '预测待复核', value: count('pendingForecastReviews'), unit: '版', note: '负责人提交的 EAC 草稿',
      href: '#completion-forecast', tone: count('pendingForecastReviews') ? 'primary' : '' },
    { label: '月度待办', value: monthlyTaskCount.value ?? '—', unit: monthlyTaskCount.value == null ? '' : '项',
      note: '预算、月结与预警', href: '/monthly/', tone: monthlyTaskCount.value ? 'primary' : '' },
    { label: '待分摊批次', value: count('pendingAllocations'), unit: '批', note: '需要核对或重试的间接成本',
      href: '/costs/', tone: count('pendingAllocations') ? 'warn' : '' },
  ]
  if (role.value === 'management') return [
    { label: '预警与沟通待办', value: monthlyTaskCount.value ?? '—', unit: monthlyTaskCount.value == null ? '' : '项',
      note: '毛利预警和管理层待确认', href: '/monthly/', tone: monthlyTaskCount.value ? 'primary' : '' },
    { label: '经营报表', value: '查看', note: '公司、项目、预算与决算口径', href: '/reports/' },
  ]
  return [
    { label: '待入账', value: count('toPost'), unit: '条', note: '已满足审批与归属条件',
      href: '/timesheets/?queue=post', tone: count('toPost') ? 'primary' : '' },
    { label: '待审核投入', value: count('pendingProjectReviews') + count('pendingResourceReviews'), unit: '条',
      note: '管理员代处理队列', href: '/timesheets/?queue=review' },
    { label: '预测待复核', value: count('pendingForecastReviews'), unit: '版', note: '负责人提交的 EAC 草稿',
      href: '#completion-forecast', tone: count('pendingForecastReviews') ? 'primary' : '' },
    { label: '待分摊批次', value: count('pendingAllocations'), unit: '批', note: '需要核对或重试的间接成本',
      href: '/costs/' },
    { label: '系统管理', value: '查看', note: '参数、权限、修复与统一审计', href: '/system/' },
  ]
})

const mobileTasks = computed(() => {
  const tasks = [...(summary.value?.tasks || [])]
  if (monthlyTaskCount.value) {
    tasks.push({ id: 'monthly', kind: 'monthly', kindLabel: '月度待办', tone: 'warn',
      title: `月度待办 ${monthlyTaskCount.value} 项`, note: '预算、月结与预警', href: '/monthly/' })
  }
  if (budgetReviewCount.value) {
    tasks.push({ id: 'budget-review', kind: 'budget', kindLabel: '预算待审核', tone: 'warn',
      title: `预算待审核 ${budgetReviewCount.value} 份`, note: '可冻结或退回的预算版本', href: '/budgets/' })
  }
  return tasks.slice(0, 6)
})
</script>

<template>
  <section v-if="summary || loading || error" class="surface mobile-task-view" aria-labelledby="mobile-task-title">
    <div class="mobile-task-head">
      <div><h2 id="mobile-task-title">我的任务</h2><p>移动端首屏优先展示当前需要处理的事项。</p></div>
      <span class="quiet">{{ todayText }}</span>
    </div>
    <p v-if="error" class="role-error" role="alert">{{ error }} <button type="button" class="text-button" @click="load">重试</button></p>
    <p v-else-if="loading && !summary" role="status">正在读取任务…</p>
    <template v-else-if="summary">
      <ol v-if="mobileTasks.length" class="mobile-task-list">
        <li v-for="task in mobileTasks" :key="task.kind + ':' + task.id" class="mobile-task-item" :class="task.tone === 'warn' ? 'is-warn' : ''">
          <a :href="task.href"><span class="mobile-task-kind">{{ task.kindLabel }}</span><strong>{{ task.title }}</strong><small>{{ task.note }}</small></a>
        </li>
      </ol>
      <p v-else class="mobile-task-empty">当前没有待处理的优先任务，可以直接进入下方业务入口。</p>
      <div class="mobile-task-shortcuts">
        <a href="/timesheets/">工时与费用</a>
        <a v-if="account?.menus?.includes('monthly')" href="/monthly/">月度工作</a>
        <a href="/projects/">项目</a>
        <a v-if="account?.menus?.includes('budgets')" href="/budgets/">预算</a>
        <a v-if="account?.menus?.includes('reports')" href="/reports/">报表</a>
      </div>
    </template>
  </section>
  <section class="surface role-workbench" aria-labelledby="role-workbench-title">
    <div class="section-heading">
      <div><h2 id="role-workbench-title">角色工作台 · {{ roleLabel }}</h2><p>只显示当前角色的主要待办，点击卡片直达对应记录。</p></div>
      <span class="quiet">{{ todayText }}</span>
    </div>
    <p v-if="error" class="role-error" role="alert">{{ error }} <button type="button" class="text-button" @click="load">重试</button></p>
    <p v-else-if="loading && !summary" role="status">正在读取角色待办…</p>
    <div v-else class="role-workbench-grid">
      <a v-for="card in cards" :key="card.label" class="role-work-card" :class="card.tone ? 'is-' + card.tone : ''" :href="card.href">
        <span class="role-work-label">{{ card.label }}</span>
        <strong>{{ card.value }}<small v-if="card.unit">{{ card.unit }}</small></strong>
        <span class="role-work-note">{{ card.note }}</span>
      </a>
    </div>
  </section>
  <MemberHomePanels v-if="role === 'member' && summary?.home" :home="summary.home" :month="summary.month" />
  <ResourceHomePanels v-else-if="role === 'resource' && summary?.home" :home="summary.home" />
</template>
