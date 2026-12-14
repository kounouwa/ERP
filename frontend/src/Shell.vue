<script setup>
import { Bell, Building2, CircleHelp, LogOut, Menu, X } from '@lucide/vue'
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { nav } from './data'
import { api } from './erp-api'
import RoleLogin from './RoleLogin.vue'
import RoleLedger from './pages/RoleLedger.vue'

defineProps({ page: Object, active: String })
const menu = ref(false)
const account = ref(null)
const roles = ref([])
const stages = ref([])
const authError = ref('')
const pending = ref(true)
const adminUrl = import.meta.env.VITE_ERP_ADMIN_URL || 'http://127.0.0.1:8010/admin/'
const limits = { member: ['home', 'projects', 'timesheets', 'contact'], management: ['home', 'contact'] }
const links = computed(() => nav.filter(([key]) => !limits[account.value?.role] || limits[account.value.role].includes(key)))
async function restoreSession() {
  pending.value = true
  authError.value = ''
  try {
    const result = await api('session/')
    account.value = result.account
    roles.value = result.roles
    stages.value = result.stages
  } catch {
    authError.value = '人员登录服务暂不可用。'
  } finally {
    pending.value = false
  }
}
function expireSession() {
  account.value = null
  menu.value = false
}
onMounted(() => {
  restoreSession()
  window.addEventListener('erp-session-expired', expireSession)
})
onUnmounted(() => window.removeEventListener('erp-session-expired', expireSession))

async function signOut() {
  try {
    await api('logout/', {})
    expireSession()
    authError.value = ''
  } catch (error) {
    authError.value = error.message
  }
}
</script>

<template>
  <header class="topbar">
    <div class="shell">
      <div class="identity">
        <a class="brand" href="/">
          <span class="brand-mark"><Building2 :size="20" /></span>
          <span>项目财务工作台<small>FINANCE OPERATIONS</small></span>
        </a>
        <div v-if="account" class="header-tools">
          <a class="icon-button" href="/contact/" title="联系支持" aria-label="联系支持"><CircleHelp :size="19" /></a>
          <a v-if="account?.role !== 'management'" class="icon-button notification" href="/timesheets/" title="审批待办" aria-label="审批待办"><Bell :size="19" /></a>
          <template v-if="account">
            <span class="signed-role">{{ account.name }} · {{ account.roleLabel }}</span>
            <button class="icon-button" type="button" aria-label="退出登录" title="退出登录" @click="signOut"><LogOut :size="19" /></button>
          </template>
          <a v-if="account.superuser" class="icon-button admin-shortcut" :href="adminUrl" title="管理后台" aria-label="管理后台"><Building2 :size="19" /></a>
          <button class="icon-button mobile-menu" type="button" :aria-expanded="menu"
                  :aria-label="menu ? '关闭导航' : '打开导航'" @click="menu = !menu">
            <X v-if="menu" :size="22" /><Menu v-else :size="22" />
          </button>
        </div>
      </div>
      <nav v-if="account" class="nav" :class="{ open: menu }" aria-label="主导航">
        <a v-for="[key, href, label] in links" :key="key" :href="href"
           :aria-current="key === active ? 'page' : undefined">{{ label }}</a>
      </nav>
    </div>
  </header>
  <main class="shell workspace">
    <p v-if="pending" role="status">正在检查登录状态…</p>
    <div v-else-if="authError && !account" class="login-panel"><p class="role-error" role="alert">{{ authError }}</p><button class="button" @click="restoreSession">重试</button></div>
    <RoleLogin v-else-if="!account" :roles="roles" @signed-in="account = $event" />
    <p v-if="account && authError" class="role-error" role="alert">{{ authError }}</p>
    <RoleLedger v-if="account && active !== 'contact' && links.some(([key]) => key === active)"
      :key="account.username" :account="account" :stages="stages" :page-key="active" />
    <p v-else-if="account?.role && active !== 'contact'" role="status">当前角色无此页面权限。<a href="/">返回工作台</a></p>
    <component v-else-if="account && active === 'contact'" :is="page" />
  </main>
</template>
