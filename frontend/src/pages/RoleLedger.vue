<script setup>
import { ArrowUpRight, Check, ClipboardCheck, Download, History, Pencil, Plus, RotateCcw, Search, X } from '@lucide/vue'
import { computed, nextTick, ref, useId, watch } from 'vue'
import { homeLabel, money, projectStatus } from '../data'
import { pendingSubmission } from '../submission'
import { api, downloadApi } from '../erp-api'
import { reportKinds } from '../navigation'
import { archiveHelp, pageHelp, terms } from '../business-help'
import { ancillaryHelp, organizationHelp, reportHelp } from '../page-tutorials'
import PageHelp from '../PageHelp.vue'
import Dashboard from './Dashboard.vue'
import ProjectPlanning from './ProjectPlanning.vue'
import DeliveryPortfolio from '../components/DeliveryPortfolio.vue'

const props = defineProps({ route: Object, account: Object, adminUrl: String, active: Boolean, refresh: Number })
const emit = defineEmits(['navigate', 'replace-query'])
const uid = useId()
const actionSubmission = pendingSubmission()
const entitySubmission = pendingSubmission()
const query = new URLSearchParams(props.route.search)
const canProjectRecords = computed(() => props.account.menus.includes('projects'))
const canPortfolio = computed(() => props.account.menus.includes('portfolio'))
const projectView = ref(canPortfolio.value && (query.get('view') === 'portfolio' || !canProjectRecords.value) ? 'portfolio' : 'records')
const deliveryOptions = ref(null)
watch(() => props.route.search, search => {
  const view = new URLSearchParams(search).get('view')
  if (view === 'portfolio' && canPortfolio.value) projectView.value = 'portfolio'
  else if (view === 'records' && canProjectRecords.value) projectView.value = 'records'
  else if (!canPortfolio.value) projectView.value = 'records'
})
const reportKeys = ['company', 'department', 'project', 'person', 'year', 'month', 'quarter', 'from', 'to']
const routeReportFilters = searchParams => Object.fromEntries(reportKeys.map(key => [key, searchParams.get(key) || '']))
const data = ref(null)
const organization = ref(null)
const systemData = ref(null)
const systemFilters = ref({ action: '', target: '' })
const logPage = ref('')
const warningPercent = ref(100)
const marginPercent = ref('')
const dailyMinutesLimit = ref(1440)
const monthlyPlanMin = ref(10000)
const monthlyPlanMax = ref(50000)
const reportData = ref(null)
const expandedReportRows = ref(new Set())
const error = ref('')
const message = ref('')
const loading = ref(false)
const loadingMore = ref(false)
const saving = ref(false)
const search = ref('')
const queue = ref(query.get('queue') || '')
const entryProject = ref(Number(query.get('project')) || '')
const entryFrom = ref(query.get('from') || '')
const entryTo = ref(query.get('to') || '')
const budgetStatus = ref(query.get('status') || '')
const costKind = ref(query.get('cost') || '')
const orgSearch = ref('')
const orgTab = ref(query.get('tab') || 'departments')
const orgSearches = new Map()
const collapsedDepartments = ref(new Set())
const dialog = ref(null)
const historyDialog = ref(null)
const historyState = ref(null)
const current = ref(null)
const values = ref({})
const dialogError = ref('')
const entryCatalog = ref(null)
const catalogLoading = ref(false)
const entryQuota = ref(null)
const entryQuotaLoading = ref(false)
const entryQuotaError = ref('')
const projectDialog = ref(null)
const projectDetail = ref(null)
const reportKind = computed(() => props.route.report)
const reportFilters = ref(routeReportFilters(query))
const appliedReport = ref(null)
const entityAction = ref('company')
const entityDialog = ref(null)
const entityValues = ref({})
const entityError = ref('')
const entitySaving = ref(false)
const actionDirty = ref(false)
const entityDirty = ref(false)
const warningDirty = computed(() => systemData.value && warningPercent.value !== systemData.value.budgetWarningPercent)
let suspendedForm
let loadSequence = 0
let reportSequence = 0
let historySequence = 0
defineExpose({ hasUnsavedChanges: () => actionDirty.value || entityDirty.value || warningDirty.value })
const role = computed(() => props.account.role)
const admin = computed(() => props.account.superuser || role.value === 'admin')
const canAccount = computed(() => ['finance', 'admin'].includes(role.value))
const canReviewEntries = computed(() => ['lead', 'resource', 'admin'].includes(role.value))
const section = computed(() => props.route.page)
const allowedReportKinds = computed(() => reportKinds.filter(([key]) => props.account.reports?.includes(key)))
const cash = value => value == null || value === '' ? '—' : money(value)
const today = () => new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai' }).format(new Date())
const timeFormat = new Intl.DateTimeFormat('sv-SE', { dateStyle: 'short', timeStyle: 'medium', timeZone: 'Asia/Shanghai' })
const dateTime = value => value ? timeFormat.format(new Date(value)) : '—'
const currentYear = today().slice(0, 4)
const allocationMethods = [['hours', '已入账工时'], ['headcount', '项目人数'], ['budget', '冻结预算'],
  ['custom', '自定义比例'], ['department', '部门直接成本']]
const optionLabel = (options, key) => options.find(([id]) => id === key)?.[1] ?? '—'

const reportsColumns = {
  company: [['company', '公司'], ['projects', '项目数'], ['budget', '冻结预算'], ['labor', '直接人工'], ['expense', '直接费用'], ['allocated', '间接分摊'], ['cost', '已入账成本']],
  department: [['department', '部门'], ['projects', '项目数'], ['labor', '直接人工'], ['expense', '直接费用'], ['allocated', '间接分摊'], ['cost', '已入账成本']],
  project: [['code', '项目编号'], ['project', '项目名称'], ['company', '公司'], ['department', '主责部门'], ['budget', '冻结预算'], ['labor', '直接人工'], ['expense', '直接费用'], ['allocated', '间接分摊'], ['cost', '已入账成本'], ['execution', '预算执行率'], ['status', '状态']],
  budget: [['code', '项目编号'], ['project', '项目名称'], ['budget', '冻结预算'], ['cost', '已入账成本'], ['execution', '预算执行率'], ['status', '状态']],
  person: [['person', '人员'], ['hours', '已入账工时（小时）'], ['cost', '人工成本']],
  expense: [['category', '费用类别'], ['period', '期间'], ['projects', '项目数'], ['amount', '已入账费用']],
  allocation: [['reference', '分摊单号'], ['department', '成本池部门'], ['period', '期间'], ['method', '分摊规则'], ['amount', '申报金额'], ['pendingAmount', '待分摊金额'], ['postedAmount', '已入账金额'], ['status', '状态']],
  final: [['code', '项目编号'], ['project', '项目名称'], ['department', '主责部门'], ['confirmedOn', '确认日期'], ['budget', '冻结预算'], ['final', '决算成本'], ['variance', '决算差异']],
}
const reportsPrimary = {
  company: ['company', 'budget', 'cost'],
  department: ['department', 'cost'],
  project: ['code', 'project', 'budget', 'cost', 'execution', 'status'],
  budget: ['code', 'project', 'budget', 'cost', 'execution', 'status'],
  person: ['person', 'hours', 'cost'],
  expense: ['category', 'period', 'projects', 'amount'],
  allocation: ['reference', 'department', 'period', 'status', 'amount'],
  final: ['code', 'project', 'final', 'variance'],
}
const reportsHead = {
  company: 'company', department: 'department', project: 'project', budget: 'project',
  person: 'person', expense: 'category', allocation: 'reference', final: 'project',
}
const reportHasExtra = computed(() => {
  if (!reportData.value) return false
  const primary = reportsPrimary[reportKind.value] || []
  return Boolean(reportsColumns[reportKind.value]?.some(([key]) => !primary.includes(key)) ||
    reportData.value.sourcesAvailable || role.value !== 'management')
})
const reportRowKey = index => `${reportKind.value}:${index}`
function toggleReportRow(index) {
  const key = reportRowKey(index)
  const next = new Set(expandedReportRows.value)
  if (next.has(key)) next.delete(key)
  else next.add(key)
  expandedReportRows.value = next
}

const entityForms = {
  company: ['公司', [['code', '公司编号', 'text'], ['name', '公司名称', 'text'], ['active', '启用', 'checkbox']]],
  department: ['部门', [['company', '所属公司', 'company'], ['parent', '上级部门', 'departmentOptional'], ['code', '部门编号', 'text'], ['name', '部门名称', 'text'], ['active', '启用', 'checkbox']]],
  position: ['岗位', [['code', '岗位编号', 'text'], ['name', '岗位名称', 'text'], ['active', '启用', 'checkbox']]],
  'cost-center': ['成本中心', [['company', '所属公司', 'company'], ['department', '所属部门', 'departmentOptional'], ['code', '编号', 'text'], ['name', '名称', 'text'], ['active', '启用', 'checkbox']]],
  'expense-category': ['费用类别', [['company', '所属公司', 'company'], ['code', '类别编号', 'text'], ['name', '费用类别', 'text'], ['active', '启用', 'checkbox']]],
  staff: ['员工档案及权限', [['user', '登录账号', 'account'], ['role', '业务角色', 'role'], ['company', '所属公司', 'companyOptional'], ['department', '当前主部门', 'departmentOptional'], ['position', '岗位', 'positionOptional'], ['costCenter', '成本中心', 'costCenterOptional'], ['employeeCode', '员工编号', 'textOptional'], ['canViewRates', '可查看费率', 'checkbox'], ['canViewPersonAmounts', '可查看逐人金额', 'checkbox'], ['active', '在职', 'checkbox']]],
  appointment: ['新增有效期任职', [['user', '员工', 'staff'], ['department', '主部门', 'department'], ['position', '岗位', 'positionOptional'], ['costCenter', '成本中心', 'costCenterOptional'], ['startsOn', '生效日期', 'date'], ['endsOn', '失效日期', 'dateOptional'], ['primary', '主部门任职', 'checkbox']]],
  project: ['项目档案', [['code', '项目编号', 'text'], ['name', '项目名称', 'text'], ['company', '所属公司', 'company'], ['department', '主责部门', 'department'], ['lead', '项目负责人', 'lead'], ['alternate', '代理审核人', 'leadOptional'], ['phase', '项目阶段', 'phaseOptional'], ['costCenter', '成本中心', 'costCenterOptional'], ['members', '项目成员', 'staffMulti'], ['description', '档案说明', 'textareaOptional'], ['archived', '归档', 'checkbox']]],
  assignment: ['新增项目角色或成员', [['project', '项目', 'project'], ['user', '员工', 'staff'], ['role', '项目角色', 'assignmentRole'], ['startsOn', '生效日期', 'date'], ['endsOn', '失效日期', 'dateOptional']]],
  stage: ['项目阶段', [['project', '项目', 'projectOptional'], ['company', '所属公司', 'companyOptional'], ['name', '阶段名称', 'text'], ['sortOrder', '排序', 'integer'], ['active', '启用', 'checkbox']]],
  task: ['项目任务', [['project', '项目', 'projectOptional'], ['stage', '所属阶段', 'stage'], ['name', '任务名称', 'text'], ['active', '启用', 'checkbox']]],
  'department-scope': ['授权部门负责人', [['profile', '部门负责人', 'resourceProfile'], ['department', '授权部门', 'department'], ['canReview', '可审核投入', 'checkbox'], ['canViewPeople', '可查看人员投入', 'checkbox']]],
  'management-scope': ['授权管理层汇总范围', [['profile', '管理层账号', 'managementProfile'], ['company', '授权公司', 'company'], ['department', '授权部门（空值表示全公司）', 'departmentOptional']]],
  rate: ['设置人员有效费率', [['user', '员工', 'staff'], ['hourlyRate', '小时费率', 'money'], ['startsOn', '生效日期', 'date'], ['endsOn', '失效日期', 'dateOptional']]],
  'allocation-rule': ['成本分摊规则', [['department', '成本池部门', 'department'], ['code', '规则编号', 'text'], ['name', '规则名称', 'text'], ['method', '分摊方法', 'allocationMethod'], ['beneficiaries', '指定受益项目', 'projectMulti'], ['startsOn', '生效日期', 'dateOptional'], ['endsOn', '失效日期', 'dateOptional'], ['active', '启用', 'checkbox']]],
}
const deleteableEntities = new Set(['company', 'department', 'position', 'cost-center', 'expense-category', 'project', 'assignment', 'stage', 'task', 'staff', 'appointment'])
const deleteableForRole = action => admin.value && deleteableEntities.has(action)
const deletionReason = ref('')
const deletableDraft = computed(() => {
  if (!entityValues.value.id) return false
  const action = entityAction.value
  if (!deleteableForRole(action)) return false
  if (action === 'department' && entityValues.value.legacy) return false
  if (action === 'project' && entityValues.value.closed) return false
  return true
})

const selectTypes = new Set(['company', 'department', 'position', 'costCenter', 'staff', 'account', 'staffMulti',
  'lead', 'project', 'projectMulti', 'stage', 'role', 'assignmentRole', 'resourceProfile', 'managementProfile', 'allocationMethod'])
const entityOptions = key => {
  const org = organization.value || {}
  const form = entityValues.value
  const companyId = form.company || org.projects?.find(x => x.id === form.project)?.company
  const companyMatches = x => !companyId || x.company === companyId
  if (key === 'company') return (org.companies || []).map(x => [x.id, `${x.code} ${x.name}`])
  if (key === 'department') return (org.departments || []).filter(x => x.active && !x.legacy && companyMatches(x)).map(x => [x.id, `${x.companyName} · ${x.treeName}`])
  if (key === 'position') return (org.positions || []).filter(x => x.active).map(x => [x.id, x.name])
  if (key === 'costCenter') return (org.costCenters || []).filter(x => x.active && (!companyId || x.company_id === companyId)).map(x => [x.id, `${x.code} ${x.name}`])
  if (key === 'account') return (org.accounts || []).map(x => [x.id, `${x.name} · ${x.username}`])
  if (key === 'staff' || key === 'staffMulti') return (org.staff || []).filter(x => companyMatches(x) && x.profileId).map(x => [x.id, `${x.name} · ${x.username}`])
  if (key === 'lead') return (org.staff || []).filter(x => x.role === 'lead' && x.active && companyMatches(x)).map(x => [x.id, x.name])
  if (key === 'project') return (org.projects || []).map(x => [x.id, `${x.code} ${x.name}`])
  if (key === 'projectMulti') return projectsForPool(form.department).map(x => [x.id, `${x.code} ${x.name}`])
  if (key === 'stage') return (org.stages || []).filter(x => x.active && (!form.project || !x.project_id || x.project_id === form.project)).map(x => [x.id, x.name])
  if (key === 'resourceProfile') return (org.staff || []).filter(x => x.role === 'resource' && x.profileId).map(x => [x.profileId, x.name])
  if (key === 'managementProfile') return (org.staff || []).filter(x => x.role === 'management' && x.profileId).map(x => [x.profileId, x.name])
  if (key === 'role') return org.roles || []
  if (key === 'allocationRuleOptional') return (org.allocationRules || [])
    .filter(rule => !entityValues.value.department || rule.department === Number(entityValues.value.department))
    .map(rule => [rule.id, `${rule.code} ${rule.name}`])
  if (key === 'assignmentRole') return [['lead', '项目负责人'], ['delegate', '代理审核人'], ['member', '项目成员']]
  if (key === 'allocationMethod') return allocationMethods
  return []
}

