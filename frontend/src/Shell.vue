<script setup>
import { Bell, Building2, ChevronDown, ChevronLeft, ChevronRight, CircleHelp, House, KeyRound, LayoutDashboard, LogOut, Menu, ShieldCheck, UserRound, X } from '@lucide/vue'
import { computed, nextTick, onMounted, onUnmounted, reactive, ref, shallowRef, watch } from 'vue'
import { api } from './erp-api'
import { homeLabel } from './data'
import { accountScope, restoreTabs, storeTabs, workspaceRoute } from './navigation'
import RoleLogin from './RoleLogin.vue'
import UsageGuide from './UsageGuide.vue'
import WorkspaceNav from './WorkspaceNav.vue'
import Contact from './pages/Contact.vue'
import RoleLedger from './pages/RoleLedger.vue'
import MonthlyWorkbench from './pages/MonthlyWorkbench.vue'
import DeliveryWorkspace from './components/DeliveryWorkspace.vue'

const deliveryPages = ['workbench', 'portfolio', 'requirements', 'topics', 'stories', 'iterations',
  'system-versions', 'workflow-templates', 'delivery-audit']

const account = shallowRef(null)
const roles = ref([])
const authError = ref('')
const pending = ref(true)
const signingOut = ref(false)
const route = shallowRef(workspaceRoute(window.location.href, null))
const tabs = ref([])
const visited = ref(new Set())
const views = new Map()
const refresh = ref(0)
const main = ref(null)
const drawer = ref(null)
const drawerOpen = ref(false)
const userMenu = ref(null)
const tabBar = ref(null)
const tabShell = ref(null)
const tabMenu = ref(null)
const tabMenuButton = ref(null)
const tabsMenuOpen = ref(false)
const tabsOverflow = ref(false)
const tabCanLeft = ref(false)
const tabCanRight = ref(false)
let tabResizeObserver = null
const companyName = ref('')
const passwordDialog = ref(null)
const passwordBusy = ref(false)
const passwordError = ref('')
const passwordNotice = ref('')
const passwordForm = reactive({ current: '', next: '', confirm: '' })
const home = { id: 'home', page: 'home', label: homeLabel, href: '/', search: '', hash: '' }
const adminUrl = import.meta.env.VITE_ERP_ADMIN_URL || new URL('/admin/', location.origin).href
const sessionSignal = 'erp-session-change'
const mobile = window.matchMedia('(max-width: 760px)')
const scope = computed(() => accountScope(account.value))
const company = computed(() => companyName.value || (account.value?.company ? '公司 #' + account.value.company :
  account.value?.superuser ? '全部公司' : ''))
const showReviews = computed(() => ['lead', 'resource', 'admin'].includes(account.value?.role) && account.value.menus.includes('timesheets'))
const workspaceTabs = computed(() => [home, ...tabs.value])
const mountedTabs = computed(() => workspaceTabs.value.filter(tab => visited.value.has(tab.id)))

let sessionRequest
let sessionRevision = 0
let focusPage = false
let focusTab = false

function revealActiveTab() {
  const bar = tabBar.value
  const active = bar?.querySelector('[aria-current="page"]')?.parentElement
  if (bar && active) {
    const barRect = bar.getBoundingClientRect()
    const tabRect = active.getBoundingClientRect()
    const margin = 12
    if (tabRect.left < barRect.left) bar.scrollLeft -= barRect.left - tabRect.left + margin
    else if (tabRect.right > barRect.right) bar.scrollLeft += tabRect.right - barRect.right + margin
  }
  updateTabScrollState()
}

function updateTabScrollState() {
  const bar = tabBar.value
  if (!bar) {
    tabsOverflow.value = false
    tabCanLeft.value = false
    tabCanRight.value = false
    return
  }
  const max = Math.max(0, bar.scrollWidth - bar.clientWidth)
  const wasOverflow = tabsOverflow.value
  tabsOverflow.value = max > 1
  tabCanLeft.value = bar.scrollLeft > 1
  tabCanRight.value = bar.scrollLeft < max - 1
  if (tabsOverflow.value && !wasOverflow) nextTick(revealActiveTab)
}

