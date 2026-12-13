export const nav = [
  ['home', '/', '工作台'], ['projects', '/projects/', '项目台账'],
  ['budgets', '/budgets/', '预算管理'], ['timesheets', '/timesheets/', '工时审批'],
  ['costs', '/costs/', '成本分析'], ['final-accounts', '/final-accounts/', '项目决算'],
  ['contact', '/contact/', '联系表单'],
]

export const projects = [
  ['PRJ-026', '供应链协同平台', '陈明', '开发', 480000, 326400, '执行中'],
  ['PRJ-024', '零售运营数据中台', '刘敏', '验收', 360000, 341600, '待决算'],
  ['PRJ-021', '制造工时管理系统', '周扬', '测试', 280000, 182000, '执行中'],
  ['PRJ-019', '集团财务报表整合', '李雯', '售后', 240000, 226800, '已决算'],
  ['PRJ-015', '客户服务流程升级', '王宁', '蓝图设计', 180000, 64800, '执行中'],
  ['PRJ-012', '工程项目管理平台', '陈明', '验收', 300000, 291000, '已决算'],
]

export const money = value => new Intl.NumberFormat('zh-CN', {
  style: 'currency', currency: 'CNY', maximumFractionDigits: 0,
}).format(value)

const sum = (rows, i) => rows.reduce((total, row) => total + row[i], 0)
const budgetTotal = sum(projects, 4)
const costTotal = sum(projects, 5)
const active = projects.filter(row => row[6] === '执行中')
const closed = projects.filter(row => row[6] === '已决算')
const pending = projects.filter(row => row[6] === '待决算')

export const tables = {
  projects: {
    title: '项目台账', label: '项目列表', metric: ['项目总数', '执行中', '待决算'],
    totals: [projects.length, active.length, pending.length],
    heads: ['项目编号', '项目名称', '负责人', '阶段', '预算', '累计成本', '状态'],
    rows: projects.map(([id, name, owner, phase, budget, cost, status]) =>
      [id, name, owner, phase, money(budget), money(cost), status]),
  },
  budgets: {
    title: '预算管理', label: '预算版本', metric: ['冻结预算总额', '执行中项目预算', '总体执行率'],
    totals: [money(budgetTotal), money(sum(active, 4)), (costTotal / budgetTotal * 100).toFixed(1) + '%'],
    heads: ['版本编号', '项目名称', '版本类型', '预算金额', '已发生成本', '剩余额度', '状态'],
    rows: projects.map(([id, name, , , budget, cost]) =>
      [id + '-01', name, '项目预算', money(budget), money(cost), money(budget - cost), '已冻结']),
  },
  timesheets: {
    title: '工时审批', label: '周报与审批记录', metric: ['周报记录', '待审核', '已通过'],
    totals: ['6', '3', '2'],
    heads: ['周报编号', '填报人', '项目或活动', '合计工时', '项目线', '行政线', '状态'],
    rows: [
      ['TS-046', '张磊', '供应链协同平台', '36 小时', '已通过', '待审核', '待审核'],
      ['TS-045', '许婷', '零售运营数据中台', '40 小时', '待审核', '待审核', '待审核'],
      ['TS-044', '林杭', '内部培训', '8 小时', '无需审批', '已通过', '已通过'],
      ['TS-043', '赵一诺', '制造工时管理系统', '32 小时', '已退回', '待审核', '已退回'],
      ['TS-042', '陈明', '供应链协同平台', '40 小时', '待审核', '已通过', '待审核'],
      ['TS-041', '周茜', '客户服务流程升级', '38 小时', '已通过', '已通过', '已通过'],
    ],
  },
  costs: {
    title: '成本分析', label: '项目成本构成', metric: ['累计项目成本', '直接成本', '间接成本'],
    totals: [money(costTotal), money(costTotal * .8), money(costTotal * .2)],
    heads: ['项目编号', '项目名称', '直接成本', '分摊成本', '累计成本', '预算执行率', '状态'],
    rows: projects.map(([id, name, , , budget, cost, status]) =>
      [id, name, money(cost * .8), money(cost * .2), money(cost), (cost / budget * 100).toFixed(1) + '%', status]),
  },
  'final-accounts': {
    title: '项目决算', label: '决算记录', metric: ['已确认决算', '待确认决算', '已决算金额'],
    totals: [closed.length, pending.length, money(sum(closed, 5))],
    heads: ['决算编号', '项目名称', '预算基线', '预算金额', '项目成本', '差异', '状态'],
    rows: projects.filter(row => row[6] !== '执行中').map(([id, name, , , budget, cost, status]) =>
      ['FA-' + id.slice(-3), name, '冻结版 V1', money(budget), money(cost), money(cost - budget), status]),
  },
}
