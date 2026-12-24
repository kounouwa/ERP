import { nav } from './data'
import { reportKinds, workspaceRoute } from './navigation'

const monthly = '/monthly/'
const report = '/reports/?kind='
const project = '/projects/'
const entry = '/timesheets/'
const finance = '/costs/'
const budget = '/budgets/'
const home = '/'
const organization = '/organization/'
const system = '/system/'

const journeys = {
  lead: [
    [project, '确定项目和任务', '核对项目名称、阶段和成员归属。在工时与费用中按实际日期填报，按项目线处理待审投入。', 'project-search'],
    [monthly, '编制月度预算', '按授权项目和月份编制，保存草稿再送审。看到冻结基线后，可按该版追踪月底差额。', 'monthly-budget-directory'],
    [entry + '?queue=review', '审核工时、采购及费用', '投入按阶段和任务归集。确认结果，退回时说明原因。财务入账后才能计入实际成本。', 'entry-status'],
    [monthly, '跟进月底差额和毛利预警', '月底核对预算、实际及差额，提交原因并等待财务确认。出现毛利预警时提交应对措施并等待管理层沟通确认。', 'monthly-overview-help'],
    [report + 'budget', '查看预算执行', '应用授权范围和期间筛选，对照冻结预算、已入账成本和执行率。', 'report-apply'],
  ],
  finance: [
    [monthly, '审核预算并冻结', '核对负责人提交的月度版本，冻结后成为对照基线。需要更正时退回并填写原因。', 'monthly-budget-directory'],
    [entry + '?queue=post', '审核依据齐备后入账', '筛选待入账，确认归属、审批记录和发生日期，逐笔核算入账。', 'entry-status'],
    [home + '#revenue-evidence', '录入收入凭据及确认实际', '按合同规定录入外部凭据。收入实际以已确认净额为准，需要更正时保留冲销记录。', 'revenue-evidence-heading'],
    [finance, '核算分摊和项目最终决算', '核对归集成本及待分摊批次，确认最终决算前先保存并核对预填快照。最终确认锁定项目财务记录。', 'cost-filter'],
    [monthly, '确认月度决算', '核完月度收支、分摊和差额原因后确认或退回。核对页面的财务已确认状态。', 'monthly-final-directory'],
    [report + 'company', '复查财务报表', '选范围和期间，应用筛选后用报表对账；需要留档时可导出。', 'report-apply'],
  ],
  management: [
    [home, '从首页查看经营待办', '按年度、季度及授权范围查看已确认收入、成本和经营差额，先关注异常和待沟通事项。', 'home-monthly'],
    [monthly, '跟进毛利预警', '核对当前冻结预算依据，阅读负责人反馈。实际沟通后填写情况并确认，完成状态为已确认沟通。', 'monthly-alert-directory'],
    [report + 'company', '复查公司综合报表', '按授权公司、部门和期间核对冻结预算与成本，复查预警所涉范围。', 'report-apply'],
    [home + '#operations-view', '回到经营视图', '按相同期间核对收入确认和成本发生期间。', 'revenue-help'],
  ],
  resource: [[organization, '核对组织和任职', '先核对人员、项目和有效任职的授权范围。', 'org-tab'],
    [entry + '?queue=review', '协调和审核投入', '从待我审核进入，核对工时、费用和归属，提交部门线审核结果。', 'entry-status']],
  member: [[project, '查找授权项目', '核对项目、阶段和任务。', 'project-search'],
    [entry, '填报工时和费用', '按实际日期填报，保存后在列表跟进审批，退回时修改并重提。', 'entry-status']],
  admin: [[organization, '核对组织配置', '先核对公司、部门、员工任职及授权，再维护项目与阶段任务。', 'org-tab'],
    [project, '维护项目档案', '新档案保存后查找系统发放的项目编号。', 'project-search'],
    [system, '核对系统配置', '查看角色入口及审计记录，核实影响审核和预警的参数。', 'system-settings']],
}

export function overview(account) {
  const allowed = href => workspaceRoute(href, account)?.allowed
  const steps = (journeys[account.role] || journeys.member).filter(([href]) => allowed(href))
  const modules = [
    ...nav.filter(([key]) => !['reports', 'contact', 'home'].includes(key)).map(([key, href, label]) =>
      [href, key === 'monthly' && account.role === 'management' ? '毛利预警' : label]),
    [project + '#project-planning', '项目计划维护', ['finance', 'admin'].includes(account.role)],
    [home + '#operations-view', '经营视图', ['finance', 'admin', 'management'].includes(account.role)],
    [home + '#revenue-evidence', '收入凭据与确认', ['finance', 'admin'].includes(account.role)],
    [home + '#completion-forecast', '预计完工成本', ['finance', 'admin'].includes(account.role)],
    ...reportKinds.map(([kind, label]) => [kind === 'final' ? '/final-accounts/' : report + kind, label]),
  ].filter(([href, , enabled]) => enabled !== false && allowed(href))
  return { steps, modules }
}

export function overviewSpotlights(account) {
  const directoryTargets = { projects: 'ledger-projects-help', reports: 'ledger-reports-help',
    timesheets: 'ledger-timesheets-help', costs: 'ledger-costs-help', monthly: 'monthly-overview-help',
    organization: 'ledger-organization-help', system: 'ledger-system-help', home: 'revenue-help' }
  return overview(account).steps.map(([page, title, description, anchor]) => {
    const menu = workspaceRoute(page, account).page
    return { page, targets: [[anchor, title, description]],
      fallback: [directoryTargets[menu], title, description] }
  })
}
