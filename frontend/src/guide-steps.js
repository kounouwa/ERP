const home = ['home-tab', '回到首页继续', '首页可查看最新待办；账号菜单的「角色引导」可再次打开完整流程。']

const monthlyStart = (title, description) => ({ page: '/', targets: [['home-monthly', title, description]], fallback: home })
const monthly = (targets, section) => ({ page: '/monthly/', section, targets })
const month = ['monthly-month', '选择发生月份', '用月份选择器切换期间。待办卡上的「去处理」会同时带入项目、月份和对应步骤。']
const choose = ['monthly-project', '选择当前授权项目', '按编号和名称选择项目。档案中的负责人、合同金额和周期会自动显示；通过待办进入时系统已选好项目。']
const unavailable = ['monthly-overview-help', '当前范围的可用操作', '没有可处理的项目或单据时，先打开本页教程核对条件，再换月或刷新。']
const work = ['monthly-task', '从待办直达处理', '点「去处理」会打开对应项目、月份和工作步骤。列表只显示当前账号可跟进的事项。']

const selection = monthly([choose, work, ['monthly-overview-help', '先检查项目范围', '当前没有可选的授权项目时，请换月或刷新。也可打开本页教程查看下一步需要什么条件。']])

const budgetDone = ['monthly-budget-directory', '检查预算版本状态', '待财务审核时等财务处理；已退回时先看原因。冻结版可作为后续修订或月底核对依据。具体操作见本页教程。']
const budgetSubmitPending = ['monthly-budget-directory', '核对预算草稿与提交状态', '当前没有可提交的草稿。先检查预算版本，补齐金额和说明并保存草稿，再提交财务审核。具体操作见本页教程。']
const finalDone = ['monthly-final-directory', '核对当月决算状态', '打开教程查看待处理项和完成条件。只有月份已结束、冻结预算齐备并处理完阻塞项，才可提交或审核。']
const alertDone = ['monthly-alert-directory', '查看预警状态', '核对预算毛利和警戒线；按显示的现有状态跟进。没有预警或不能处理时，可换月查询并查看本页教程。']

export function guideSteps(account) {
  if (!account.menus.includes('monthly')) return [
    { targets: [home] },
    { targets: [['account-menu', '查看账号与支持', '在账号菜单查看当前角色，打开使用教程或联系支持。']] },
  ]

  if (account.role === 'lead') return [
    monthlyStart('查看项目负责人的待办', '从「打开月度工作」查看待办。先编制并送审预算，月底核对实际，出现预警时记录反馈。'),
    monthly([month, unavailable]),
    selection,
    monthly([['monthly-budget-note', '编制并保存预算草稿', '带入已有草稿、退回版或冻结明细。新预算只预列月份；按月填五类收支（元）和说明，再点「保存预算草稿」。'], budgetDone, unavailable], 'budget'),
    monthly([['monthly-budget-submit', '复核草稿后提交财务', '确认金额和说明已保存，再点「提交财务审核」。应看到「待财务审核」；若退回，按原因修改后再保存、提交。'], budgetSubmitPending, unavailable], 'budget'),
    monthly([['monthly-final-note', '说明实际与预算差额', '月底按预算实际对照核算，填差额、原因和依据。点「提交差额原因」后应看到「待财务审核」；退回或依据变化时复核并重提。'], finalDone, unavailable], 'final'),
    monthly([['monthly-alert-note', '提交负责人反馈', '核对本月预算毛利与警戒线，填原因、应对措施和沟通安排。提交后可在「反馈与沟通记录」回查。'], alertDone, unavailable], 'alert'),
    { page: '/', targets: [home] },
  ]

  if (account.role === 'finance') return [
    monthlyStart('查看财务的月度审核待办', '先核对负责人提交的预算。月末核清实际成本和收入依据后，再审核差额说明。'),
    monthly([month, unavailable]),
    selection,
    monthly([['monthly-budget-freeze', '审核并冻结预算', '核对各月收支和版本说明。通过点「冻结预算」并检查冻结基线；需修订时填退回原因，再点「退回预算」。'], budgetDone, unavailable], 'budget'),
    { page: '/timesheets/?queue=post', targets: [['entry-status', '核对待入账投入', '在「处理状态」选「待入账」，结合项目和日期筛选。满足审批与归属条件后从对应行入账；成功后状态为「已入账」。']] },
    { page: '/costs/', targets: [['cost-filter', '核对实际成本与待分摊', '用成本类型与记录来源筛查入账成本。待分摊批次先核对权重和受益项目。月度决算按成本发生月份对照。']] },
    { page: '/', revenue: true, targets: [['revenue-project', '核对项目的收入确认', '选择授权项目，核对凭据类型和合同额。确认金额不得超过凭据余额；保存后核对已确认净额和剩余金额。'], ['revenue-help', '核对收入凭据', '打开教程查看凭据、确认与冲销步骤。目前无匹配项目时可调整筛选范围。']] },
    monthly([['monthly-final-note', '审核并确认月度决算', '核对入账成本、已确认收入和负责人差额说明；填写审核说明再确认或退回。成功后状态为「财务已确认」或「财务退回」。'], finalDone, unavailable], 'final'),
    { page: '/', targets: [home] },
  ]

  if (account.role === 'management') return [
    monthlyStart('从首页查看经营预警', '先看毛利异常待办，再按发生月份跟进授权项目。确认沟通后可回经营报表查看汇总。'),
    monthly([month, unavailable]),
    selection,
    monthly([['monthly-alert-note', '确认已沟通', '阅读当前负责人反馈，完成沟通后填写情况并点「确认已沟通」。成功后显示「已确认沟通」。'],
      ['monthly-alert-history', '核对反馈与沟通记录', '回查负责人反馈和确认记录。只有当前依据已有反馈且尚未确认时，才可填写和确认。'], alertDone, unavailable], 'alert'),
    { page: '/reports/?kind=company', targets: [['report-apply', '回到公司综合报表', '按授权范围选择公司、部门与期间，点「应用筛选」，查看冻结预算与已入账成本。'], ['ledger-reports-help', '查看经营报表操作', '按授权范围设置筛选条件后查看结果。']] },
    { page: '/', targets: [['operations-quarter', '回到首页经营视图', '用年度和季度筛选，查看授权范围内的已确认收入、成本和经营差额。'], ['revenue-help', '回到经营视图', '打开教程查看经营筛选方法。可刷新后再核对数据。']], fallback: home },
  ]

  return [monthlyStart('打开月度工作', '选择月份和授权项目，按当前开放的业务步骤处理。'), selection, { page: '/', targets: [home] }]
}