const projectPhases = computed(() => [...new Set((organization.value?.stages || []).filter(stage =>
  stage.active && (!stage.project_id || stage.project_id === entityValues.value.id) &&
  (!stage.company_id || stage.company_id === entityValues.value.company)).map(stage => stage.name))])
const projectFieldHelp = {
  name: '必填，填写正式项目名称，最多 120 字。',
  company: '必填，已有项目的公司不可变更。',
  department: '必填，从所选公司的启用部门中选择。',
  lead: '必填，从同公司启用的项目负责人中选择。',
  alternate: '选填，从同公司选择另一位项目负责人。',
  phase: '选填，可选已配置阶段，或填写档案阶段名称。',
  costCenter: '选填，选择同公司启用的成本中心。',
  members: '选填，可多选成员。',
  archived: archiveHelp,
}
const actionHelp = {
  day: '必填，实际发生日期，不能晚于今天。',
  stage: '必填，来自当前项目可用的阶段。',
  task: '有配置时从列表选择；没有配置任务时可填实际任务名，最多 120 字。',
  hours: '按小时填写，可填 0.5、1.25 等最多两位小数；后台按分钟保存。工时或费用至少一项大于 0，且同一人员同一天跨项目合计不得超过系统日上限。',
  expense: '填实际发生的人民币金额，非负，最多两位小数。未发生可填 0。',
  expense_category: '费用大于 0 且公司有启用类别时必选；未配置类别时系统记作「未分类」。',
  department_id: '选择产生间接费用的成本池部门。',
  end: '结束日期不得早于开始日期。',
  amount: '必填，人民币元，须大于 0，最多两位小数。',
  beneficiaries: '可多选本成本池公司的已确认归属项目；留空采用规则的默认受益范围。',
}
const helpTerms = {
  projects: [terms.frozen, terms.actual], budgets: [terms.frozen], timesheets: [terms.actual],
  costs: [terms.actual, terms.allocation, terms.final], reports: [terms.frozen, terms.actual],
}
const currentHelp = computed(() => {
  if (section.value === 'projects' && admin.value) return [...pageHelp.projects, ...pageHelp.newProject]
  if (section.value === 'budgets' && ['lead', 'admin'].includes(role.value)) return [...pageHelp.budgets, ...pageHelp.totalBudget]
  if (section.value === 'timesheets') return [...pageHelp.timesheets,
    ...(canReviewEntries.value ? pageHelp.reviewEntry : []),
    ...(canAccount.value ? pageHelp.postEntry : [])]
  if (section.value === 'organization') return organizationHelp(selectedTab.value[0], selectedTab.value[1], canEditTab.value)
  if (section.value === 'costs') return pageHelp.costs.slice(0, 1)
  if (section.value === 'system') return ancillaryHelp.system
  if (section.value === 'reports') return reportHelp(reportKind.value)
  return pageHelp[section.value]
})

const tutorialTitle = computed(() => section.value === 'organization' ? selectedTab.value[1] : props.route.label)
const timesheetAnchors = computed(() => {
  const anchors = [
    '[data-tutorial=new-entry], [data-guide=entry-status]',
    '[data-tutorial=new-entry]',
    '[data-tutorial=new-entry]',
    '[data-tutorial=new-entry]',
    '[data-guide=entry-status]',
  ]
  if (canReviewEntries.value) anchors.push('[data-tutorial=entry-review]', '[data-tutorial=entry-review]')
  if (canAccount.value) anchors.push('[data-guide=entry-status]')
  return anchors
})
const tutorialAnchors = computed(() => ({
  projects: ['[data-guide=project-search]', '[data-tutorial=new-project]', '[data-tutorial=new-project]', '[data-guide=project-search]'],
  budgets: ['[data-tutorial=budget-status]', '[data-tutorial=budget-history], [data-tutorial=budget-status]', '[data-tutorial=total-budget]'],
  timesheets: timesheetAnchors.value,
  costs: ['[data-guide=cost-filter]'],
  reports: ['.report-filters select', '[data-guide=report-apply]', '[data-tutorial=report-export], .report-panel .table-scroll'],
  organization: ['[data-guide=org-tab][aria-pressed=true]', '[data-tutorial=org-search]', canEditTab.value ? '[data-tutorial=org-new]' : '[data-tutorial=org-search]'],
  system: ['[data-guide=system-users-heading]', '[data-guide=system-settings]', '[data-tutorial=system-log]'],
})[section.value])

const projectRows = computed(() => data.value?.projects || organization.value?.projects || [])
const entryRows = computed(() => data.value?.entries || [])
const budgetRows = computed(() => data.value?.budgets || [])
const costRows = computed(() => data.value?.costDetails || [])
const paginationData = computed(() => data.value?.pagination || {})
const isServerPaged = key => Boolean(paginationData.value[key])
const allProjectRows = computed(() => data.value?.allProjects?.length ? data.value.allProjects : projectRows.value)
const costKinds = { labor: '直接人工', expense: '直接费用', allocated: '间接分摊' }
const budgetStates = { review: '待审核', current: '当前基线', frozen: '已冻结', returned: '已退回', superseded: '已替代' }
const budgetState = row => row.returnedReason ? 'returned' : row.current ? 'current' : row.frozen ? 'frozen' : row.canReview ? 'review' : 'superseded'
const textMatches = (term, ...fields) => fields.some(value => String(value ?? '').toLowerCase().includes(term.trim().toLowerCase()))
const listLimits = ref({ projects: 20, budgets: 20, entries: 20, costs: 20 })
async function showMoreList(key, total) {
  if (isServerPaged(key)) {
    await loadMoreList(key)
    return
  }
  listLimits.value = { ...listLimits.value, [key]: Math.min(total, listLimits.value[key] + 30) }
}
const filteredBudgets = computed(() => isServerPaged('budgets') ? budgetRows.value
  : budgetRows.value.filter(row => (!budgetStatus.value || budgetState(row) === budgetStatus.value) &&
    textMatches(search.value, row.code, 'B-' + row.id, row.note)))
const filteredCosts = computed(() => isServerPaged('costs') ? costRows.value
  : costRows.value.filter(row => (!costKind.value || row.kind === costKind.value) &&
    textMatches(search.value, row.project__code)))
const queueMatches = (row, state) => ({ review: row.reviewLines?.length, post: row.post, returned: row.edit,
  overtime: row.overDailyLimit, ownership: !row.ownershipConfirmed, posted: row.posted }[state] ?? !state)
const filteredEntries = computed(() => isServerPaged('entries') ? entryRows.value
  : entryRows.value.filter(row => queueMatches(row, queue.value)
    && (!entryProject.value || row.project === entryProject.value)
    && (!entryFrom.value || row.day >= entryFrom.value) && (!entryTo.value || row.day <= entryTo.value)
    && (!search.value || [row.projectCode, row.author, row.task, row.description, row.department]
    .some(value => String(value || '').toLowerCase().includes(search.value.trim().toLowerCase())))))
const entryProjects = computed(() => data.value?.entryProjectOptions?.length
  ? data.value.entryProjectOptions : [...new Map(entryRows.value.map(row => [row.project, row.projectCode]))])
const filteredProjects = computed(() => isServerPaged('projects') ? projectRows.value
  : projectRows.value.filter(row => [row.code, row.name, row.department, row.phase]
    .some(value => String(value || '').toLowerCase().includes(search.value.trim().toLowerCase()))))
const visibleBudgets = computed(() => isServerPaged('budgets') ? filteredBudgets.value : filteredBudgets.value.slice(0, listLimits.value.budgets))
const visibleCosts = computed(() => isServerPaged('costs') ? filteredCosts.value : filteredCosts.value.slice(0, listLimits.value.costs))
const visibleEntries = computed(() => isServerPaged('entries') ? filteredEntries.value : filteredEntries.value.slice(0, listLimits.value.entries))
const visibleProjects = computed(() => isServerPaged('projects') ? filteredProjects.value : filteredProjects.value.slice(0, listLimits.value.projects))
const listTotal = (key, rows) => isServerPaged(key) ? (paginationData.value[key]?.total ?? rows.length) : rows.length
const listHasMore = (key, filteredRows, visibleRows) => isServerPaged(key)
  ? Boolean(paginationData.value[key]?.hasMore) : visibleRows.length < filteredRows.length
const canCreateEntry = computed(() => allProjectRows.value.some(item => item.canEnter))
const canCreateBudget = computed(() => allProjectRows.value.some(item => item.canBudget))
const operationMessage = computed(() => message.value)
const stages = computed(() => entryCatalog.value?.stages || [])
const tasks = computed(() => (entryCatalog.value?.tasks || []).filter(row => row.stage__name === values.value.stage))
const recentOwnEntries = computed(() => {
  const excluded = current.value?.row?.id
  const serverRows = (data.value?.recentEntries || []).filter(row => row.id !== excluded)
  if (serverRows.length) return serverRows
  return [...entryRows.value]
    .filter(row => row.mine && row.id !== excluded)
    .sort((a, b) => b.id - a.id).slice(0, 5)
})
const proxyPeople = computed(() => props.account?.superuser && current.value?.action === 'entry'
  ? (entryCatalog.value?.people || []) : [])
const proxyMeId = computed(() => entryCatalog.value?.me?.id ?? null)
const proxyPerson = computed(() => proxyPeople.value.find(person => person.id === values.value.authorId) || null)
const proxyMode = computed(() => Boolean(proxyPerson.value && proxyMeId.value && proxyPerson.value.id !== proxyMeId.value))
function proxyPersonLabel(person) {
  const self = person.id === proxyMeId.value
  return [
    person.name,
    person.username ? `（${person.username}）` : '',
    person.employeeCode || '',
    self ? '本人' : (person.department || ''),
  ].filter(Boolean).join(' · ')
}
const entryHours = computed(() => Number(values.value.hours) || 0)
const enteredMinutes = computed(() => Math.round(entryHours.value * 60))
const remainingAfterEntry = computed(() => entryQuota.value
  ? entryQuota.value.remainingMinutes - enteredMinutes.value : null)
const entryQuotaExceeded = computed(() => Boolean(entryQuota.value?.overLimit) ||
  (remainingAfterEntry.value != null && remainingAfterEntry.value < 0))
const expectedLaborCost = computed(() => entryQuota.value?.rate
  ? money(entryHours.value * Number(entryQuota.value.rate.hourlyRate)) : null)
const costPools = computed(() => (organization.value?.departments || []).filter(row => row.active && !row.legacy && row.company))
const pinnedRules = computed(() => (organization.value?.allocationRules || []).filter(row => row.department === values.value.department_id &&
  (row.active || row.id === values.value.rule_id)))

function projectsForPool(department) {
  const company = costPools.value.find(item => item.id === department)?.company
  return (organization.value?.projects || []).filter(item => item.company === company && item.ownershipConfirmed)
}

watch(() => ['entry', 'revise'].includes(current.value?.action) ? values.value.project : null, async (project, _, cleanUp) => {
  entryCatalog.value = null
  if (!project) return
  let cancelled = false
  cleanUp(() => { cancelled = true })
  catalogLoading.value = true
  try {
    const catalog = await api(`catalog/${project}/`)
    if (cancelled) return
    entryCatalog.value = catalog
    if (!catalog.stages.includes(values.value.stage)) values.value.stage = catalog.stages[0] || ''
    const available = catalog.tasks.filter(row => row.stage__name === values.value.stage)
    if (values.value.task && available.length && !available.some(row => row.name === values.value.task)) {
      values.value.task = available[0].name
    }
    if (current.value?.action === 'entry' && props.account?.superuser) {
      const people = catalog.people || []
      if (!people.some(person => person.id === values.value.authorId)) {
        const self = people.find(person => person.id === catalog.me?.id)
        values.value.authorId = (self || people[0])?.id ?? null
      }
    }
  } catch (failure) {
    if (!cancelled) dialogError.value = failure.message
  } finally {
    if (!cancelled) catalogLoading.value = false
  }
})

let quotaSequence = 0
async function loadEntryQuota() {
  if (!['entry', 'revise'].includes(current.value?.action) || !values.value.day) {
    entryQuota.value = null
    entryQuotaError.value = ''
    return
  }
  const sequence = ++quotaSequence
  entryQuotaLoading.value = true
  entryQuotaError.value = ''
  const query = new URLSearchParams({ day: values.value.day })
  if (values.value.project) query.set('project', values.value.project)
  if (values.value.authorId) query.set('author', values.value.authorId)
  if (values.value.id) query.set('exclude', values.value.id)
  try {
    const result = await api('entry-quota/?' + query)
    if (sequence === quotaSequence) entryQuota.value = result
  } catch (failure) {
    if (sequence === quotaSequence) {
      entryQuota.value = null
      entryQuotaError.value = failure.message
    }
  } finally {
    if (sequence === quotaSequence) entryQuotaLoading.value = false
  }
}

watch(() => [current.value?.action, values.value.day, values.value.project, values.value.authorId, values.value.id],
  () => {
    if (['entry', 'revise'].includes(current.value?.action)) void loadEntryQuota()
  })

function useRecentEntry(row) {
  values.value.day = row.day
  values.value.description = row.description
  values.value.hours = Number(row.hours) || 0
  values.value.expense = row.expense ?? 0
  const stage = (entryCatalog.value?.stages || []).includes(row.stage) ? row.stage : values.value.stage
  values.value.stage = stage
  const availableTasks = (entryCatalog.value?.tasks || []).filter(item => item.stage__name === stage)
  if (availableTasks.some(item => item.name === row.task)) values.value.task = row.task
  else if (availableTasks.length) values.value.task = availableTasks[0].name
  const categories = entryCatalog.value?.expenseCategories || []
  if (categories.some(item => item.code === row.expenseCategory)) values.value.expense_category = row.expenseCategory
  actionDirty.value = true
}

function reportQuery(filters = reportFilters.value) {
  const query = new URLSearchParams()
  for (const key of reportKeys) if (filters[key]) query.set(key, filters[key])
  return query.toString()
}

const pagedCollections = {
  entries: { section: 'timesheets', field: 'entries' },
  budgets: { section: 'budgets', field: 'budgets' },
  costs: { section: 'costs', field: 'costDetails' },
  projects: { section: 'projects', field: 'projects' },
}

function ledgerPageQuery(nextPages = {}) {
  const params = new URLSearchParams({ page: section.value })
  const add = (key, value) => { if (value !== '' && value != null) params.set(key, value) }
  if (section.value === 'timesheets') {
    params.set('entries_page', String(nextPages.entries || 1))
    params.set('entries_size', '20')
    add('queue', queue.value)
    add('project', entryProject.value)
    add('from', entryFrom.value)
    add('to', entryTo.value)
    add('search', search.value.trim())
  } else if (section.value === 'budgets') {
    params.set('budgets_page', String(nextPages.budgets || 1))
    params.set('budgets_size', '20')
    add('status', budgetStatus.value)
    add('search', search.value.trim())
  } else if (section.value === 'costs') {
    params.set('costs_page', String(nextPages.costs || 1))
    params.set('costs_size', '20')
    add('cost', costKind.value)
    add('search', search.value.trim())
  } else if (section.value === 'projects') {
    params.set('projects_page', String(nextPages.projects || 1))
    params.set('projects_size', '20')
    add('search', search.value.trim())
  }
  return params
}