function scrollTabs(direction) {
  const bar = tabBar.value
  if (!bar) return
  const distance = Math.max(180, Math.round(bar.clientWidth * 0.7))
  if (bar.scrollBy) bar.scrollBy({ left: direction * distance, behavior: 'smooth' })
  else bar.scrollLeft += direction * distance
}

function onTabWheel(event) {
  const bar = tabBar.value
  if (!bar || bar.scrollWidth <= bar.clientWidth + 1 || event.ctrlKey) return
  if (Math.abs(event.deltaY) <= Math.abs(event.deltaX)) return
  event.preventDefault()
  const delta = event.deltaMode === 1 ? event.deltaY * 24 : event.deltaY
  bar.scrollLeft += delta
  updateTabScrollState()
}

function closeTabsMenu() {
  tabsMenuOpen.value = false
}

function closeTabFromMenu(tab) {
  closeTabsMenu()
  closeTab(tab)
}

function onTabMenuPointerDown(event) {
  if (tabsMenuOpen.value && tabMenu.value && !tabMenu.value.contains(event.target)) closeTabsMenu()
}

function onTabMenuKeydown(event) {
  if (event.key !== 'Escape' || !tabsMenuOpen.value) return
  closeTabsMenu()
  tabMenuButton.value?.focus()
}

function recordLocation() {
  const next = workspaceRoute(window.location.href, account.value)
  if (!next) return
  const previous = route.value
  route.value = next
  if (account.value && next.allowed) {
    tabsMenuOpen.value = false
    if (next.id !== 'home') {
      const index = tabs.value.findIndex(tab => tab.id === next.id)
      if (index < 0) tabs.value.push(next)
      else if (tabs.value[index].href !== next.href || tabs.value[index].label !== next.label) tabs.value[index] = next
    }
    visited.value.add(next.id)
    storeTabs(account.value, tabs.value)
  }
  document.title = next.label + ' | WD项目成本管理系统'
  if (previous?.id !== next.id || previous?.hash !== next.hash || focusPage || focusTab) {
    const shouldFocus = focusPage
    const shouldFocusTab = focusTab
    focusPage = false
    focusTab = false
    if (!next.hash) window.scrollTo(0, 0)
    nextTick(() => {
      if (shouldFocus) main.value?.focus({ preventScroll: true })
      if (shouldFocusTab) tabBar.value?.querySelector('[aria-current="page"]')?.focus({ preventScroll: true })
      revealActiveTab()
    })
  }
}

async function resolveCompany(user, expectedScope) {
  if (!user?.company) return
  try {
    let name
    if (user.menus.includes('projects')) {
      const ledger = await api('ledger/?page=projects')
      name = ledger.projects?.find(row => row.companyId === user.company)?.company
    } else if (user.reports.includes('company')) {
      const report = await api('reports/company/')
      name = report.filtersAvailable?.companies?.find(([id]) => id === user.company)?.[1]
    }
    if (!name && user.menus.includes('organization') && scope.value === expectedScope) {
      const org = await api('organization/')
      name = org.companies?.find(row => row.id === user.company)?.name
    }
    if (scope.value === expectedScope && name) companyName.value = name
  } catch {
    // The company identifier from the session is available on every page.
  }
}

function applyAccount(next) {
  const changed = scope.value !== accountScope(next)
  if (changed) {
    dismissDrawer()
    if (userMenu.value) userMenu.value.open = false
    const sameRole = next && account.value?.username === next.username && account.value.role === next.role && account.value.company === next.company
    tabs.value = sameRole ? tabs.value.filter(tab => {
      const updated = workspaceRoute(tab.href, next)
      return updated?.allowed && updated.id === tab.id
    }) : next ? restoreTabs(next) : []
    visited.value = new Set()
    views.clear()
    companyName.value = ''
  }
  account.value = next
  if (!next) storeTabs(null, [])
  if (changed) void resolveCompany(next, scope.value)
  recordLocation()
  return changed
}

