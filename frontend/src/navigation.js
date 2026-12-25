import { nav } from './data'

export const reportKinds = [
  ['company', '公司综合'], ['department', '部门成本'], ['project', '项目成本'], ['budget', '预算执行'],
  ['person', '人员工时成本'], ['expense', '费用统计'], ['allocation', '分摊明细'], ['final', '项目决算'],
]

const paths = [...nav, ['final-accounts', '/final-accounts/', '项目决算']]
const storageKey = 'erp-workspace-tabs'

export function workspaceRoute(href, account) {
  const url = new URL(href, window.location.origin)
  if (url.origin !== window.location.origin) return null
  const base = url.pathname.replace(/\/index\.html$/, '/')
  const pathname = base.endsWith('/') ? base : base + '/'
  const entry = paths.find(([, path]) => path === pathname)
  if (!entry) return null
  const [page, , title] = entry
  const isReport = page === 'reports' || page === 'final-accounts'
  const defaultReport = reportKinds.find(([kind]) => account?.reports?.includes(kind))?.[0]
  const report = page === 'final-accounts' ? 'final' : isReport ? url.searchParams.get('kind') || defaultReport : undefined
  const menu = isReport ? 'reports' : page
  const deliveryPortfolio = page === 'projects' && Boolean(account?.menus?.includes('portfolio'))
  return {
    id: isReport ? 'report:' + (report || '') : page,
    page: menu,
    label: reportKinds.find(([kind]) => kind === report)?.[1] || title,
    href: url.pathname + url.search + url.hash,
    search: url.search,
    hash: url.hash,
    report,
    allowed: page === 'contact' || Boolean((account?.menus?.includes(menu) || deliveryPortfolio) && (!isReport || account.reports?.includes(report))),
  }
}

export function accountScope(account) {
  return account && JSON.stringify([account.username, account.role, account.company, account.superuser,
    account.canViewRates, account.canViewPersonAmounts, [...account.menus].sort(), [...account.reports].sort()])
}

export function restoreTabs(account) {
  try {
    const saved = JSON.parse(sessionStorage.getItem(storageKey))
    if (saved?.scope !== accountScope(account) || !Array.isArray(saved.urls)) return []
    const routes = saved.urls.filter(url => typeof url === 'string').map(url => workspaceRoute(url, account))
    return [...new Map(routes.filter(route => route?.allowed && route.id !== 'home').map(route => [route.id, route])).values()]
  } catch {
    return []
  }
}

export function storeTabs(account, tabs) {
  try {
    if (account) sessionStorage.setItem(storageKey, JSON.stringify({ scope: accountScope(account), urls: tabs.map(tab => tab.href) }))
    else sessionStorage.removeItem(storageKey)
  } catch {
    // The current workspace remains usable when browser storage is unavailable.
  }
}