async function loadMoreList(key) {
  const collection = pagedCollections[key]
  const meta = paginationData.value[key]
  if (!collection || !meta?.hasMore || loadingMore.value || section.value !== collection.section) return
  loadingMore.value = true
  error.value = ''
  try {
    const result = await api('ledger/?' + ledgerPageQuery({ [key]: meta.page + 1 }).toString())
    const existing = data.value?.[collection.field] || []
    const seen = new Set(existing.map(row => row.id))
    const incoming = (result[collection.field] || []).filter(row => !seen.has(row.id))
    data.value = {
      ...data.value,
      [collection.field]: [...existing, ...incoming],
      pagination: { ...(data.value?.pagination || {}), [key]: result.pagination?.[key] || meta },
    }
  } catch (failure) {
    error.value = failure.message
  } finally {
    loadingMore.value = false
  }
}

async function load() {
  if (section.value === 'reports') return loadReport(false, routeReportFilters(new URLSearchParams(props.route.search)))
  const sequence = ++loadSequence
  loading.value = true
  error.value = ''
  if (section.value === 'projects' && !canProjectRecords.value) {
    // 没有项目档案权限但可查看企业交付看板的角色，只加载看板数据。
    data.value = { projects: [], entries: [], budgets: [], costDetails: [] }
    loading.value = false
    return
  }
  try {
    if (section.value === 'organization') {
      const payload = await api('organization/')
      if (sequence === loadSequence) organization.value = payload
    } else if (section.value === 'system') {
      const filters = new URLSearchParams({ ...systemFilters.value, before: logPage.value })
      const payload = await api('system/?' + filters)
      if (sequence !== loadSequence) return
      if (!warningDirty.value) warningPercent.value = payload.budgetWarningPercent
      marginPercent.value = payload.monthlyMarginPercent ?? ''
      dailyMinutesLimit.value = payload.dailyMinutesLimit ?? 1440
      monthlyPlanMin.value = payload.monthlyPlanMin ?? 10000
      monthlyPlanMax.value = payload.monthlyPlanMax ?? 50000
      systemData.value = payload
    } else {
      const needsOrganization = section.value === 'projects' && admin.value || section.value === 'costs' && canAccount.value
      const [ledger, org] = await Promise.all([api('ledger/?' + ledgerPageQuery().toString()), needsOrganization ? api('organization/') : null])
      if (sequence !== loadSequence) return
      data.value = ledger
      if (org) organization.value = org
    }
  } catch (failure) {
    if (sequence !== loadSequence) return
    if ([401, 403].includes(failure.status)) {
      data.value = null
      organization.value = null
      systemData.value = null
    }
    error.value = failure.message
  } finally {
    if (sequence === loadSequence) loading.value = false
  }
}

function filterLogs(before = '') {
  logPage.value = before
  load()
}

function syncRouteFilters(searchParams) {
  if (section.value === 'timesheets') {
    const next = searchParams.get('queue') || ''
    queue.value = next === 'post' && !canAccount.value ? '' : next
    entryProject.value = Number(searchParams.get('project')) || ''
    entryFrom.value = searchParams.get('from') || ''
    entryTo.value = searchParams.get('to') || ''
  } else if (section.value === 'organization') {
    const next = searchParams.get('tab') || 'departments'
    const allowed = orgTabs.value.some(([key]) => key === next) ? next : orgTabs.value[0][0]
    setOrgTab(allowed)
  } else if (section.value === 'budgets') {
    budgetStatus.value = searchParams.get('status') || ''
  } else if (section.value === 'costs') {
    costKind.value = searchParams.get('cost') || ''
  }
}

const filterSignature = computed(() => {
  if (section.value === 'timesheets') {
    return ['timesheets', queue.value, entryProject.value, entryFrom.value, entryTo.value, search.value].join('|')
  }
  if (section.value === 'budgets') return ['budgets', budgetStatus.value, search.value].join('|')
  if (section.value === 'costs') return ['costs', costKind.value, search.value].join('|')
  if (section.value === 'projects') return ['projects', search.value].join('|')
  return ''
})

function updateEntryFilters() {
  emit('replace-query', { queue: queue.value, project: entryProject.value, from: entryFrom.value, to: entryTo.value })
}

function selectEntityField(key, value) {
  if (entityAction.value === 'stage' && key === 'project') {
    const selected = organization.value?.projects.find(item => String(item.id) === String(value))
    if (selected?.company) entityValues.value.company = selected.company
    return
  }
  if (entityAction.value !== 'project') return
  if (key === 'company') {
    entityValues.value.department = ''
    entityValues.value.lead = ''
    entityValues.value.alternate = ''
    entityValues.value.costCenter = ''
    entityValues.value.members = []
  }
  if (key === 'lead' && value === String(entityValues.value.alternate)) entityValues.value.alternate = ''
}

function resetEntryFilters() {
  search.value = ''
  queue.value = ''
  entryProject.value = ''
  entryFrom.value = ''
  entryTo.value = ''
  updateEntryFilters()
}

function setOrgTab(key) {
  if (orgTab.value === key) return
  orgSearches.set(orgTab.value, orgSearch.value)
  orgTab.value = key
  orgSearch.value = orgSearches.get(key) || ''
}

function selectOrgTab(key) {
  setOrgTab(key)
  emit('replace-query', { tab: key === 'departments' ? '' : key })
}

function suspendDialogs() {
  if (dialog.value?.open && actionDirty.value) suspendedForm = dialog
  if (entityDialog.value?.open && entityDirty.value) suspendedForm = entityDialog
  for (const modal of [dialog, entityDialog, projectDialog, historyDialog]) modal.value?.close()
}

function discardForm(modal, dirty, busy) {
  if (busy.value || (dirty.value && !window.confirm('放弃尚未保存的内容？'))) return false
  dirty.value = false
  modal.value?.close()
  return true
}

function closeAction() {
  if (discardForm(dialog, actionDirty, saving)) current.value = null
}
function closeEntity() { discardForm(entityDialog, entityDirty, entitySaving) }

function actionFields(action) {
  if (['budget', 'edit-budget', 'revise-budget'].includes(action)) return [['amount', '预算金额（元）', 'money'], ['note', '编制说明', 'text']]
  if (action === 'final-draft') return [['note', '预填写说明', 'textOptional']]
  if (action === 'return-budget') return [['note', '退回原因', 'text']]
  if (action === 'entry' || action === 'revise') return [
    ['day', '发生日期', 'date'], ['stage', '项目阶段', 'stageChoice'], ['task', '任务', 'taskChoice'],
    ['description', '工作内容', 'text'], ['hours', '工时（小时）', 'hours'],
  ]
  if (action === 'review') return [
    ...(admin.value ? [['line', '审核线', 'reviewLine']] : []),
    ['decision', '审核结果', 'decision'], ['note', '审核备注', 'textOptional'],
  ]
  if (action === 'coordinate') return [['note', '协调安排', 'text']]
  if (action === 'allocate') {
    const fields = [['department_id', '成本池部门', 'department'],
      ['start', '开始日期', 'date'], ['end', '结束日期', 'date'], ['amount', '待分摊金额（元）', 'money'],
      ['rule_id', '已配置规则', 'allocationRule']]
    if (!values.value.rule_id) fields.push(['method', '分摊方法', 'allocationMethod'], ['beneficiaries', '指定受益项目', 'beneficiaries'])
    return fields
  }
  return []
}

const actionHelpSteps = computed(() => ({
  entry: ancillaryHelp.intake, revise: ancillaryHelp.intake, allocate: ancillaryHelp.allocation,
  review: pageHelp.reviewEntry, post: pageHelp.postEntry, 'final-draft': ancillaryHelp.closing,
  close: ancillaryHelp.closing, budget: pageHelp.totalBudget, 'revise-budget': pageHelp.totalBudget,
  'edit-budget': pageHelp.totalBudget,
})[current.value?.action])
const actionHelpAnchors = computed(() => ({
  entry: ['[data-tutorial=action-day]', '[data-tutorial=action-description]'],
  revise: ['[data-tutorial=action-day]', '[data-tutorial=action-description]'],
  allocate: ['[data-tutorial=action-department_id]', '[data-tutorial=action-method], [data-tutorial=action-submit]'],
  review: ['[data-tutorial=action-decision]', '[data-tutorial=action-review-policy], [data-tutorial=action-decision]'],
  post: ['[data-tutorial=action-submit]'], budget: ['[data-tutorial=action-amount]'],
  'revise-budget': ['[data-tutorial=action-amount]'], 'edit-budget': ['[data-tutorial=action-amount]'],
  'final-draft': ['[data-tutorial=action-note]', '[data-tutorial=action-submit]'],
  close: ['[data-tutorial=action-close-summary]', '[data-tutorial=action-submit]'],
})[current.value?.action])

const actionTitle = action => ({ budget: '编制预算版本', 'edit-budget': '编辑预算草稿', 'revise-budget': '从历史版本修订预算', 'final-draft': '预填写项目决算', freeze: '冻结预算版本', 'return-budget': '退回预算版本', entry: '填报工时与费用',
  revise: '修改并重新提交', review: '审核投入', coordinate: '协调人员投入', post: '核算并入账',
  'confirm-entry': '确认历史投入归属', allocate: '分摊间接成本', close: '确认项目决算' }[action] || '业务操作')

async function openAction(action, row = null) {
  actionSubmission.clear()
  const recent = action === 'entry' ? recentOwnEntries.value[0] : null
  let projectId = row?.project
  if (!projectId && recent && allProjectRows.value.some(x => x.id === recent.project && x.canEnter)) projectId = recent.project
  if (!projectId) projectId = ['close', 'budget', 'final-draft'].includes(action) && row ? row.id :
    allProjectRows.value.find(x => action === 'budget' ? x.canBudget : x.canEnter)?.id
  current.value = { action, row }
  actionDirty.value = false
  const batch = action === 'allocate' ? row : null
  values.value = {
    project: projectId,
    id: row?.id,
    authorId: row?.authorId,
    note: row?.note || row?.finalDraft?.note || '',
    day: row?.day || recent?.day || today(),
    hours: row ? Number(row.hours) || 0 : 0,
    expense: row?.expense || 0,
    expense_category: row?.expenseCategory || '',
    stage: row?.stage || recent?.stage || '',
    task: row?.task || recent?.task || '',
    description: row?.description || '',
    method: batch?.method || 'hours', reference: batch?.reference || '',
    start: batch?.start || `${currentYear}-01-01`, end: batch?.end || today(), amount: row?.amount ?? batch?.amount ?? '',
    department_id: batch?.department_ref_id || '', rule_id: batch?.rule_version__source_id || '',
    beneficiaries: batch?.beneficiary_ids || [], weights: { ...batch?.weights },
    decision: 'approved', line: row?.reviewLines?.[0],
  }
  dialogError.value = ''
  dialog.value?.showModal()
  if (action === 'final-draft') {
    const opened = current.value
    try {
      const planning = await api('projects/' + projectId + '/planning/')
      if (current.value !== opened) return
      opened.frozenBudgets = planning.frozenBudgets || []
      values.value.budget = planning.finalDraft?.budget ?? opened.frozenBudgets[0]?.id
      values.value.note = planning.finalDraft?.note ?? ''
      if (!planning.canEdit) dialogError.value = '项目已最终决算，预填写为只读。'
      else if (!opened.frozenBudgets.length) dialogError.value = '该项目没有可选的冻结预算版本。'
      else opened.canSaveDraft = true
    } catch (failure) {
      if (current.value === opened) dialogError.value = failure.message
    }
  }
}

async function runAction(action, row) {
  if (saving.value) return
  saving.value = true
  dialogError.value = ''
  let proxyName = ''
  try {
    const payload = action === 'close' ? { project: row.id } : { ...values.value }
    if (action === 'entry' || action === 'revise') {
      payload.expense = payload.expense || 0
      payload.minutes = Math.round((Number(payload.hours) || 0) * 60)
      delete payload.hours
      if (action === 'entry' && props.account?.superuser && values.value.authorId) {
        payload.author = values.value.authorId
        if (proxyMode.value) proxyName = proxyPerson.value?.name || '所选人员'
      }
      delete payload.authorId
    }
    if (action === 'allocate') prepareWeights(payload, payload.department_id)
    if (['budget', 'revise-budget', 'entry'].includes(action) || action === 'allocate' && !row) {
      payload.submissionId = actionSubmission.key(payload)
    }
    const result = action === 'final-draft'
      ? await api('projects/' + row.id + '/planning/final-draft/', { budget: values.value.budget, note: values.value.note || '' })
      : await api(`actions/${action}/`, payload)
    actionDirty.value = false
    dialog.value?.close()
    current.value = null
    const number = action === 'allocate' ? result.reference || row?.reference :
      ['budget', 'revise-budget'].includes(action) ? 'B-' + result.id : action === 'entry' ? '#' + result.id : ''
    const confirmation = result.status === 'pending' ? result.reason === 'zero_weight'
      ? '已保存待分摊批次，当前受益权重为零。' : '已保存待分摊批次，受益范围内含已决算项目。' : '已保存。'
    message.value = proxyName ? `已代 ${proxyName} 保存。 编号 #${result.id}` : number ? confirmation + ' 编号 ' + number : confirmation
    await load()
  } catch (failure) {
    dialogError.value = failure.message
  } finally {
    saving.value = false
  }
}

function prepareWeights(payload, department) {
  const ids = new Set(projectsForPool(department).map(row => row.id))
  payload.beneficiaries = (payload.beneficiaries || []).filter(id => ids.has(id))
  if (payload.method !== 'custom' || payload.rule_id) {
    delete payload.weights
    return
  }
  const selected = new Set(payload.beneficiaries.length ? payload.beneficiaries : ids)
  payload.weights = Object.fromEntries(Object.entries(payload.weights || {}).filter(([id, weight]) =>
    selected.has(Number(id)) && weight !== '' && weight != null))
}

const numberedEntities = { company: '公司编号', department: '部门编号', position: '岗位编号',
  'cost-center': '成本中心编号', 'expense-category': '费用类别编号', staff: '员工编号',
  project: '项目编号', 'allocation-rule': '分摊规则编号' }
const companyDefaultActions = ['department', 'cost-center', 'expense-category', 'staff', 'project']

function openEntity(action, row = null, initial = {}) {
  entitySubmission.clear()
  entityAction.value = action
  entityDirty.value = false
  entityValues.value = {
    ...(row || !companyDefaultActions.includes(action) || !organization.value?.defaultCompanyId ? {} : { company: organization.value.defaultCompanyId }),
    active: true,
    primary: true,
    canReview: true,
    canViewPeople: true,
    canViewRates: false,
    canViewPersonAmounts: false,
    startsOn: today(),
    hourlyRate: '',
    role: 'member',
    members: [], beneficiaries: [], weights: {}, method: 'hours', sortOrder: 0,
    ...(row ? { ...row, id: action === 'staff' ? row.profileId : row.id,
      user: action === 'staff' ? row.id : row.user, company: row.company ?? row.company_id,
      project: row.project ?? row.project_id, department: row.department ?? row.department_id,
      stage: row.stage_id, sortOrder: row.sort_order ?? 0, profile: row.profileId,
      members: row.members || [], weights: { ...row.weights } } : {}),
    ...initial,
  }
  if (action === 'project' && !entityValues.value.ownershipConfirmed) entityValues.value.department = ''
  entityError.value = ''
  entityDialog.value?.showModal()
}