function verifySession(reloadPage = false) {
  if (signingOut.value) return
  if (sessionRequest) return sessionRequest
  const revision = sessionRevision
  const request = api('session/').then(result => {
    if (revision !== sessionRevision) return
    authError.value = ''
    roles.value = result.roles
    const changed = applyAccount(result.account)
    if (reloadPage && !changed) refresh.value++
  }).catch(() => {
    if (revision === sessionRevision) authError.value = '人员登录服务暂不可用。'
  }).finally(() => {
    if (revision === sessionRevision) pending.value = false
    if (sessionRequest === request) sessionRequest = null
  })
  sessionRequest = request
  return request
}

function announceSessionChange() {
  try {
    localStorage.setItem(sessionSignal, Date.now() + '-' + Math.random())
  } catch {
    // A later focus or navigation still checks the current session.
  }
}

function signIn(user) {
  sessionRevision++
  sessionRequest = null
  authError.value = ''
  applyAccount(user)
  announceSessionChange()
}

function pageIsDirty(id) {
  return views.get(id)?.hasUnsavedChanges?.() || (!account.value && id === 'contact' && publicContact.value?.hasUnsavedChanges())
}

function guideCanNavigate(href) {
  const target = workspaceRoute(href, account.value)
  return Boolean(target?.allowed && (!pageIsDirty(route.value?.id) ||
    window.confirm('切换引导步骤将离开有未保存输入的页面。继续切换？')))
}

const publicContact = ref(null)
const workspaceIsDirty = () => [...views.values()].some(view => view.hasUnsavedChanges?.()) || publicContact.value?.hasUnsavedChanges()

async function signOut() {
  if (signingOut.value || (workspaceIsDirty() && !window.confirm('退出登录会丢弃未保存的内容。确认退出？'))) return
  signingOut.value = true
  sessionRevision++
  sessionRequest = null
  try {
    await api('logout/', {})
    history.replaceState(null, '', '/')
    applyAccount(null)
    authError.value = ''
    announceSessionChange()
  } catch (error) {
    authError.value = error.message
  } finally {
    signingOut.value = false
  }
}

function dismissDrawer() {
  drawer.value?.close()
  drawerOpen.value = false
}

function openPasswordDialog() {
  passwordForm.current = ''
  passwordForm.next = ''
  passwordForm.confirm = ''
  passwordError.value = ''
  passwordNotice.value = ''
  if (userMenu.value) userMenu.value.open = false
  passwordDialog.value?.showModal()
}

function closePasswordDialog() {
  if (passwordBusy.value) return
  passwordDialog.value?.close()
}

async function savePassword() {
  if (passwordBusy.value) return
  passwordError.value = ''
  if (!passwordForm.current || !passwordForm.next || !passwordForm.confirm) {
    passwordError.value = '请完整填写当前密码、新密码和确认密码。'
    return
  }
  if (passwordForm.next !== passwordForm.confirm) {
    passwordError.value = '两次输入的新密码不一致。'
    return
  }
  if (passwordForm.next === passwordForm.current) {
    passwordError.value = '新密码不能与当前密码相同。'
    return
  }
  passwordBusy.value = true
  try {
    await api('password/', { currentPassword: passwordForm.current, newPassword: passwordForm.next })
    passwordForm.current = ''
    passwordForm.next = ''
    passwordForm.confirm = ''
    passwordNotice.value = '密码已修改。当前页面保持登录，其他设备上的登录已失效。'
  } catch (failure) {
    if ([401, 403].includes(failure.status)) closePasswordDialog()
    else passwordError.value = failure.message
  } finally {
    passwordBusy.value = false
  }
}

function openDrawer() {
  drawer.value?.showModal()
  drawerOpen.value = true
}

