import { api } from './erp-api'

export const kindLabels = { requirement: '需求', topic: '专题', story: '故事', project: '项目', iteration: '迭代', general: '独立任务' }
export const priorityLabels = { low: '低', medium: '中', high: '高', urgent: '紧急' }
export const actionLabels = {
  flow_started: '发起流程', node_updated: '更新节点', node_completed: '完成节点', node_returned: '退回节点',
  requirement_created: '新建需求', requirement_updated: '更新需求', topic_created: '新建专题',
  topic_updated: '更新专题', story_created: '新建故事', story_updated: '更新故事', comment: '发表评论',
  task_created: '创建任务', task_updated: '更新任务', task_deleted: '删除任务', iteration_created: '新建迭代',
  iteration_updated: '更新迭代', iteration_deleted: '删除迭代', system_created: '新建系统', system_updated: '更新系统',
  version_created: '新建版本', version_updated: '更新版本', version_deleted: '删除版本',
  template_created: '新建流程模板', template_updated: '更新流程模板', template_published: '发布流程模板',
  template_default: '设置默认模板', project_profile_updated: '更新项目档案',
}

export function fmtDate(value) {
  return value ? String(value).slice(0, 10) : '—'
}

export function fmtDateTime(value) {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return String(value).slice(0, 16).replace('T', ' ')
  return new Intl.DateTimeFormat('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false }).format(date)
}

export function badgeClass(value) {
  if (['completed', 'released', 'done', 'active', 'green', 'A'].includes(value)) return 'green'
  if (['in_progress', 'developing', 'amber', 'pending'].includes(value)) return 'blue'
  if (['blocked', 'red', 'overdue', 'urgent', 'high', 'returned'].includes(value)) return 'red'
  if (['draft', 'planned', 'medium', 'violet'].includes(value)) return 'violet'
  if (['paused', 'cancelled', 'archived', 'closed', 'unknown'].includes(value)) return 'slate'
  return 'amber'
}

export async function fetchOptions() {
  return api('delivery/options/')
}

export function apiError(error) {
  return error?.message || '操作失败，请稍后重试。'
}