async function saveEntity() {
  if (entitySaving.value) return
  entitySaving.value = true
  entityError.value = ''
  try {
    const payload = { ...entityValues.value }
    if (entityAction.value === 'allocation-rule') prepareWeights(payload, payload.department)
    const createsNumber = !payload.id && (numberedEntities[entityAction.value] || ['stage', 'task'].includes(entityAction.value)) || entityAction.value === 'staff' && !payload.employeeCode
    if (createsNumber) payload.submissionId = entitySubmission.key(payload)
    const result = await api(`organization/actions/${entityAction.value}/`, payload)
    entityDirty.value = false
    entityDialog.value?.close()
    entitySubmission.clear()
    message.value = createsNumber ? '资料已保存。编号 ' + (result.employeeCode || result.code || '#' + result.id) : '资料已保存。'
    await load()
  } catch (failure) {
    entityError.value = failure.message
  } finally {
    entitySaving.value = false
  }
}

async function deleteEntity() {
  if (entitySaving.value || !entityValues.value.id) return
  const reason = window.prompt('请填写撤回原因。仅未生效且未被业务引用的草稿可撤回；已生效档案请使用停用、归档或现有作废流程。')
  if (reason === null) return
  if (!reason.trim()) { entityError.value = '请填写撤回原因。'; return }
  if (!window.confirm('确认撤回或归档该记录？业务编号不会回收，审计记录会保留操作人、时间和原内容。')) return
  entitySaving.value = true
  entityError.value = ''
  try {
    await api(`delete/${entityAction.value}/${entityValues.value.id}/`, { reason: reason.trim() })
    entityDirty.value = false
    entityDialog.value?.close()
    entitySubmission.clear()
    message.value = '记录已撤回或归档，编号保持不复用。'
    await load()
  } catch (failure) {
    entityError.value = failure.message
  } finally {
    entitySaving.value = false
  }
}

async function openProject(row) {
  projectDetail.value = { row, loading: true }
  projectDialog.value?.showModal()
  try {
    const details = await api(`catalog/${row.id}/`)
    if (projectDetail.value?.row.id === row.id) projectDetail.value = { row, details }
  } catch (failure) {
    projectDetail.value = { row, error: failure.message }
  }
}

async function revokeScope(tab, row) {
  const entity = tab === 'departmentScopes' ? 'department-scope' : 'management-scope'
  const reason = window.prompt('请填写撤销授权原因。授权撤销后会保留审计记录。')
  if (reason === null) return
  if (!reason.trim()) { error.value = '请填写撤销原因。'; return }
  if (!window.confirm('确认撤销该授权？该账号将失去对应范围的访问或审核权限。')) return
  try {
    await api(`delete/${entity}/${row.id}/`, { reason: reason.trim() })
    message.value = '授权已撤销。'
    await load()
  } catch (failure) {
    error.value = failure.message
  }
}

async function deleteRecord(entity, row) {
  if (saving.value) return
  const reason = window.prompt('请填写撤回原因。仅未提交、未生效且未被引用的草稿可撤回；已冻结、已入账、已审批的记录请使用冻结、冲销、退回或作废流程。')
  if (reason === null) return
  if (!reason.trim()) { error.value = '请填写撤回原因。'; return }
  if (!window.confirm('确认撤回该记录？业务编号不会回收，审计记录会保留操作人、时间和原内容。')) return
  saving.value = true
  error.value = ''
  try {
    const targetId = entity === 'staff' ? row.profileId : row.id
    if (!targetId) throw new Error('缺少记录编号。')
    await api(`delete/${entity}/${targetId}/`, { reason: reason.trim() })
    if (entity === 'evidence') await loadEvidence(selected.value)
    await load()
    message.value = '记录已撤回或归档，审计记录已保存。'
  } catch (failure) {
    error.value = failure.message
  } finally {
    saving.value = false
  }
}

async function updateDelegatePolicy(event) {
  const value = event.target.checked
  try {
    await api('organization/actions/parameter/', { key: 'project_delegate_review_enabled', value })
    message.value = '审批参数已更新。'
    await load()
  } catch (failure) {
    error.value = failure.message
    event.target.checked = !value
  }
}

async function saveWarningPercent() {
  try {
    await api('organization/actions/parameter/', { key: 'budget_warning_percent', value: warningPercent.value })
    message.value = '预算预警参数已更新。'
    await load()
  } catch (failure) {
    error.value = failure.message
  }
}

async function saveMarginPercent() {
  try {
    await api('organization/actions/parameter/', { key: 'monthly_margin_warning_percent',
      value: marginPercent.value === '' ? null : Number(marginPercent.value) })
    message.value = '月度毛利率警戒线已更新。'
    await load()
  } catch (failure) {
    error.value = failure.message
  }
}

async function saveDailyLimit() {
  try {
    await api('organization/actions/parameter/', { key: 'entry_daily_minutes_limit',
      value: Number(dailyMinutesLimit.value) })
    message.value = '每日工时上限已更新，新的保存、修订、审核和入账校验立即采用该上限。'
    await load()
  } catch (failure) {
    error.value = failure.message
  }
}

async function savePlanLimits() {
  try {
    const parse = value => value === '' || value == null ? null : Number(value)
    await api('organization/actions/parameter/', { key: 'monthly_plan_min_total', value: parse(monthlyPlanMin.value) })
    await api('organization/actions/parameter/', { key: 'monthly_plan_max_total', value: parse(monthlyPlanMax.value) })
    message.value = '月成本计划金额提示区间已更新；低于或高于区间只提示，不阻断保存。'
    await load()
  } catch (failure) {
    error.value = failure.message
  }
}

async function showHistory(kind, id, versionId = null) {
  const sequence = ++historySequence
  historyState.value = { loading: true, rows: [], error: '' }
  historyDialog.value?.showModal()
  try {
    const suffix = versionId ? `${versionId}/` : ''
    const { versions } = await api(`history/${kind}/${id}/${suffix}`)
    if (sequence === historySequence) historyState.value = { loading: false, rows: versions, error: '' }
  } catch (failure) {
    if (sequence === historySequence) historyState.value = { loading: false, rows: [], error: failure.message }
  }
}

async function loadReport(updateUrl = false, filters = reportFilters.value) {
  if (!reportKind.value) return
  const sequence = ++reportSequence
  expandedReportRows.value = new Set()
  const requestedFilters = { ...filters }
  loading.value = true
  error.value = ''
  const selection = { kind: reportKind.value, query: reportQuery(requestedFilters) }
  appliedReport.value = null
  try {
    const payload = await api('reports/' + selection.kind + '/' + (selection.query ? '?' + selection.query : ''))
    if (sequence !== reportSequence) return
    reportData.value = payload
    appliedReport.value = selection
    if (updateUrl) emit('replace-query', requestedFilters)
  } catch (failure) {
    if (sequence !== reportSequence) return
    if (failure.status === 401 || failure.status === 403) reportData.value = null
    error.value = failure.message
  } finally {
    if (sequence === reportSequence) loading.value = false
  }
}

async function exportReport() {
  if (!appliedReport.value) return
  const { kind, query } = appliedReport.value
  try {
    await downloadApi(`reports/${kind}/csv/${query ? `?${query}` : ''}`, `erp-${kind}.csv`)
  } catch (failure) {
    error.value = failure.message
  }
}

function switchReport(event) {
  emit('navigate', '/reports/?kind=' + event.target.value)
  event.target.value = reportKind.value
}

function resetReport() {
  reportFilters.value = routeReportFilters(new URLSearchParams())
  void loadReport(true)
}

const moneyFields = new Set(['cost', 'amount', 'postedAmount', 'pendingAmount', 'budget', 'labor', 'expense', 'allocated', 'final', 'variance', 'hourly_rate'])
const numericFields = new Set([...moneyFields, 'projects', 'hours', 'execution', 'sort_order'])
const rowValue = (row, key) => moneyFields.has(key)
  ? cash(row[key]) : key === 'execution' && row[key] != null ? `${row[key]}%` : row[key] ?? '—'
const organizationTabs = [
  ['departments', '部门', 'department', ['treeName', 'code', 'companyName', 'legacy', 'active']],
  ['companies', '公司', 'company', ['code', 'name', 'active']],
  ['staff', '员工档案', 'staff', ['name', 'username', 'employeeCode', 'role', 'department', 'position', 'active']],
  ['appointments', '任职记录', 'appointment', ['userName', 'departmentName', 'positionName', 'startsOn', 'endsOn', 'primary', 'legacy']],
  ['positions', '岗位', 'position', ['code', 'name', 'active']],
  ['costCenters', '成本中心', 'cost-center', ['code', 'name', 'company_id', 'department_id', 'active']],
  ['projects', '项目档案', 'project', ['code', 'name', 'company', 'departmentName', 'phase', 'leadName', 'archived']],
  ['assignments', '项目成员与角色', 'assignment', ['projectName', 'userName', 'role', 'startsOn', 'endsOn', 'legacy']],
  ['stages', '项目阶段', 'stage', ['name', 'project_id', 'company_id', 'sort_order', 'active']],
  ['tasks', '项目任务', 'task', ['name', 'stage_id', 'project_id', 'active']],
  ['expenseCategories', '费用类别', 'expense-category', ['code', 'name', 'company_id', 'active']],
  ['rates', '有效费率', 'rate', ['userName', 'companyName', 'startsOn', 'endsOn', 'hourly_rate']],
  ['allocationRules', '分摊规则', 'allocation-rule', ['code', 'name', 'department', 'method', 'starts_on', 'ends_on', 'active']],
  ['departmentScopes', '部门授权', 'department-scope', ['profileName', 'departmentName', 'canReview', 'canViewPeople']],
  ['managementScopes', '管理范围', 'management-scope', ['profileName', 'companyName', 'departmentName']],
]
const orgTabs = computed(() => organizationTabs.filter(([key]) => {
  if (key === 'rates') return props.account.canViewRates
  if (key === 'allocationRules') return canAccount.value
  return admin.value || !['managementScopes', 'departmentScopes'].includes(key)
}))
const selectedTab = computed(() => orgTabs.value.find(([key]) => key === orgTab.value) || orgTabs.value[0])
const canEditTab = computed(() => admin.value || canAccount.value && ['allocationRules', 'rates'].includes(selectedTab.value[0]))
const staffAdminUrl = computed(() => new URL('auth/user/', props.adminUrl).href)
const historyLabels = { assignment: '项目分派', budget: '编制预算', freeze: '冻结预算', entry: '首次填报', revise: '退回后重提',
  review: '审核', coordinate: '资源协调', post: '入账', allocate: '执行分摊', retry: '重新计算', recognized: '成本入账',
  close: '确认决算', legacy_baseline: '迁移时基线', created: '新增版本', updated: '更新版本', expired: '结束有效期',
  baseline_generated: '生成月度预算基线',
  'return-budget': '退回预算', 'confirm-entry': '确认发生日归属', confirm_ownership: '确认项目归属' }
const historyFields = { author: '填报人', day: '发生日期', stage: '阶段', task: '任务', description: '工作内容',
  minutes: '工时（分钟）', imported_hours: '导入工时（小时）', expense: '费用', expense_category: '费用类别',
  department_id: '部门编号', company_id: '公司编号', person_id: '人员编号',
  ownership_confirmed: '已确认归属', resource_note: '协调安排', project_review: '项目线审核', resource_review: '部门线审核',
  posted: '已入账', review: '本次审核', frozen: '已冻结', frozen_at: '冻结时间', created_at: '创建时间',
  adjusts_id: '调整基线编号', returned_reason: '退回原因', occurred_on: '发生日期', confirmed_at: '确认时间',
  budget_amount: '冻结预算', difference: '决算差异', note: '说明', basis: '核算依据', costs: '成本明细' }
const historyMoney = new Set([...moneyFields, 'budget_amount', 'difference'])
const historyDates = new Set(['frozen_at', 'created_at', 'confirmed_at'])
const reviewLabels = { pending: '待审核', approved: '通过', returned: '退回' }

function historyValue(key, value) {
  if (value == null || value === '') return '—'
  if (key === 'review') return [value.line === 'project_review' ? '项目线' : '部门线', reviewLabels[value.decision], value.note].filter(Boolean).join(' · ')
  if (key === 'project' && typeof value === 'object') return [value.code, value.name].filter(Boolean).join(' ')
  if (key === 'author') return value.name
  if (key === 'project_review' || key === 'resource_review') return reviewLabels[value] || value
  if (historyMoney.has(key)) return cash(value)
  if (historyDates.has(key)) return dateTime(value)
  return typeof value === 'object' ? '' : orgRowLabel(value)
}

const orgRows = computed(() => {
  const [tab, , , columns] = selectedTab.value
  const rows = organization.value?.[tab] || []
  const term = orgSearch.value.trim().toLowerCase()
  if (term) return rows.filter(row => columns.some(key => String(orgCell(row, key)).toLowerCase().includes(term)))
  if (tab !== 'departments') return rows
  const hidden = new Set()
  return rows.filter(row => {
    if (hidden.has(row.parent) || collapsedDepartments.value.has(row.parent)) {
      hidden.add(row.id)
      return false
    }
    return true
  })
})

function toggleDepartment(id) {
  const expanded = new Set(collapsedDepartments.value)
  if (expanded.has(id)) expanded.delete(id)
  else expanded.add(id)
  collapsedDepartments.value = expanded
}

function orgCell(row, key) {
  const entries = { department: 'departments', department_id: 'departments', company: 'companies',
    company_id: 'companies', position: 'positions', project_id: 'projects', stage_id: 'stages' }
  const value = row[key]
  if (key === 'role') return value === 'delegate' ? '代理审核人' : optionLabel(organization.value?.roles || [], value)
  if (key === 'method') return optionLabel(allocationMethods, value)
  if (key === 'hourly_rate') return cash(value)
  if (key in entries) return organization.value?.[entries[key]]?.find(item => item.id === value)?.name || '—'
  return orgRowLabel(value)
}

const columnLabels = {
  code: '编号', name: '名称', treeName: '组织树', level: '层级', id: '记录编号', company: '公司', company_id: '公司',
  companyName: '公司', parent: '上级部门', parent_id: '上级部门', parentName: '上级部门', role: '角色', department: '部门', department_id: '部门', departmentName: '部门',
  profileName: '账号', canReview: '可审核投入', canViewPeople: '可查看人员投入', archived: '归档', project_id: '项目',
  position: '岗位', positionName: '岗位', costCenter: '成本中心', startsOn: '生效日期', endsOn: '失效日期',
  primary: '主部门任职', legacy: '待确认', userName: '员工', projectName: '项目', project: '项目',
  user: '员工', phase: '阶段', leadName: '负责人', active: '启用', employeeCode: '员工编号',
  hourly_rate: '小时费率（元/小时）', currency: '币种', sort_order: '排序', stage_id: '阶段',
  reference: '单号', method: '分摊规则', amount: '金额', status: '状态', action: '操作', target: '对象',
  actor: '操作人', createdAt: '时间', username: '登录账号', staff: '员工', superuser: '系统管理员',
  cost: '已入账成本', labor: '直接人工', expense: '直接费用', allocated: '间接分摊', hours: '工时（小时）',
  budget: '冻结预算', final: '决算成本', variance: '决算差异', postedAmount: '已入账金额', pendingAmount: '待分摊金额',
}

function orgRowLabel(value) {
  if (value == null) return '—'
  if (typeof value === 'boolean') return value ? '是' : '否'
  return String(value)
}