function moveTo(href, { remember = false, focus = false, replace = false } = {}) {
  const next = workspaceRoute(href, account.value)
  if (!next) return
  const target = remember ? tabs.value.find(tab => tab.id === next.id)?.href || next.href : next.href
  if (!account.value && route.value?.id === 'contact' && target !== route.value.href && pageIsDirty('contact') &&
      !window.confirm('离开联系表单会丢弃未提交的内容。确认离开？')) return
  focusPage = focus
  dismissDrawer()
  tabsMenuOpen.value = false
  if (userMenu.value) userMenu.value.open = false
  if (target !== window.location.pathname + window.location.search + window.location.hash) {
    if (replace) history.replaceState(null, '', target)
    else history.pushState(null, '', target)
  }
  if (account.value) return verifySession()
  recordLocation()
}

function followLink(event) {
  if (userMenu.value?.open && !userMenu.value.contains(event.target)) userMenu.value.open = false
  if (event.defaultPrevented || event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return
  const link = event.target.closest('a[href]')
  if (!link || link.target || link.getAttribute('href').startsWith('#') || link.hasAttribute('download') || !workspaceRoute(link.href, account.value)) return
  event.preventDefault()
  moveTo(link.href, { remember: link.hasAttribute('data-remember-tab'), focus: Boolean(link.closest('[data-workspace-nav]')) })
}

function replaceQuery(id, changes) {
  if (route.value?.id !== id || window.location.href !== new URL(route.value.href, window.location.origin).href) return
  const url = new URL(window.location.href)
  for (const [key, value] of Object.entries(changes)) {
    if (value) url.searchParams.set(key, value)
    else url.searchParams.delete(key)
  }
  if (url.href !== window.location.href) {
    history.replaceState(null, '', url)
    recordLocation()
  }
}

function closeTab(tab) {
  if (!tab) return
  if (pageIsDirty(tab.id) && !window.confirm('关闭页签会丢弃未保存的内容。确认关闭？')) return
  const index = tabs.value.findIndex(item => item.id === tab.id)
  if (index < 0) return
  const neighbor = tabs.value[index - 1] || home
  tabs.value.splice(index, 1)
  visited.value.delete(tab.id)
  storeTabs(account.value, tabs.value)
  if (route.value?.id === tab.id) {
    focusTab = true
    moveTo(neighbor.href, { replace: true })
  } else {
    nextTick(() => tabBar.value?.querySelector('[aria-current="page"]')?.focus())
  }
}

function tabKeys(event) {
  const focused = event.target.closest('a')
  if (!focused) return
  const links = [...tabBar.value.querySelectorAll('a')]
  const index = links.indexOf(focused)
  const order = { ArrowLeft: (index + links.length - 1) % links.length, ArrowRight: (index + 1) % links.length,
    Home: 0, End: links.length - 1 }
  if (event.key in order) {
    event.preventDefault()
    links[order[event.key]].focus()
  } else if (event.key === 'Delete' && index > 0) {
    event.preventDefault()
    closeTab(tabs.value[index - 1])
  }
}

function bindView(id, view) {
  if (view) views.set(id, view)
  else views.delete(id)
}

function onPopState() {
  if (account.value) void verifySession()
  else recordLocation()
}

function onFocus() {
  if (document.visibilityState === 'visible') void verifySession(true)
}

function onPageShow(event) {
  if (event.persisted) onFocus()
}

function onStorage(event) {
  if (event.key !== sessionSignal) return
  sessionRevision++
  sessionRequest = null
  void verifySession(true)
}

function onAccessFailure() {
  if (account.value) void verifySession()
}

function onResize(event) {
  if (!event.matches) dismissDrawer()
  tabsMenuOpen.value = false
  nextTick(revealActiveTab)
}

function onBeforeUnload(event) {
  if (!workspaceIsDirty()) return
  event.preventDefault()
  event.returnValue = true
}

watch(
  () => workspaceTabs.value.map(tab => `${tab.id}:${tab.label}:${tab.href}`).join('|'),
  () => nextTick(revealActiveTab),
)

watch([() => Boolean(account.value), tabBar, tabShell], () => {
  tabResizeObserver?.disconnect()
  tabResizeObserver = null
  if (typeof ResizeObserver !== 'undefined' && tabBar.value) {
    tabResizeObserver = new ResizeObserver(updateTabScrollState)
    tabResizeObserver.observe(tabBar.value)
    if (tabShell.value) tabResizeObserver.observe(tabShell.value)
  }
  nextTick(updateTabScrollState)
}, { flush: 'post' })

onMounted(() => {
  void verifySession()
  window.addEventListener('popstate', onPopState)
  window.addEventListener('focus', onFocus)
  window.addEventListener('pageshow', onPageShow)
  window.addEventListener('storage', onStorage)
  window.addEventListener('beforeunload', onBeforeUnload)
  window.addEventListener('erp-access-changed', onAccessFailure)
  mobile.addEventListener('change', onResize)
  document.addEventListener('pointerdown', onTabMenuPointerDown)
  document.addEventListener('keydown', onTabMenuKeydown)
})

onUnmounted(() => {
  sessionRevision++
  window.removeEventListener('popstate', onPopState)
  window.removeEventListener('focus', onFocus)
  window.removeEventListener('pageshow', onPageShow)
  window.removeEventListener('storage', onStorage)
  window.removeEventListener('beforeunload', onBeforeUnload)
  window.removeEventListener('erp-access-changed', onAccessFailure)
  mobile.removeEventListener('change', onResize)
  document.removeEventListener('pointerdown', onTabMenuPointerDown)
  document.removeEventListener('keydown', onTabMenuKeydown)
  tabResizeObserver?.disconnect()
})
</script>

<template>
  <div class="erp-app" @click="followLink">
    <a href="#workspace" class="skip-link" @click.prevent="main?.focus()">跳到工作区</a>
    <header class="topbar">
      <div class="identity">
        <button v-if="account" class="icon-button mobile-menu" type="button" aria-label="打开导航"
          aria-controls="mobile-navigation" :aria-expanded="drawerOpen" @click="openDrawer"><Menu :size="22" /></button>
        <a class="brand" href="/"><span class="brand-mark" aria-hidden="true"><LayoutDashboard :size="20" /></span><span>WD项目成本管理系统</span></a>
        <span v-if="company" class="topbar-company" :title="company"><Building2 :size="16" /><span>{{ company }}</span></span>
        <span v-if="account?.environment === 'demo'" class="environment-badge" title="当前为独立演示环境，请勿录入真实业务数据">演示环境</span>
        <div class="header-tools">
          <a v-if="showReviews" class="icon-button header-optional" href="/timesheets/?queue=review" aria-label="审批待办" title="审批待办"><Bell :size="18" /></a>
          <a v-if="account" class="icon-button header-optional" href="/contact/" title="联系支持" aria-label="联系支持"><CircleHelp :size="18" /></a>
          <details v-if="account" ref="userMenu" class="user-menu" @keydown.esc.stop="userMenu.open = false; userMenu.querySelector('summary').focus()">
            <summary data-guide="account-menu" :title="account.name + ' · ' + account.roleLabel"><span class="avatar"><UserRound :size="16" /></span>
              <span class="user-name">{{ account.name }}</span><ChevronDown class="user-chevron" :size="14" /></summary>
            <div class="user-options">
              <div class="user-details"><strong>{{ account.name }}</strong><span>{{ account.roleLabel }}</span><span v-if="company">{{ company }}</span></div>
              <div id="user-guide-entry"></div>
              <a href="/guide/">使用教程</a>
              <a v-if="showReviews" href="/timesheets/?queue=review"><Bell :size="16" />审批待办</a>
              <button type="button" @click="openPasswordDialog"><KeyRound :size="16" />修改密码</button>
              <a v-if="account.superuser" :href="adminUrl"><ShieldCheck :size="16" />管理后台</a>
              <a href="/contact/"><CircleHelp :size="16" />联系支持</a>
              <button type="button" :disabled="signingOut" @click="signOut"><LogOut :size="16" />退出登录</button>
            </div>
          </details>
          <UsageGuide v-if="account" :key="scope" :account="account" :route="route" :navigate="moveTo" :can-navigate="guideCanNavigate" />
          <button v-if="account" class="header-signout" type="button" :disabled="signingOut" @click="signOut"><LogOut :size="16" />退出登录</button>
        </div>
      </div>
    </header>

    <dialog v-if="account" ref="passwordDialog" class="detail role-dialog password-dialog" aria-labelledby="password-dialog-title" @cancel.prevent="closePasswordDialog">
      <button type="button" class="icon-button dialog-close" aria-label="关闭修改密码" :disabled="passwordBusy" @click="closePasswordDialog"><X :size="19" /></button>
      <h2 id="password-dialog-title">修改登录密码</h2>
      <form v-if="!passwordNotice" class="role-form" @submit.prevent="savePassword">
        <p class="field-hint">修改成功后当前页面保持登录，其他设备上的登录会失效。</p>
        <label>当前密码<input v-model="passwordForm.current" type="password" required maxlength="256" autocomplete="current-password"></label>
        <label>新密码<input v-model="passwordForm.next" type="password" required minlength="8" maxlength="256" autocomplete="new-password"></label>
        <label>确认新密码<input v-model="passwordForm.confirm" type="password" required minlength="8" maxlength="256" autocomplete="new-password"></label>
        <p class="field-hint">新密码至少 8 位，不能与账号名过于相似，不能是常见弱口令或纯数字。</p>
        <p v-if="passwordError" class="role-error" role="alert">{{ passwordError }}</p>
        <div class="dialog-actions">
          <button type="button" class="button" :disabled="passwordBusy" @click="closePasswordDialog">取消</button>
          <button type="submit" class="button primary" :disabled="passwordBusy">{{ passwordBusy ? '正在保存…' : '保存新密码' }}</button>
        </div>
      </form>
      <template v-else>
        <p class="notice" role="status">{{ passwordNotice }}</p>
        <div class="dialog-actions"><button type="button" class="button primary" @click="closePasswordDialog">完成</button></div>
      </template>
    </dialog>

    <div v-if="account" class="workbench">
      <aside class="sidebar"><WorkspaceNav :account="account" :route="route" id-prefix="sidebar" /></aside>
      <dialog id="mobile-navigation" ref="drawer" class="navigation-drawer" aria-labelledby="drawer-title" @close="drawerOpen = false"
        @cancel.prevent="dismissDrawer" @click.self="dismissDrawer">
        <div class="drawer-body">
          <div class="drawer-heading"><strong id="drawer-title">主导航</strong><button class="icon-button" type="button" aria-label="关闭导航" autofocus @click="dismissDrawer"><X :size="21" /></button></div>
          <WorkspaceNav :account="account" :route="route" id-prefix="drawer" />
        </div>
      </dialog>
      <div class="work-area">
        <nav class="tabbar" aria-label="工作页签">
          <div ref="tabShell" class="tabbar-shell" :class="{ 'can-scroll-left': tabsOverflow && tabCanLeft, 'can-scroll-right': tabsOverflow && tabCanRight }">
            <button v-show="tabsOverflow" class="tabbar-scroll tabbar-scroll-left" type="button" aria-label="向左滚动页签"
              title="向左滚动页签" :disabled="!tabCanLeft" @click="scrollTabs(-1)"><ChevronLeft :size="18" /></button>
            <ul ref="tabBar" class="workspace-tabs" @keydown="tabKeys" @scroll.passive="updateTabScrollState" @wheel="onTabWheel">
              <li v-for="tab in workspaceTabs" :key="tab.id" :class="{ 'current-tab': tab.id === route?.id && route.allowed }">
                <a :href="tab.href" :data-guide="tab.id === 'home' ? 'home-tab' : undefined" :aria-current="tab.id === route?.id && route.allowed ? 'page' : undefined">
                  <House v-if="tab.id === 'home'" :size="15" />{{ tab.label }}
                </a>
                <button v-if="tab.id !== 'home'" type="button" class="tab-close" :aria-label="'关闭' + tab.label + '页签'"
                  :title="'关闭' + tab.label + '页签'" @click="closeTab(tab)"><X :size="14" /></button>
              </li>
            </ul>
            <button v-show="tabsOverflow" class="tabbar-scroll tabbar-scroll-right" type="button" aria-label="向右滚动页签"
              title="向右滚动页签" :disabled="!tabCanRight" @click="scrollTabs(1)"><ChevronRight :size="18" /></button>
            <div v-if="workspaceTabs.length > 1" ref="tabMenu" class="tab-more">
              <button ref="tabMenuButton" type="button" class="tab-more-button" :aria-expanded="tabsMenuOpen" aria-haspopup="menu"
                aria-controls="all-tabs-menu" :aria-label="'全部页签，共 ' + workspaceTabs.length + ' 个'" @click="tabsMenuOpen = !tabsMenuOpen">
                <ChevronDown :size="16" /><span>全部页签</span><em>{{ workspaceTabs.length }}</em>
              </button>
              <div v-if="tabsMenuOpen" id="all-tabs-menu" class="tab-more-menu" role="menu" aria-label="全部页签">
                <p class="tab-more-title">工作页签</p>
                <ul>
                  <li v-for="tab in workspaceTabs" :key="tab.id">
                    <a role="menuitem" :href="tab.href" :aria-current="tab.id === route?.id && route.allowed ? 'page' : undefined"
                      @click="tabsMenuOpen = false">
                      <House v-if="tab.id === 'home'" :size="14" /><span>{{ tab.label }}</span>
                    </a>
                    <button v-if="tab.id !== 'home'" type="button" class="tab-more-close" :aria-label="'关闭' + tab.label + '页签'"
                      :title="'关闭' + tab.label + '页签'" @click="closeTabFromMenu(tab)"><X :size="13" /></button>
                  </li>
                </ul>
              </div>
            </div>
          </div>
        </nav>

        <main id="workspace" ref="main" class="workspace" tabindex="-1">
          <div v-if="authError" class="notice role-error" role="alert">{{ authError }} <button class="text-button" @click="verifySession(true)">重试</button></div>
          <div v-if="!route?.allowed" class="surface workspace-denied">
            <h1>当前角色无此页面权限</h1><a class="button primary" href="/">返回{{ homeLabel }}</a>
          </div>
          <div v-for="tab in mountedTabs" v-show="route?.allowed && route.id === tab.id" :key="scope + tab.id" class="workspace-view">
            <Contact v-if="tab.page === 'contact'" :active="route?.id === tab.id" :ref="view => bindView(tab.id, view)" />
            <DeliveryWorkspace v-else-if="deliveryPages.includes(tab.page)" :route="tab" :account="account"
              :active="route?.allowed && route.id === tab.id" />
            <MonthlyWorkbench v-else-if="tab.page === 'monthly'" :ref="view => bindView(tab.id, view)"
              :route="tab" :account="account" :active="route?.allowed && route.id === tab.id" :refresh="refresh" />
            <RoleLedger v-else :ref="view => bindView(tab.id, view)" :route="tab.id === 'home' && route?.id === 'home' ? route : tab" :account="account" :admin-url="adminUrl"
              :active="route?.allowed && route.id === tab.id" :refresh="refresh"
              @navigate="moveTo($event, { remember: true })" @replace-query="replaceQuery(tab.id, $event)" />
          </div>
        </main>
      </div>
    </div>

    <main v-else id="workspace" ref="main" class="workspace public-workspace" :class="{ 'login-workspace': route?.page !== 'contact' }" tabindex="-1">
      <Contact v-if="route?.page === 'contact'" ref="publicContact" />
      <p v-else-if="pending" class="login-panel" role="status">正在检查登录状态…</p>
      <div v-else-if="authError" class="login-panel"><p class="role-error" role="alert">{{ authError }}</p><button class="button" @click="verifySession()">重试</button></div>
      <RoleLogin v-else :roles="roles" @signed-in="signIn" />
    </main>
  </div>
</template>
