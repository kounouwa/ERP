<script setup>
import { ArrowUpRight, CalendarDays } from '@lucide/vue'
import { ref, watch } from 'vue'
import { api } from '../erp-api'

const props = defineProps({ account: Object, active: Boolean, refresh: Number, month: String, compact: Boolean })
const result = ref(null)
const error = ref('')
const pending = ref(false)
const retry = ref(0)

function taskUrl(task) {
  return '/monthly/?' + new URLSearchParams({ project: task.project, month: task.month, section: task.section })
}

watch(() => [props.account?.role, props.active, props.refresh, props.month, retry.value], async (_, __, cleanup) => {
  if (!props.active || !props.account?.menus.includes('monthly')) return
  let current = true
  cleanup(() => { current = false })
  error.value = ''
  pending.value = true
  try {
    const data = await api('monthly/tasks/' + (props.month ? '?month=' + encodeURIComponent(props.month) : ''))
    if (current) result.value = data
  } catch (err) {
    if (current) error.value = err.message
  } finally {
    if (current) pending.value = false
  }
}, { immediate: true })
</script>

<template>
  <section v-if="account?.menus.includes('monthly')" class="surface ledger-panel monthly-queue" :aria-busy="pending">
    <div class="section-heading">
      <div><h2><CalendarDays :size="19" /> {{ account.role === 'management' ? '毛利异常待办' : '月度工作待办' }}</h2>
        <p v-if="result">{{ result.month }} {{ account.role === 'management' ? '预算毛利' : '预算 · ' + result.closeMonth + ' 决算' }}</p></div>
      <a v-if="compact" class="button" href="/monthly/" :data-guide="pending ? undefined : 'home-monthly'">打开月度工作 <ArrowUpRight :size="15" /></a>
    </div>
    <p v-if="error" role="alert">{{ error }} <button class="text-button" @click="retry++">重试</button></p>
    <p v-else-if="pending && !result" role="status">正在读取授权待办…</p>
    <p v-else-if="account.role === 'management' && result?.threshold == null">管理员尚未配置毛利率警戒线。</p>
    <p v-else-if="!result?.tasks.length">所选期间暂无待处理工作。</p>
    <ul v-else>
      <li v-for="task in result.tasks" :key="task.project + task.month + task.section">
        <div><strong>{{ task.label }}</strong><span>{{ task.code }} {{ task.name }} · {{ task.month }}</span></div>
        <p>{{ task.reason }}</p><a :href="taskUrl(task)" data-guide="monthly-task" :aria-label="task.label + ' ' + task.code">去处理 <ArrowUpRight :size="15" /></a>
      </li>
    </ul>
  </section>
</template>