function organizationMutationFields() {
  const fields = entityForms[entityAction.value]?.[1] || []
  return numberedEntities[entityAction.value] ? fields.filter(([key]) => !['code', 'employeeCode'].includes(key)) : fields
}

const businessRoleName = roleKey => roleKey === 'admin' ? '超级管理员' : systemData.value?.roles?.find(item => item.id === roleKey)?.name || roleKey

async function showFragment() {
  const hash = props.route.hash
  if (!props.active || !['#allocations', '#project-planning', '#revenue-evidence', '#operations-view', '#completion-forecast'].includes(hash)) return
  await nextTick()
  document.getElementById(hash.slice(1))?.scrollIntoView({ block: 'start' })
}

watch(() => props.route.search, (search, previous) => {
  const params = new URLSearchParams(search)
  syncRouteFilters(params)
  if (section.value !== 'reports') return
  const next = routeReportFilters(params)
  const nextQuery = reportQuery(next)
  if (nextQuery === reportQuery(routeReportFilters(new URLSearchParams(previous)))) return
  if (appliedReport.value?.query === nextQuery) return
  reportFilters.value = next
  if (props.active) void loadReport(false, next)
})

let filterReloadTimer
watch(filterSignature, (next, previous) => {
  if (!props.active || !previous || !next || !previous
      || next.split('|')[0] !== previous.split('|')[0]) return
  clearTimeout(filterReloadTimer)
  filterReloadTimer = setTimeout(() => {
    if (!props.active) return
    listLimits.value = { projects: 20, budgets: 20, entries: 20, costs: 20 }
    void load()
  }, 300)
})

syncRouteFilters(query)
watch(() => props.route.hash, showFragment)
watch([() => props.active, () => props.refresh], async ([active], previous) => {
  if (!active) {
    suspendDialogs()
    return
  }
  await load()
  if (!props.active) return
  if (!previous?.[0]) void showFragment()
  if (suspendedForm && (actionDirty.value || entityDirty.value) && !error.value) {
    await nextTick()
    if (props.active) {
      suspendedForm.value?.showModal()
      suspendedForm = null
    }
  }
}, { immediate: true })
</script>

