<script setup>
import { LogIn } from '@lucide/vue'
import { onMounted, ref } from 'vue'
import { api } from './erp-api'

const props = defineProps({ roles: Array })
const emit = defineEmits(['signed-in'])
const panel = ref(null)
const role = ref('')
const username = ref('')
const password = ref('')
const busy = ref(false)
const error = ref('')
const adminUrl = import.meta.env.VITE_ERP_ADMIN_URL || 'http://127.0.0.1:8010/admin/'

onMounted(() => {
  const url = new URL(window.location.href)
  if (url.searchParams.get('role_login') === '1') {
    url.searchParams.delete('role_login')
    window.history.replaceState(null, '', url)
    panel.value.showModal()
  }
})

async function submit() {
  busy.value = true
  error.value = ''
  try {
    const { account } = await api('session/', { role: role.value, username: username.value, password: password.value })
    password.value = ''
    panel.value.close()
    emit('signed-in', account)
  } catch (failure) {
    error.value = failure.message
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <button class="button" type="button" @click="panel.showModal()"><LogIn :size="16" />人员登录</button>
  <dialog ref="panel" class="detail role-dialog" @close="password = ''; error = ''">
    <form method="dialog"><button class="button" aria-label="关闭登录">关闭</button></form>
    <h2>人员登录</h2>
    <form class="role-form" @submit.prevent="submit">
      <label>登录角色<select v-model="role" required><option value="">请选择角色</option><option v-for="[key, label] in props.roles" :key="key" :value="key">{{ label }}</option></select></label>
      <label>账号<input v-model="username" required maxlength="150" autocomplete="username"></label>
      <label>密码<input v-model="password" type="password" required maxlength="256" autocomplete="current-password"></label>
      <p v-if="error" role="alert" class="role-error">{{ error }}</p>
      <button class="button primary" :disabled="busy" type="submit">登录</button>
    </form>
    <a class="admin-link" :href="adminUrl">超级管理员登录</a>
  </dialog>
</template>
