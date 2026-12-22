export const homeLabel = '首页'

export const nav = [
  ['home', '/', homeLabel],
  ['monthly', '/monthly/', '月度项目工作'],
  ['organization', '/organization/', '组织管理'],
  ['projects', '/projects/', '项目管理'],
  ['budgets', '/budgets/', '预算管理'],
  ['timesheets', '/timesheets/', '工时与费用'],
  ['costs', '/costs/', '财务核算'],
  ['reports', '/reports/', '财务报表'],
  ['system', '/system/', '系统管理'],
  ['contact', '/contact/', '联系支持'],
]

const currency = new Intl.NumberFormat('zh-CN', {
  style: 'currency', currency: 'CNY', minimumFractionDigits: 2,
})
export const money = value => value == null ? '—' : currency.format(value)

export function projectStatus(row) {
  if (row.closed) return '已决算'
  if (row.archived) return '已归档'
  if (!row.ownershipConfirmed) return '归属待确认'
  if (row.overBudget) return '超预算'
  if (row.budgetWarning) return '预算预警'
  return '执行中'
}

export const projects = []

const emptyTable = title => ({
  title,
  label: title,
  metric: [],
  totals: [],
  heads: [],
  rows: [],
})

export const tables = {
  projects: emptyTable('项目管理'),
  budgets: emptyTable('预算管理'),
  timesheets: emptyTable('工时与费用'),
  costs: emptyTable('财务核算'),
  'final-accounts': emptyTable('项目决算'),
}