<template>
  <div v-if="error" class="notice role-error" role="alert">{{ error }} <button class="text-button" @click="section === 'reports' ? loadReport(true) : load()">重试</button></div>
  <div v-if="operationMessage" class="notice role-message" role="status">{{ operationMessage }}</div>
  <div v-if="loading && !data && !organization && !systemData && !reportData" class="notice" role="status">正在读取已授权数据…</div>
  <div v-if="currentHelp" class="page-tutorial-bar">
    <PageHelp :title="tutorialTitle" :active="active" :steps="currentHelp" :anchors="tutorialAnchors" :terms="helpTerms[section]" :target="'ledger-' + section + '-help'" />
    <template v-if="section === 'costs' && canAccount">
      <PageHelp title="间接成本分摊" :active="active" :steps="ancillaryHelp.allocation" :anchors="['[data-tutorial=new-allocation]', '[data-tutorial=retry-allocation], [data-tutorial=allocation-evidence]']" />
      <PageHelp title="项目最终决算" :active="active" :steps="ancillaryHelp.closing" :anchors="['[data-tutorial=final-draft], [data-guide=closing-heading]', '[data-tutorial=final-close], [data-guide=closing-heading]']" />
    </template>
  </div>

  <Dashboard v-if="section === 'home' && data" :account="account" :data="data" :active="active" :refresh="refresh" :search="route.search" />

  <template v-else-if="section === 'projects' && data">
    <div class="pms-page pms-projects-hub-head">
      <div class="pms-page-heading"><div><h1 class="pms-title">项目管理</h1><p>{{ canPortfolio ? '统一的项目管理入口：在同一个工作区查看项目档案与财务视图，或切换到企业交付看板跟踪健康、进度、流程与里程碑。' : '查看授权项目的档案、阶段与财务信息。' }}</p></div></div>
      <div v-if="canPortfolio && canProjectRecords" class="pms-tabs-row pms-hub-tabs" role="tablist" aria-label="项目管理视图">
        <button v-if="canProjectRecords" type="button" role="tab" :aria-selected="projectView === 'records'" :class="{ active: projectView === 'records' }" @click="projectView = 'records'">项目档案与财务</button>
        <button v-if="canPortfolio" type="button" role="tab" :aria-selected="projectView === 'portfolio'" :class="{ active: projectView === 'portfolio' }" @click="projectView = 'portfolio'">企业交付看板</button>
      </div>
    </div>
    <DeliveryPortfolio v-if="projectView === 'portfolio'" :route="route" :account="account" :options="deliveryOptions" @options="deliveryOptions = $event" />
    <template v-else>
    <section class="surface ledger-panel">
      <h1 class="sr-only">项目管理</h1>
      <div class="report-filters" aria-label="项目筛选">
        <label>搜索项目<input v-model="search" type="search" data-guide="project-search" placeholder="名称、编号或部门"></label>
        <button v-if="search" class="button" type="button" @click="search = ''"><RotateCcw :size="14" />重置</button>
      </div>
      <div v-if="admin" class="ledger-toolbar">
        <button class="button primary" data-tutorial="new-project" @click="openEntity('project')"><Plus :size="16" />新增项目</button>
        <a class="button" href="/organization/?tab=assignments">任职分派</a><a class="button" href="/organization/?tab=stages">阶段与任务</a>
      </div>
      <div class="table-scroll table-responsive" tabindex="0" role="region" aria-label="项目档案表格"><table>
        <thead><tr><th>项目编号</th><th>项目名称</th><th>公司</th><th>主责部门</th><th>阶段</th><th class="numeric">冻结预算</th><th class="numeric">已入账成本</th><th>状态</th><th>操作</th></tr></thead>
        <tbody><tr v-for="row in visibleProjects" :key="row.id">
          <td class="code" data-label="项目编号">{{ row.code }}</td><td class="cell-primary" data-label="项目名称"><button class="text-button" @click="openProject(row)">{{ row.name }}</button></td><td data-label="公司">{{ row.company }}</td><td data-label="主责部门">{{ row.department }}</td><td data-label="阶段">{{ row.phase || '—' }}</td>
          <td class="numeric" data-label="冻结预算">{{ cash(row.baseline) }}</td><td class="numeric" data-label="已入账成本">{{ cash(row.total) }}</td>
          <td data-label="状态"><span class="status" :data-status="projectStatus(row)">{{ projectStatus(row) }}</span></td>
          <td class="row-actions" data-label="操作"><button v-if="admin && (!row.closed || !row.ownershipConfirmed) && organization" class="button" @click="openEntity('project', organization.projects.find(item => item.id === row.id))">维护</button>
            <a v-if="account.menus.includes('monthly') && (row.canBudget || canAccount)" class="button" :href="'/monthly/?project=' + row.id">月度收支</a><button v-if="row.canBudget" class="button" @click="openAction('budget', row)">编制总额预算</button><button class="button" @click="showHistory('project', row.id)"><History :size="14" />历史</button></td>
        </tr><tr v-if="!filteredProjects.length" class="empty-row"><td colspan="9" class="empty">当前筛选范围内没有项目</td></tr></tbody>
      </table></div>
      <div class="table-footer">共 {{ listTotal('projects', filteredProjects) }} 条<template v-if="listHasMore('projects', filteredProjects, visibleProjects)"> · 已显示 {{ visibleProjects.length }} 条 <button class="text-button" type="button" :disabled="loadingMore" @click="showMoreList('projects', listTotal('projects', filteredProjects))">{{ loadingMore ? '加载中…' : '显示更多' }}</button></template></div>
    </section>
    <ProjectPlanning v-if="canAccount" :active="active" :projects="allProjectRows" :account="account" />
    </template>
  </template>

  <template v-else-if="section === 'budgets' && data">
    <section class="surface ledger-panel">
      <h1 class="sr-only">预算管理</h1>
      <div class="report-filters" aria-label="预算筛选">
        <label>搜索预算<input v-model="search" type="search" placeholder="项目编号、版本或说明"></label>
        <label>版本状态<select data-tutorial="budget-status" v-model="budgetStatus" @change="emit('replace-query', { status: budgetStatus })"><option value="">全部状态</option><option v-for="(label, key) in budgetStates" :key="key" :value="key">{{ label }}</option></select></label>
        <button v-if="search || budgetStatus" class="button" type="button" @click="search = ''; budgetStatus = ''; emit('replace-query', { status: '' })"><RotateCcw :size="14" />重置</button>
      </div>
      <div class="ledger-toolbar"><a class="button" href="/monthly/">月度预算和决算</a></div>
      <div v-if="canCreateBudget" class="ledger-toolbar"><button class="button primary" data-tutorial="total-budget" @click="openAction('budget')"><Plus :size="16" />编制新版本</button></div>
      <div class="table-scroll table-responsive" tabindex="0" role="region" aria-label="预算版本表格"><table>
        <thead><tr><th>版本</th><th>项目</th><th class="numeric">金额</th><th>调整基线</th><th>冻结时间（北京时间）</th><th>说明</th><th>状态</th><th>操作</th></tr></thead>
        <tbody><tr v-for="row in visibleBudgets" :key="row.id">
          <td class="code" data-label="版本">B-{{ row.id }}<p v-if="row.withdrawn" class="quiet">已撤回</p></td><td class="cell-primary" data-label="项目">{{ row.code }}</td><td class="numeric" data-label="金额">{{ cash(row.amount) }}</td><td data-label="调整基线">{{ row.revises ? '修订 B-' + row.revises : row.adjusts ? '冻结基线 B-' + row.adjusts : '—' }}</td><td data-label="冻结时间（北京时间）">{{ dateTime(row.frozenAt) }}</td>
          <td class="text-cell" data-label="说明">{{ row.note }}<p v-if="row.returnedReason" class="quiet">原因 {{ row.returnedReason }}</p></td>
          <td data-label="状态"><span class="status" :data-status="row.withdrawn ? '停用' : budgetStates[budgetState(row)]">{{ row.withdrawn ? '已撤回' : budgetStates[budgetState(row)] }}</span></td>
          <td class="row-actions" data-label="操作"><button v-if="row.canEdit" class="button" @click="openAction('edit-budget', row)">编辑草稿</button><button v-if="row.canRevise" class="button" @click="openAction('revise-budget', row)">从此版本修订</button><template v-if="canAccount && row.canReview"><button class="button" @click="openAction('freeze', row)">冻结</button><button class="button" @click="openAction('return-budget', row)">退回</button></template>
            <button v-if="row.canDelete" class="button button-quiet" @click="deleteRecord('budget', row)">撤回草稿</button><a v-if="row.monthly" class="button" :href="'/monthly/?project=' + row.project">查看月度工作</a><button class="button" data-tutorial="budget-history" @click="showHistory('budget', row.id)"><History :size="14" />版本</button></td>
        </tr><tr v-if="!filteredBudgets.length" class="empty-row"><td colspan="8" class="empty">当前范围内没有预算版本</td></tr></tbody>
      </table></div>
      <div class="table-footer">共 {{ listTotal('budgets', filteredBudgets) }} 条<template v-if="listHasMore('budgets', filteredBudgets, visibleBudgets)"> · 已显示 {{ visibleBudgets.length }} 条 <button class="text-button" type="button" :disabled="loadingMore" @click="showMoreList('budgets', listTotal('budgets', filteredBudgets))">{{ loadingMore ? '加载中…' : '显示更多' }}</button></template></div>
    </section>
  </template>

  <template v-else-if="section === 'timesheets' && data">
    <section class="surface ledger-panel">
      <h1 class="sr-only">工时与费用</h1>
      <div class="report-filters" aria-label="投入筛选">
        <label>搜索<input v-model="search" type="search" placeholder="项目、人员或任务"></label>
        <label>处理状态<select v-model="queue" data-guide="entry-status" @change="updateEntryFilters"><option value="">全部记录</option><option value="review">待我审核</option><option value="returned">待重提</option><option v-if="canAccount" value="post">待入账</option><option value="overtime">当日工时超限</option><option value="ownership">归属待确认</option><option value="posted">已入账</option></select></label>
        <label>项目<select v-model="entryProject" @change="updateEntryFilters"><option value="">全部项目</option><option v-for="[id, code] in entryProjects" :key="id" :value="id">{{ code }}</option></select></label>
        <label>开始日期<input v-model="entryFrom" type="date" @change="updateEntryFilters"></label><label>结束日期<input v-model="entryTo" type="date" @change="updateEntryFilters"></label>
        <button v-if="search || queue || entryProject || entryFrom || entryTo" class="button" type="button" @click="resetEntryFilters"><RotateCcw :size="14" />重置</button>
      </div>
      <div v-if="canCreateEntry" class="ledger-toolbar"><button class="button primary" data-tutorial="new-entry" @click="openAction('entry')"><Plus :size="16" />填报投入</button></div>
      <div class="table-scroll table-responsive" tabindex="0" role="region" aria-label="工时费用台账表格"><table>
        <thead><tr><th>项目</th><th>人员</th><th>发生日期</th><th>阶段 / 任务</th><th>工作内容</th><th>发生日主部门</th><th class="numeric">工时（小时）</th><th class="numeric">预计人工成本</th><th class="numeric">费用</th><th>项目线</th><th>部门线</th><th>状态</th><th>操作</th></tr></thead>
        <tbody><tr v-for="row in visibleEntries" :key="row.id">
          <td class="code cell-primary" data-label="项目">{{ row.projectCode }}</td><td data-label="人员">{{ row.author }}</td><td data-label="发生日期">{{ row.day }}</td><td data-label="阶段 / 任务">{{ row.stage }} / {{ row.task }}</td><td class="text-cell" data-label="工作内容">{{ row.description }}</td>
          <td data-label="发生日主部门">{{ row.department || '—' }} <span v-if="!row.ownershipConfirmed" class="status" data-status="归属待确认">待确认</span></td><td class="numeric" data-label="工时（小时）">{{ row.hours ?? '—' }} <span v-if="row.overDailyLimit" class="status" data-status="超限">当日超限 {{ row.dayExcess ?? (row.dayMinutes / 60 - row.dayLimit / 60).toFixed(2) }} 小时</span></td><td class="numeric" data-label="预计人工成本">{{ cash(row.laborCost) }}</td><td class="numeric" data-label="费用">{{ cash(row.expense) }}</td>
          <td data-label="项目线"><span class="status" :data-status="row.projectReview">{{ row.projectReview }}</span></td><td data-label="部门线"><span v-if="row.resourceReviewRequired" class="status" :data-status="row.resourceReview">{{ row.resourceReview }}</span><span v-else class="status" data-status="无需复核">无需部门复核</span></td>
          <td data-label="状态"><span class="status" :data-status="row.posted ? '已入账' : '待处理'">{{ row.posted ? '已入账' : '待处理' }}</span></td><td class="row-actions" data-label="操作">
            <button v-if="row.edit" class="button" @click="openAction('revise', row)"><Pencil :size="14" />重提</button>
            <button v-if="row.reviewLines?.length" class="button" data-tutorial="entry-review" @click="openAction('review', row)"><ClipboardCheck :size="14" />审核</button>
            <button v-if="row.coordinate" class="button" @click="openAction('coordinate', row)">协调</button>
            <button v-if="row.post" class="button" @click="openAction('post', row)">入账</button>
            <button v-if="row.confirmOwnership" class="button" @click="openAction('confirm-entry', row)">确认归属</button>
            <button v-if="row.canDelete" class="button button-quiet" @click="deleteRecord('entry', row)">撤回草稿</button>
            <button class="button" @click="showHistory('entry', row.id)"><History :size="14" />版本</button>
            <details v-if="row.reviewNotes.length"><summary>审核记录</summary><p v-for="(review, i) in row.reviewNotes" :key="i">{{ review.line === 'project_review' ? '项目线' : '部门线' }}：{{ review.decision === 'approved' ? '通过' : '退回' }} {{ review.note }}</p></details>
          </td>
        </tr><tr v-if="!filteredEntries.length" class="empty-row"><td colspan="13" class="empty">当前范围内没有工时或费用记录</td></tr></tbody>
      </table></div>
      <div class="table-footer">共 {{ listTotal('entries', filteredEntries) }} 条<template v-if="listHasMore('entries', filteredEntries, visibleEntries)"> · 已显示 {{ visibleEntries.length }} 条 <button class="text-button" type="button" :disabled="loadingMore" @click="showMoreList('entries', listTotal('entries', filteredEntries))">{{ loadingMore ? '加载中…' : '显示更多' }}</button></template></div>
    </section>
  </template>

  <template v-else-if="section === 'costs' && data">
    <section class="surface ledger-panel">
      <h1 class="sr-only">财务核算</h1>
      <div class="report-filters" aria-label="已入账成本筛选">
        <label>项目编号<input v-model="search" type="search" placeholder="搜索项目编号"></label>
        <label>成本类别<select v-model="costKind" data-guide="cost-filter" @change="emit('replace-query', { cost: costKind })"><option value="">全部类别</option><option v-for="(label, key) in costKinds" :key="key" :value="key">{{ label }}</option></select></label>
        <button v-if="search || costKind" class="button" type="button" @click="search = ''; costKind = ''; emit('replace-query', { cost: '' })"><RotateCcw :size="14" />重置</button>
      </div>
      <div class="ledger-toolbar"><h2>已入账成本</h2><button v-if="canAccount" class="button primary" data-tutorial="new-allocation" @click="openAction('allocate')"><Plus :size="16" />分摊间接成本</button></div>
      <div class="table-scroll table-responsive" tabindex="0" role="region" aria-label="已入账成本表格"><table>
        <thead><tr><th>项目</th><th>成本类别</th><th>发生日期</th><th class="numeric">金额</th><th>来源</th><th>操作</th></tr></thead>
        <tbody><tr v-for="row in visibleCosts" :key="row.id">
          <td class="code cell-primary" data-label="项目">{{ row.project__code }}<br><small>成本 #{{ row.id }}</small></td><td data-label="成本类别">{{ costKinds[row.kind] }}</td><td data-label="发生日期">{{ row.occurred_on || '—' }}</td><td class="numeric" data-label="金额">{{ cash(row.amount) }}</td>
          <td data-label="来源">{{ row.entry_id ? '投入 #' + row.entry_id : '分摊 #' + row.allocation_id }}</td>
          <td class="row-actions" data-label="操作"><button class="button" @click="showHistory('cost', row.id)"><History :size="14" />依据</button></td>
        </tr><tr v-if="!filteredCosts.length" class="empty-row"><td colspan="6" class="empty">当前范围内没有已入账成本</td></tr></tbody>
      </table></div>
      <div class="table-footer">共 {{ listTotal('costs', filteredCosts) }} 条<template v-if="listHasMore('costs', filteredCosts, visibleCosts)"> · 已显示 {{ visibleCosts.length }} 条 <button class="text-button" type="button" :disabled="loadingMore" @click="showMoreList('costs', listTotal('costs', filteredCosts))">{{ loadingMore ? '加载中…' : '显示更多' }}</button></template></div>
    </section>
    <section v-if="canAccount" id="allocations" class="surface ledger-panel">
      <div class="section-heading"><h2>分摊批次与待办</h2><a href="/organization/?tab=allocationRules">配置分摊规则 <ArrowUpRight :size="15" /></a></div>
      <div class="table-scroll table-responsive" tabindex="0" role="region" aria-label="分摊批次表格"><table>
        <thead><tr><th>来源单号</th><th>成本池部门</th><th class="numeric">金额</th><th>期间</th><th>规则</th><th>状态</th><th>操作</th></tr></thead>
        <tbody><tr v-for="row in data.allocations" :key="row.id">
          <td class="code cell-primary" data-label="来源单号">{{ row.reference }}</td><td data-label="成本池部门">{{ row.department }}</td><td class="numeric" data-label="金额">{{ cash(row.amount) }}</td><td data-label="期间">{{ row.start }} 至 {{ row.end }}</td><td data-label="规则">{{ optionLabel(allocationMethods, row.method) }}</td>
          <td data-label="状态"><span class="status" :data-status="row.status === 'pending' ? '待分摊' : '已入账'">{{ row.status === 'pending' ? '待分摊' : '已入账' }}</span></td>
          <td class="row-actions" data-label="操作"><button v-if="row.status === 'pending'" class="button" data-tutorial="retry-allocation" @click="openAction('allocate', row)">重新分摊</button><button v-if="row.canDelete" class="button button-quiet" @click="deleteRecord('allocation', row)">撤回草稿</button><button class="button" data-tutorial="allocation-evidence" @click="showHistory('allocation', row.id)"><History :size="14" />依据</button></td>
        </tr><tr v-if="!data.allocations?.length" class="empty-row"><td colspan="7" class="empty">当前公司没有分摊批次</td></tr></tbody>
      </table></div>
    </section>
    <section v-if="data.projects?.some(row => 'total' in row)" class="surface ledger-panel">
      <div class="section-heading"><h2 data-guide="closing-heading">项目决算</h2><a v-if="account.reports.includes('final')" href="/final-accounts/">查看决算报表 <ArrowUpRight :size="15" /></a></div>
      <div class="table-scroll table-responsive" tabindex="0" role="region" aria-label="项目决算表格" data-tutorial="closing-table"><table>
        <thead><tr><th>项目</th><th class="numeric">冻结预算</th><th class="numeric">已入账成本</th><th class="numeric">预填写决算</th><th class="numeric">决算差异</th><th>状态</th><th>操作</th></tr></thead>
        <tbody><tr v-for="row in data.projects.filter(item => 'total' in item)" :key="row.id">
          <td class="cell-primary" data-label="项目">{{ row.code }} {{ row.name }}</td><td class="numeric" data-label="冻结预算">{{ cash(row.baseline) }}</td><td class="numeric" data-label="已入账成本">{{ cash(row.total) }}</td><td class="numeric" data-label="预填写决算">{{ cash(row.finalDraft?.amount) }}</td><td class="numeric" data-label="决算差异">{{ cash(row.final?.difference) }}</td>
          <td data-label="状态"><span class="status" :data-status="row.final ? '已决算' : row.finalDraft ? '预填写' : row.baseline == null ? '预算未冻结' : '执行中'">{{ row.final ? '已决算' : row.finalDraft ? '预填写待最终确认' : row.baseline == null ? '预算未冻结' : '执行中' }}</span></td>
          <td class="row-actions" data-label="操作"><template v-if="canAccount && !row.final && row.baseline != null && row.ownershipConfirmed"><button class="button" data-tutorial="final-draft" @click="openAction('final-draft', row)">{{ row.finalDraft ? '更新预填写' : '预填写' }}</button><button v-if="row.finalDraft" class="button" data-tutorial="final-close" @click="openAction('close', row)"><Check :size="14" />最终确认</button></template><button v-if="canAccount && row.finalDraft && !row.final && row.finalDraft.id" class="button button-quiet" @click="deleteRecord('final-draft', { id: row.finalDraft.id })">撤回预填写</button><button v-if="row.final" class="button" @click="showHistory('final', row.final.id)"><History :size="14" />依据</button></td>
        </tr></tbody>
      </table></div>
    </section>
  </template>

  <template v-else-if="section === 'reports'">
    <section class="surface ledger-panel report-panel" :aria-busy="loading">
      <h1 class="sr-only">{{ route.label }}</h1>
      <form class="report-filters" @submit.prevent="loadReport(true)">
        <label>报表<select :value="reportKind" @change="switchReport"><option v-for="[key, label] in allowedReportKinds" :key="key" :value="key">{{ label }}</option></select></label>
        <label v-if="reportData?.filtersAvailable?.companies?.length">公司<select v-model="reportFilters.company"><option value="">全部授权公司</option><option v-for="[id, name] in reportData.filtersAvailable.companies" :key="id" :value="id">{{ name }}</option></select></label>
        <label v-if="reportData?.filtersAvailable?.departments?.length">部门<select v-model="reportFilters.department"><option value="">全部授权部门</option><option v-for="[id, name] in reportData.filtersAvailable.departments" :key="id" :value="id">{{ name }}</option></select></label>
        <label v-if="reportData?.filtersAvailable?.projects?.length">项目<select v-model="reportFilters.project"><option value="">全部授权项目</option><option v-for="[id, code, name] in reportData.filtersAvailable.projects" :key="id" :value="id">{{ code }} {{ name }}</option></select></label>
        <label v-if="reportData?.filtersAvailable?.people?.length">人员<select v-model="reportFilters.person"><option value="">全部授权人员</option><option v-for="[id, name] in reportData.filtersAvailable.people" :key="id" :value="id">{{ name }}</option></select></label>
        <label>年份<input v-model="reportFilters.year" type="number" min="1900" max="9999" placeholder="全部年份" :required="Boolean(reportFilters.month || reportFilters.quarter)"></label>
        <label>月份<select v-model="reportFilters.month" @change="reportFilters.quarter = ''"><option value="">全年 / 自定义期间</option><option v-for="month in 12" :key="month" :value="month">{{ month }} 月</option></select></label>
        <label>季度<select v-model="reportFilters.quarter" @change="reportFilters.month = ''"><option value="">全年 / 自定义期间</option><option value="1">第一季度</option><option value="2">第二季度</option><option value="3">第三季度</option><option value="4">第四季度</option></select></label>
        <label>开始日期<input v-model="reportFilters.from" type="date"></label>
        <label>结束日期<input v-model="reportFilters.to" type="date"></label>
        <div class="filter-actions"><button data-guide="report-apply" class="button primary" type="submit" :disabled="loading"><Search :size="15" />应用筛选</button><button class="button" type="button" :disabled="loading || !reportQuery()" @click="resetReport"><RotateCcw :size="14" />重置</button></div>
      </form>
      <div class="ledger-toolbar">
        <button class="button" type="button" :disabled="!appliedReport || appliedReport.query !== reportQuery()" data-tutorial="report-export" @click="exportReport"><Download :size="15" />导出全量 CSV</button>
        <div v-if="reportData" class="report-totals" aria-label="报表合计"><template v-for="group in reportData.totalGroups || [{ id: 'all', label: '合计', scope: '', values: reportData.totals }]" :key="group.id"><div v-for="(value, key) in group.values" :key="group.id + key" :title="group.scope"><span>{{ group.label }} · {{ columnLabels[key] || key }}</span><strong>{{ key === 'hours' ? value : cash(value) }}</strong></div></template></div>
      </div>
      <p v-if="reportData" class="quiet" role="note">{{ reportData.totalsNote }} CSV 的合计行也按同样口径分组，明细行与合计行通过「记录类型」区分。</p>
      <p v-if="reportData?.laborBreakdownRestricted" class="quiet" role="note">包含可识别个人成本的范围，实际成本金额受逐人金额权限限制。</p>
      <p v-if="reportData?.rateBasisRestricted" class="quiet" role="note">同时具备费率和逐人金额权限时可查看计价工时。</p>
      <div v-if="reportData" class="table-scroll table-responsive" tabindex="0" role="region" :aria-label="route.label + '报表表格'"><table>
        <thead><tr><th v-for="[key, label] in reportsColumns[reportKind]" :key="key" :class="{ numeric: numericFields.has(key) }">{{ label }}</th><th v-if="reportData.sourcesAvailable">来源与审批</th><th v-if="role !== 'management'">历史</th></tr></thead>
        <tbody><tr v-for="(row, index) in reportData.rows" :key="row.id ?? index" :class="{ 'is-expanded': expandedReportRows.has(reportRowKey(index)) }">
          <td v-for="[key, label] in reportsColumns[reportKind]" :key="key" :data-label="label" :class="[{ numeric: numericFields.has(key), code: key === 'code', 'cell-primary': key === reportsHead[reportKind] }, { 'cell-extra': !(reportsPrimary[reportKind] || []).includes(key) }]">
            <span v-if="key === 'status'" class="status" :data-status="rowValue(row, key)">{{ rowValue(row, key) }}</span><template v-else>{{ rowValue(row, key) }}</template>
            <button v-if="key === reportsHead[reportKind] && reportHasExtra" type="button" class="mobile-row-toggle" :aria-expanded="expandedReportRows.has(reportRowKey(index))" @click="toggleReportRow(index)">{{ expandedReportRows.has(reportRowKey(index)) ? '收起字段' : '展开全部字段' }}</button>
          </td>
          <td v-if="reportData.sourcesAvailable" class="drill-cell cell-extra" data-label="来源与审批"><details v-if="row.sources.length">
            <summary>{{ row.sources.length }} 条来源</summary>
            <div v-for="source in row.sources" :key="source.costId" class="source-row">
              <span>成本 #{{ source.costId }} · {{ source.occurredOn || '期间未记录' }}</span><span v-if="source.amount != null">{{ cash(source.amount) }}</span>
              <span v-if="source.projectReview">项目线 {{ source.projectReview }} / 部门线 {{ source.departmentReview }}</span>
              <button v-if="source.canViewEntry" class="text-button" @click="showHistory('entry', source.entryId)">投入审批</button>
              <button v-if="source.canViewAllocation" class="text-button" @click="showHistory('allocation', source.allocationId)">分摊依据</button>
            </div>
          </details><span v-else>—</span></td>
          <td v-if="role !== 'management'" class="row-actions cell-extra" data-label="历史">
            <button v-if="reportKind === 'allocation'" class="button" @click="showHistory('allocation', row.id)"><History :size="14" />历史</button>
            <button v-else-if="reportKind === 'budget' && row.budgetId" class="button" @click="showHistory('budget', row.budgetId)"><History :size="14" />历史</button>
            <button v-else-if="reportKind === 'final' && row.finalId" class="button" @click="showHistory('final', row.finalId)"><History :size="14" />历史</button>
            <button v-else-if="reportKind === 'project'" class="button" @click="showHistory('project', row.id)"><History :size="14" />历史</button><span v-else>—</span>
          </td>
        </tr><tr v-if="!reportData.rows.length" class="empty-row"><td :colspan="reportsColumns[reportKind].length + Number(reportData.sourcesAvailable) + Number(role !== 'management')" class="empty">筛选范围内没有记录</td></tr></tbody>
      </table></div>
      <div v-if="reportData" class="table-footer">共 {{ reportData.rows.length }} 条汇总记录</div>
    </section>
  </template>

  <template v-else-if="section === 'organization' && organization">
    <section class="surface ledger-panel">
      <h1 class="sr-only">组织管理</h1>
      <div class="category-bar" role="group" aria-label="组织管理分类">
        <button v-for="[key, label] in orgTabs" :key="key" class="category-button" type="button" :aria-pressed="orgTab === key" data-guide="org-tab" @click="selectOrgTab(key)">{{ label }}</button>
      </div>
      <div class="report-filters"><label>搜索{{ selectedTab[1] }}<input data-tutorial="org-search" v-model="orgSearch" type="search" placeholder="搜索记录"></label>
        <button v-if="orgSearch" class="button" type="button" @click="orgSearch = ''"><RotateCcw :size="14" />重置</button>
      </div>
      <div v-if="canEditTab || admin && orgTab === 'staff'" class="ledger-toolbar">
        <button v-if="canEditTab" class="button primary" data-tutorial="org-new" @click="openEntity(selectedTab[2])"><Plus :size="15" />新增{{ selectedTab[1] }}</button>
        <a v-if="admin && orgTab === 'staff'" class="button" :href="staffAdminUrl">登录账号 <ArrowUpRight :size="15" /></a>
      </div>
      <div class="table-scroll table-responsive" tabindex="0" role="region" :aria-label="selectedTab[1] + '表格'"><table>
        <thead><tr><th v-for="key in selectedTab[3]" :key="key" :class="{ numeric: numericFields.has(key) }">{{ columnLabels[key] || key }}</th><th v-if="canEditTab || orgTab === 'rates'">操作</th></tr></thead>
        <tbody><tr v-for="row in orgRows" :key="row.id"><td v-for="key in selectedTab[3]" :key="key" :data-label="columnLabels[key] || key" :class="[{ numeric: numericFields.has(key), 'cell-primary': key === selectedTab[3][0] }]">
          <template v-if="key === 'treeName'"><span class="tree-cell" :style="{ paddingInlineStart: `${row.level * 1.15}rem` }"><button v-if="organization.departments.some(item => item.parent === row.id)" class="text-button tree-toggle" :aria-expanded="!collapsedDepartments.has(row.id)" :aria-label="`${collapsedDepartments.has(row.id) ? '展开' : '折叠'}${row.name}`" @click="toggleDepartment(row.id)">{{ collapsedDepartments.has(row.id) ? '▸' : '▾' }}</button><span v-else class="tree-toggle" aria-hidden="true"></span>{{ row.name }}</span></template>
          <span v-else-if="key === 'active'" class="status" :data-status="row.active ? '启用' : '停用'">{{ row.active ? '启用' : '停用' }}</span>
          <template v-else>{{ orgCell(row, key) }}</template>
        </td><td v-if="canEditTab || orgTab === 'rates'" class="row-actions" data-label="操作">
          <button v-if="canEditTab && orgTab !== 'rates' && !(orgTab === 'departments' && row.legacy) && !(orgTab === 'projects' && row.closed && row.ownershipConfirmed)" class="button" @click="openEntity(selectedTab[2], row)"><Pencil :size="14" />维护</button>
          <button v-if="deleteableForRole(selectedTab[2]) && !(orgTab === 'projects' && row.closed) && !(orgTab === 'departments' && row.legacy)" class="button button-quiet" @click="deleteRecord(selectedTab[2], row)">撤回草稿</button>
          <button v-if="orgTab === 'rates' || orgTab === 'allocationRules'" class="button" @click="showHistory(orgTab === 'rates' ? 'rate' : 'allocation_rule', row.id)"><History :size="14" />版本</button>
          <button v-if="admin && ['departmentScopes', 'managementScopes'].includes(orgTab)" class="button" @click="revokeScope(orgTab, row)">撤销</button>
        </td></tr><tr v-if="!orgRows.length" class="empty-row"><td :colspan="selectedTab[3].length + Number(canEditTab || orgTab === 'rates')" class="empty">当前范围内暂无记录</td></tr></tbody>
      </table></div>
      <div class="table-footer">共 {{ orgRows.length }} 条</div>
    </section>
  </template>

  <template v-else-if="section === 'system' && systemData">
    <h1 class="sr-only">系统管理</h1>
    <section class="surface ledger-panel">
      <div class="section-heading"><h2 data-guide="system-users-heading">系统账号和业务角色</h2><a class="button" :href="staffAdminUrl">维护账号 <ArrowUpRight :size="15" /></a></div>
      <div class="table-scroll table-responsive" tabindex="0" role="region" aria-label="系统账号表格" data-tutorial="system-users"><table>
        <thead><tr><th>登录账号</th><th>姓名</th><th>业务角色</th><th>所属公司</th><th>状态</th><th>账号管理</th></tr></thead>
        <tbody><tr v-for="user in systemData.users" :key="user.id">
          <td class="code" data-label="登录账号">{{ user.username }}</td><td class="cell-primary" data-label="姓名">{{ user.name }}</td><td data-label="业务角色">{{ user.superuser ? '系统管理员' : user.role ? businessRoleName(user.role) : '未配置' }}</td><td data-label="所属公司">{{ user.company || '—' }}</td>
          <td data-label="状态"><span class="status" :data-status="user.active ? '启用' : '停用'">{{ user.active ? '启用' : '停用' }}</span></td>
          <td class="row-actions" data-label="账号管理"><a class="button" :href="staffAdminUrl + user.id + '/change/'">账号和密码</a></td>
        </tr><tr v-if="!systemData.users.length" class="empty-row"><td colspan="6" class="empty">当前范围内没有账号</td></tr></tbody>
      </table></div>
      <div class="table-footer">共 {{ systemData.users.length }} 个账号</div>
    </section>
    <section class="surface ledger-panel">
      <div class="section-heading"><h2>菜单和报表角色授权</h2></div>
      <div class="table-scroll table-responsive" tabindex="0" role="region" aria-label="角色授权表格"><table><thead><tr><th>入口</th><th>授权角色</th></tr></thead><tbody>
        <tr v-for="item in systemData.menus" :key="item.id"><td class="cell-primary" data-label="入口">{{ item.id === 'home' ? homeLabel : item.name }}</td><td data-label="授权角色">{{ item.roles.map(businessRoleName).join('、') }}</td></tr>
        <tr v-for="item in systemData.reports" :key="item.id"><td class="cell-primary" data-label="入口">{{ item.name }}</td><td data-label="授权角色">{{ item.roles.map(businessRoleName).join('、') }}</td></tr>
      </tbody></table></div>
    </section>
    <section class="surface ledger-panel">
      <div class="section-heading"><h2>操作权限和字典</h2></div>
      <div class="table-scroll table-responsive" tabindex="0" role="region" aria-label="操作权限表格"><table><thead><tr><th>操作</th><th>授权角色</th></tr></thead><tbody>
        <tr v-for="item in systemData.operations" :key="item.id"><td class="cell-primary" data-label="操作">{{ item.id }}</td><td data-label="授权角色">{{ item.roles.map(businessRoleName).join('、') }}</td></tr>
      </tbody></table></div>
      <div class="ledger-toolbar"><a href="/organization/?tab=stages">项目阶段（{{ systemData.dictionary.projectStages.length }}）</a><a href="/organization/?tab=expenseCategories">费用类别（{{ systemData.dictionary.expenseCategories.length }}）</a></div>
    </section>
    <section class="surface ledger-panel">
      <div class="section-heading"><h2>审批配置和参数</h2></div>
      <dl class="approval-policy"><dt>项目线</dt><dd>{{ systemData.approval.projectLine }}</dd><dt>部门线</dt><dd>{{ systemData.approval.departmentLine }}</dd><dt>自审限制</dt><dd>{{ systemData.approval.selfReviewForbidden ? '启用' : '关闭' }}</dd><dt>双线审批</dt><dd>{{ systemData.approval.bothLinesRequired ? '必需' : '关闭' }}</dd></dl>
      <label class="parameter-toggle"><input type="checkbox" :checked="systemData.approval.delegateEnabled" @change="updateDelegatePolicy">允许有效期内的项目代理人承担项目线审批</label>
      <form class="report-filters" @submit.prevent="saveWarningPercent"><label>预算预警执行比例（%）<input v-model.number="warningPercent" type="number" min="1" max="100" step="1" required></label><button class="button primary" type="submit">保存预警参数</button></form>
      <form class="report-filters" @submit.prevent="saveMarginPercent"><label>月度预算毛利率警戒线（%，留空停用）<input v-model="marginPercent" data-guide="system-settings" type="number" min="0" max="100" step="1"></label><button class="button primary" type="submit">保存毛利率警戒线</button></form>
      <form class="report-filters" @submit.prevent="saveDailyLimit"><label>单人单日工时上限（分钟，60–1440；24 小时 = 1440）<input v-model.number="dailyMinutesLimit" type="number" min="60" max="1440" step="30" required><span class="field-hint">按人员+日期跨项目合计校验，保存、重提、审核和入账统一执行。</span></label><button class="button primary" type="submit">保存每日工时上限</button></form>
      <form class="report-filters" @submit.prevent="savePlanLimits"><label>月成本计划建议下限（元，留空恢复默认）<input v-model.number="monthlyPlanMin" type="number" min="0" step="0.01"></label><label>建议上限（元，留空恢复默认）<input v-model.number="monthlyPlanMax" type="number" min="0" step="0.01"></label><button class="button primary" type="submit">保存月计划提示区间</button><span class="field-hint">仅作软提醒，不阻断小额月份或收尾月份保存。</span></form>
      <div v-if="systemData.testDataWarnings?.length" class="notice role-error" role="alert"><strong>发现疑似未归档的测试项目</strong><p v-for="item in systemData.testDataWarnings" :key="item.id">{{ item.code }} · {{ item.name }}</p><p>请核对合同、冻结预算、投入和成本后，使用 remediation 管理命令归档并保留审计。</p></div>
      <div v-if="systemData.missingRateStaff?.length" class="notice" role="status"><strong>缺少唯一有效费率的人员</strong><p v-for="item in systemData.missingRateStaff" :key="item.user">{{ item.name }}（{{ item.username }}）{{ item.rates > 1 ? '存在重叠费率' : '无当前有效费率' }}</p><p>工时审核入账和按费率预测会被明确拦截；请在「有效费率」中维护，或在修复命令中显式确认默认费率。</p></div>
      <div class="table-scroll table-responsive" tabindex="0" role="region" aria-label="系统参数表格"><table><thead><tr><th>参数</th><th>值</th><th>更新于（北京时间）</th></tr></thead><tbody><tr v-for="item in systemData.parameters" :key="item.key"><td class="cell-primary" data-label="参数">{{ item.label }}</td><td data-label="值">{{ orgRowLabel(item.value) }}</td><td data-label="更新于（北京时间）">{{ dateTime(item.updated_at) }}</td></tr></tbody></table></div>
    </section>
    <section class="surface ledger-panel" data-tutorial="system-log">
      <div class="section-heading"><h2>操作日志与统一审计</h2></div>
      <div class="pms-card-head"><div><p>原有财务 / 运营操作日志不再单独维护第二套列表，已与研发交付协作记录汇合为一个审计时间线。这里保留系统参数与权限配置，统一审计请进入「审计日志」。</p></div></div>
      <a class="button primary" href="/delivery-audit/">打开统一审计日志</a>
    </section>
  </template>

  <p v-else-if="!loading && !error" class="surface empty">此入口没有可显示的数据。</p>

  <dialog ref="dialog" class="detail role-dialog" :aria-labelledby="uid + '-action-title'" @cancel.prevent="closeAction">
    <button type="button" class="icon-button dialog-close" aria-label="关闭操作" :disabled="saving" @click="closeAction"><X :size="19" /></button>
    <template v-if="current"><h2 :id="uid + '-action-title'">{{ actionTitle(current.action) }}</h2>
    <p v-if="['budget', 'revise-budget', 'entry', 'allocate'].includes(current.action)" class="field-hint">
      {{ current.action === 'allocate' ? '分摊单号' : '记录编号' }} · {{ current.action === 'allocate' && current.row ? current.row.reference : current.action === 'allocate' ? '系统自动生成（升序发放）' : '系统自动生成' }}
    </p>
    <PageHelp v-if="actionHelpSteps" :title="actionTitle(current.action)" :active="active" :steps="actionHelpSteps" :anchors="actionHelpAnchors" />
    <p v-if="current.action === 'review'" class="field-hint" data-tutorial="action-review-policy">员工发生日主部门与项目主责部门相同时，只需项目负责人一次审核；跨部门时由项目线和主部门负责人并行复核，两条线完成后由财务入账。</p>
    <form class="role-form"
      @input="actionDirty = true" @change="actionDirty = true" @submit.prevent="runAction(current.action, current.row)">
      <label v-if="['budget', 'entry'].includes(current.action)">项目<select v-model="values.project" required @change="values.expense_category = ''"><option v-for="item in allProjectRows.filter(x => current.action === 'budget' ? x.canBudget : x.canEnter)" :key="item.id" :value="item.id">{{ item.code }} {{ item.name }}</option></select></label>
      <label v-if="account.superuser && current.action === 'entry'" data-tutorial="action-author">人员
        <select v-model="values.authorId" required :disabled="!proxyPeople.length">
          <option v-if="!proxyPeople.length" value="">正在读取可选人员…</option>
          <option v-for="person in proxyPeople" :key="person.id" :value="person.id">{{ proxyPersonLabel(person) }}</option>
        </select>
        <span class="field-hint">仅系统管理员可代员工填报；选择其他人员后将以该员工名义生成投入记录，并校验其在发生日的有效主部门与日额度。</span>
      </label>
      <label v-if="['close', 'final-draft'].includes(current.action)">项目<span>{{ current.row?.code }} {{ current.row?.name }}</span></label>
      <p v-if="current.action === 'final-draft'">预填写金额由已入账成本自动汇总，保存后可重复修改说明或预算基线。</p>
      <template v-if="current.action === 'final-draft'">
        <p>当前已入账成本 {{ cash(current.row?.total) }}。已保存预填金额 {{ cash(current.row?.finalDraft?.amount) }}。</p>
        <label>冻结预算基线<select v-model="values.budget" required :disabled="!current.canSaveDraft">
          <option v-for="budget in current.frozenBudgets || []" :key="budget.id" :value="budget.id">B-{{ budget.id }} · {{ cash(budget.amount) }} · {{ budget.current ? '当前基线' : '历史冻结版本' }}</option>
        </select></label>
        <p v-if="values.budget && current.frozenBudgets?.some(budget => budget.id === values.budget && !budget.current)">可保存历史版本作为预填依据。最终确认前需改用当前冻结基线并重新保存。</p>
      </template>
      <p v-if="current.action === 'close'" data-tutorial="action-close-summary">最终确认将固化已保存的预填写快照并锁定项目财务记录。</p>
      <p v-if="current.action === 'confirm-entry'">根据 {{ current.row.author }} 在 {{ current.row.day }} 的有效任职确认主部门。</p>
      <p v-if="catalogLoading && ['entry', 'revise'].includes(current.action)" role="status">正在读取项目阶段、任务和费用类别…</p>
      <div v-if="['entry', 'revise'].includes(current.action) && (entryQuota || entryQuotaLoading || entryQuotaError)" class="entry-quota" aria-live="polite">
        <p v-if="entryQuotaLoading" role="status">正在计算{{ proxyMode ? '所选人员' : '本人' }}当日跨项目工时额度与有效费率…</p>
        <p v-else-if="entryQuotaError" class="role-error" role="alert">{{ entryQuotaError }}</p>
        <template v-else-if="entryQuota">
          <p><strong>{{ proxyMode && proxyPerson ? proxyPerson.name + ' ' : '' }}当日已填 {{ (entryQuota.usedMinutes / 60).toFixed(2) }} 小时 / 剩余 {{ (entryQuota.remainingMinutes / 60).toFixed(2) }} 小时</strong><span class="field-hint">按人员+日期跨项目共享，每日上限 {{ (entryQuota.limitMinutes / 60).toFixed(2) }} 小时。</span></p>
          <p v-if="entryQuota.overLimit" class="role-error" role="alert">今日历史累计已超出上限 {{ (entryQuota.overMinutes / 60).toFixed(2) }} 小时。请调整或核对已有记录；超限记录在列表中标为“当日超限”。</p>
          <p v-else-if="entryQuotaExceeded" class="role-error" role="alert">本次填 {{ entryHours.toFixed(2) }} 小时后将超出剩余额度 {{ (Math.abs(remainingAfterEntry) / 60).toFixed(2) }} 小时，请减少工时或调整日期。</p>
          <p v-else>本次填入后当日剩余 {{ ((remainingAfterEntry ?? entryQuota.remainingMinutes) / 60).toFixed(2) }} 小时。</p>
          <p v-if="entryQuota.rate">预计人工成本 = {{ entryHours.toFixed(2) }} 小时 × {{ entryQuota.rate.hourlyRate }} 元/小时 = <strong>{{ expectedLaborCost }}</strong>；费率生效期 {{ entryQuota.rate.startsOn }} 至 {{ entryQuota.rate.endsOn || '长期' }}（员工发生日有效费率）。</p>
          <p v-else-if="entryQuota.rateError">{{ entryQuota.rateError }}</p>
          <p v-if="entryQuota.entries.length" class="field-hint">当日已有：<template v-for="(item, index) in entryQuota.entries" :key="item.id">{{ index ? '；' : '' }}{{ item.projectCode }} · {{ item.task }} · {{ item.hours }} 小时</template></p>
        </template>
      </div>
      <div v-if="['entry', 'revise'].includes(current.action) && recentOwnEntries.length && !proxyMode" class="entry-recent" aria-label="复用本人最近记录">
        <span class="field-hint">复用本人最近 5 条记录（复制日期、阶段、任务、工作内容、工时与费用，保留当前项目）：</span>
        <button v-for="row in recentOwnEntries" :key="row.id" type="button" class="button button-quiet" @click="useRecentEntry(row)">{{ row.day }} · {{ row.task }} · {{ row.description.slice(0, 18) }}</button>
      </div>
      <label v-for="[key, label, type] in actionFields(current.action)" :key="key" :data-tutorial="'action-' + key">{{ label }}
        <select v-if="type === 'stageChoice'" v-model="values[key]" required @change="values.task = ''"><option v-for="item in stages" :key="item" :value="item">{{ item }}</option></select>
        <select v-else-if="type === 'taskChoice' && tasks.length" v-model="values[key]" required><option value="">请选择</option><option v-for="item in tasks" :key="item.id" :value="item.name">{{ item.name }}</option></select>
        <input v-else-if="type === 'taskChoice'" v-model="values[key]" required maxlength="120">
        <select v-else-if="type === 'allocationRule'" v-model="values[key]" :disabled="Boolean(current.row)"><option value="">按本次设置分摊</option><option v-for="rule in pinnedRules" :key="rule.id" :value="rule.id">{{ rule.code }} {{ rule.name }}</option></select>
        <select v-else-if="type === 'department'" v-model="values[key]" :disabled="Boolean(current.row?.department_ref_id)" required @change="values.rule_id = ''; values.beneficiaries = []; values.weights = {}"><option value="">请选择</option><option v-for="item in costPools" :key="item.id" :value="item.id">{{ item.companyName }} · {{ item.treeName }}</option></select>
        <select v-else-if="type === 'expenseCategory'" v-model="values[key]" :required="Number(values.expense) > 0 && Boolean(entryCatalog?.expenseCategories.length)"><option value="">{{ entryCatalog?.expenseCategories.length ? '请选择' : '未分类' }}</option><option v-for="item in entryCatalog?.expenseCategories || []" :key="item.id" :value="item.code">{{ item.name }}</option></select>
        <select v-else-if="type === 'allocationMethod'" v-model="values[key]" :disabled="Boolean(current.row)"><option v-for="[id, name] in allocationMethods" :key="id" :value="id">{{ name }}</option></select>
        <select v-else-if="type === 'beneficiaries'" v-model="values[key]" multiple :disabled="Boolean(current.row)"><option v-for="item in projectsForPool(values.department_id)" :key="item.id" :value="item.id">{{ item.code }} {{ item.name }}</option></select>
        <select v-else-if="type === 'decision'" v-model="values[key]" required><option value="approved">通过</option><option value="returned">退回</option></select>
        <select v-else-if="type === 'reviewLine'" v-model="values[key]" required><option v-for="item in current.row.reviewLines" :key="item" :value="item">{{ item === 'project_review' ? '项目线' : '部门线' }}</option></select>
        <textarea v-else-if="type === 'text' && key === 'description'" v-model="values[key]" rows="3" maxlength="300" required></textarea>
        <input v-else v-model="values[key]" :type="type === 'money' || type === 'integer' || type === 'hours' ? 'number' : type === 'textOptional' ? 'text' : type" :step="type === 'money' || type === 'hours' ? '0.01' : undefined" :min="key === 'amount' ? 0.01 : ['money', 'integer', 'hours'].includes(type) ? 0 : key === 'end' ? values.start : undefined" :max="type === 'integer' ? 1440 : type === 'hours' ? 24 : key === 'day' ? today() : undefined" :required="!(type === 'textOptional' && values.decision !== 'returned') && key !== 'expense'" :readonly="current.action === 'allocate' && Boolean(current.row)" :maxlength="key === 'reference' ? 64 : 255">
        <span v-if="actionHelp[key] || (key === 'note' && current.action === 'review')" class="field-hint">{{ actionHelp[key] || '退回时必填原因；通过时可选填备注。最多 255 字。' }}</span>
      </label>
      <details v-if="['entry', 'revise'].includes(current.action)" class="entry-expense" :open="Number(values.expense) > 0">
        <summary>费用（可选，默认折叠；只填工时时无需展开）</summary>
        <div class="entry-expense-fields">
          <label data-tutorial="action-expense">相关费用（元）<input v-model="values.expense" type="number" min="0" step="0.01" inputmode="decimal"><span class="field-hint">{{ actionHelp.expense }}</span></label>
          <label data-tutorial="action-expense_category">费用类别<select v-model="values.expense_category" :required="Number(values.expense) > 0 && Boolean(entryCatalog?.expenseCategories.length)"><option value="">{{ entryCatalog?.expenseCategories.length ? '请选择（金额为零可留空）' : '未分类' }}</option><option v-for="item in entryCatalog?.expenseCategories || []" :key="item.id" :value="item.code">{{ item.name }}</option></select><span class="field-hint">{{ actionHelp.expense_category }}</span></label>
        </div>
      </details>
      <fieldset v-if="current.action === 'allocate' && !values.rule_id && values.method === 'custom'" class="weight-fields">
        <legend>受益权重</legend><label v-for="item in projectsForPool(values.department_id).filter(row => !values.beneficiaries.length || values.beneficiaries.includes(row.id))" :key="item.id">{{ item.code }} {{ item.name }}<input v-model="values.weights[item.id]" type="number" min="0" step="0.00000001" :readonly="Boolean(current.row)"></label>
      </fieldset>
      <p v-if="dialogError" class="role-error" role="alert">{{ dialogError }}</p>
      <div class="dialog-actions"><button class="button" type="button" :disabled="saving" @click="closeAction">取消</button>
        <button class="button primary" type="submit" data-tutorial="action-submit" :disabled="saving || (current.action === 'final-draft' && (!current.canSaveDraft || !values.budget)) || (current.action === 'entry' && account.superuser && !values.authorId) || (['entry', 'revise'].includes(current.action) && (catalogLoading || !entryCatalog || entryQuotaExceeded || entryQuotaLoading))">{{ saving ? '处理中…' : ['freeze', 'close', 'post', 'allocate', 'confirm-entry'].includes(current.action) ? '确认执行' : '保存' }}</button></div>
    </form></template>
  </dialog>

  <dialog ref="entityDialog" class="detail role-dialog" :aria-labelledby="uid + '-entity-title'" @cancel.prevent="closeEntity">
    <button type="button" class="icon-button dialog-close" aria-label="关闭表单" :disabled="entitySaving" @click="closeEntity"><X :size="19" /></button>
    <h2 :id="uid + '-entity-title'">{{ entityValues.id ? '维护' : '新增' }}{{ entityForms[entityAction]?.[0] }}</h2>
    <p v-if="entityAction === 'project'" class="field-hint">{{ entityValues.id ? '修改项目档案或分派。已有项目的公司保持原值，已最终决算的项目仅在待确认历史归属时可补公司与部门。' : '用于建立项目档案和分派。请先确认公司、主责部门和负责人。合同和起止日期由有权人员在 Django 管理后台补齐。' }}</p>
    <p v-if="numberedEntities[entityAction] || ['stage', 'task'].includes(entityAction)" class="field-hint">
      {{ numberedEntities[entityAction] || '系统记录号' }} · {{ entityValues.code || entityValues.employeeCode ||
        (numberedEntities[entityAction] ? entityValues.id && entityAction !== 'staff' ? '无编号' : '系统自动生成（升序发放）' : entityValues.id ? '#' + entityValues.id : '系统自动生成') }}
    </p>
    <PageHelp v-if="entityAction === 'project'" title="项目档案表单" :active="active" :steps="pageHelp.newProject" :anchors="['[data-tutorial=entity-name]', '[data-tutorial=entity-lead]', '[data-tutorial=entity-archived]']" />
    <form class="role-form" @input="entityDirty = true" @change="entityDirty = true" @submit.prevent="saveEntity">
      <label v-for="[key, label, type] in organizationMutationFields()" :key="key" :data-tutorial="'entity-' + key">{{ label }}
        <select v-if="selectTypes.has(type.replace(/Optional$/, ''))" v-model="entityValues[key]" :multiple="type.endsWith('Multi')" :required="!type.endsWith('Optional') && !type.endsWith('Multi')" :disabled="(key === 'user' && Boolean(entityValues.id)) || (entityAction === 'project' && key === 'company' && Boolean(entityValues.id && entityValues.company))" @change="selectEntityField(key, $event.target.value)">
          <option v-if="!type.endsWith('Multi')" value="">{{ type.endsWith('Optional') ? '未选择' : '请选择' }}</option><option v-for="[id, labelText] in entityOptions(type.replace(/Optional$/, ''))" :key="id" :value="id" :disabled="entityAction === 'project' && key === 'alternate' && id === entityValues.lead">{{ labelText }}</option>
        </select>
        <input v-else-if="type === 'checkbox'" v-model="entityValues[key]" type="checkbox">
        <template v-else-if="type === 'phaseOptional'">
          <input v-model="entityValues[key]" :list="uid + '-project-phases'" maxlength="80">
          <datalist :id="uid + '-project-phases'"><option v-for="name in projectPhases" :key="name" :value="name" /></datalist>
        </template>
        <textarea v-else-if="type === 'textareaOptional'" v-model="entityValues[key]" rows="3" maxlength="2000"></textarea>
        <input v-else v-model="entityValues[key]" :type="type === 'money' || type === 'integer' ? 'number' : type.replace(/Optional$/, '')" :step="type === 'money' ? '0.0001' : undefined" :required="!type.endsWith('Optional')" :min="['integer', 'money'].includes(type) ? 0 : undefined" :maxlength="entityAction === 'project' && key === 'code' ? 32 : 120">
        <span v-if="entityAction === 'project' && projectFieldHelp[key]" class="field-hint">{{ projectFieldHelp[key] }}</span>
      </label>
      <fieldset v-if="entityAction === 'allocation-rule' && entityValues.method === 'custom'" class="weight-fields">
        <legend>受益权重</legend><label v-for="item in projectsForPool(entityValues.department).filter(row => !entityValues.beneficiaries.length || entityValues.beneficiaries.includes(row.id))" :key="item.id">{{ item.code }} {{ item.name }}<input v-model="entityValues.weights[item.id]" type="number" min="0" step="0.00000001"></label>
      </fieldset>
      <p v-if="entityError" class="role-error" role="alert">{{ entityError }}</p>
      <div class="dialog-actions"><button v-if="deletableDraft && admin" class="button button-quiet" type="button" :disabled="entitySaving" @click="deleteEntity">撤回草稿</button><button class="button" type="button" :disabled="entitySaving" @click="closeEntity">取消</button><button class="button primary" type="submit" :disabled="entitySaving">{{ entitySaving ? '保存中…' : '保存' }}</button></div>
    </form>
  </dialog>

  <dialog ref="projectDialog" class="detail role-dialog" :aria-labelledby="uid + '-project-title'"><form method="dialog" class="dialog-close"><button class="icon-button" aria-label="关闭项目档案"><X :size="19" /></button></form>
    <template v-if="projectDetail"><h2 :id="uid + '-project-title'">{{ projectDetail.row.code }} {{ projectDetail.row.name }}</h2>
      <dl class="project-details"><dt>主责部门</dt><dd>{{ projectDetail.row.department }}</dd><dt>当前阶段</dt><dd>{{ projectDetail.row.phase || '—' }}</dd><dt>档案说明</dt><dd>{{ projectDetail.row.description || '—' }}</dd></dl>
      <p v-if="projectDetail.loading" role="status">正在读取项目资料…</p><p v-if="projectDetail.error" role="alert">{{ projectDetail.error }}</p>
      <template v-if="projectDetail.details"><h3>项目阶段与任务</h3><dl class="project-details"><template v-for="stage in projectDetail.details.stages" :key="stage"><dt>{{ stage }}</dt><dd>{{ projectDetail.details.tasks.filter(item => item.stage__name === stage).map(item => item.name).join('、') || '—' }}</dd></template></dl></template>
      <div v-if="admin" class="filters"><a href="/organization/?tab=assignments">任职分派</a><a href="/organization/?tab=tasks">维护任务</a></div>
    </template>
  </dialog>

  <dialog ref="historyDialog" class="detail role-dialog history-dialog" :aria-labelledby="uid + '-history-title'"><form method="dialog" class="dialog-close"><button class="icon-button" aria-label="关闭版本"><X :size="19" /></button></form>
    <h2 :id="uid + '-history-title'">业务历史与审批依据</h2><p v-if="historyState?.loading" role="status">正在加载…</p><p v-if="historyState?.error" class="role-error" role="alert">{{ historyState.error }}</p>
    <details v-for="(version, i) in historyState?.rows" :key="version.id" :open="i === 0"><summary>第 {{ version.number }} 版 · {{ historyLabels[version.action] || version.action }} · #{{ version.id }}</summary>
      <p class="quiet version-byline">{{ dateTime(version.created_at) }} · {{ version.actor?.name || '系统迁移' }}</p>
      <dl class="version-fields"><template v-for="(value, key) in version.payload" :key="key">
        <template v-if="historyFields[key] || columnLabels[key]"><dt>{{ historyFields[key] || columnLabels[key] }}</dt><dd>
          {{ historyValue(key, value) }}
          <details v-if="value && typeof value === 'object' && key !== 'review'" class="version-detail"><summary>明细</summary><pre>{{ JSON.stringify(value, null, 2) }}</pre></details>
        </dd></template>
      </template></dl>
      <details class="version-detail"><summary>完整版本记录</summary><pre>{{ JSON.stringify(version.payload, null, 2) }}</pre></details>
    </details>
  </dialog>
</template>
