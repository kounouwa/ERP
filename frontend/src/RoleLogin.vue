<script setup>
import { LogIn, UserRound } from '@lucide/vue'
import { onMounted, ref } from 'vue'
import { api } from './erp-api'

const props = defineProps({ roles: Array })
const emit = defineEmits(['signed-in'])
const role = ref('')
const username = ref('')
const password = ref('')
const busy = ref(false)
const error = ref('')
const passwordInput = ref(null)
const adminUrl = import.meta.env.VITE_ERP_ADMIN_URL || '/admin/'
const lanMode = import.meta.env.VITE_ERP_LAN_MODE === '1'
const showAdminLink = lanMode || import.meta.env.VITE_ERP_SHOW_ADMIN_LINK === '1'
const lastLoginKey = 'erp-login-last'

onMounted(() => {
  try {
    const saved = JSON.parse(localStorage.getItem(lastLoginKey) || 'null')
    if (!saved || typeof saved.username !== 'string') return
    username.value = saved.username
    if (typeof saved.role === 'string' && props.roles?.some(([key]) => key === saved.role)) role.value = saved.role
  } catch {
    // Private mode or corrupted storage only skips the prefill.
  }
})

async function submit() {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    const { account } = await api('session/', { role: role.value, username: username.value, password: password.value })
    password.value = ''
    try {
      localStorage.setItem(lastLoginKey, JSON.stringify({ role: role.value, username: username.value.trim() }))
    } catch {
      // Prefill is optional.
    }
    emit('signed-in', account)
  } catch (failure) {
    error.value = failure.message
    password.value = ''
    passwordInput.value?.focus()
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <section class="login-panel">
    <span class="login-mark"><UserRound :size="25" /></span>
    <h1>WD项目成本管理系统登录</h1>
    <form class="role-form" :aria-busy="busy" @submit.prevent="submit">
      <label>登录角色<select v-model="role" required><option value="">请选择角色</option><option v-for="[key, label] in props.roles" :key="key" :value="key">{{ label }}</option></select></label>
      <label>账号<input v-model="username" required maxlength="150" autocomplete="username" autocapitalize="off" spellcheck="false"></label>
      <label>密码<input ref="passwordInput" v-model="password" type="password" required maxlength="256" autocomplete="current-password"></label>
      <p v-if="error" role="alert" class="role-error">{{ error }}</p>
      <button class="button primary" :disabled="busy" type="submit"><LogIn :size="16" />{{ busy ? '登录中…' : '登录' }}</button>
    </form>
    <div class="login-links">
      <a href="/guide/">使用教程</a>
      <a href="/contact/">联系支持</a>
      <a v-if="showAdminLink" class="admin-link" :href="adminUrl">Django 管理后台</a>
    </div>
  </section>
</template>
