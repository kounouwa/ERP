<script setup>
import { Compass, X } from '@lucide/vue'
import { nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { demoCard, endSpotlight, renderSpotlight, spotlightRunning, startSpotlight } from './spotlight'
import { api } from './erp-api'
import { workspaceRoute } from './navigation'
import { guideSteps } from './guide-steps'
import { overview, overviewSpotlights } from './guide-overview'

const props = defineProps({ account: Object, route: Object, navigate: Function, canNavigate: Function })
const trigger = ref(null)
const launching = ref(false)
const directory = ref(null)
const overviewTrigger = ref(null)
const catalog = overview(props.account)
const storageKey = 'erp-guide-shown:' + props.account.username
const roleSteps = guideSteps(props.account).filter(step => !step.page || workspaceRoute(step.page, props.account)?.allowed)

let steps = roleSteps
let overall = false
let active = false
let recorded = props.account.guideSeen
let saving = false
let generation = 0
let stepIndex = -1
let spotlight
let card
let monthlySearch = ''

function elementFor(name) {
  return [...document.querySelectorAll('[data-guide="' + name + '"]')].find(element =>
    element.checkVisibility() && !element.matches(':disabled'))
}

function resolveTarget([name, title, description]) {
  const element = elementFor(name)
  return element && { element, title, description }
}

async function waitForTarget(step, current) {
  const start = performance.now()
  const deadline = start + (overall ? 2500 : 6500)
  while (current === generation && performance.now() < deadline) {
    const ready = step.page !== '/monthly/' || elementFor('monthly-month')
    if (ready) {
      for (const definition of step.targets) {
        const target = resolveTarget(definition)
        if (target) return target
      }
    }
    if (overall && step.fallback && performance.now() - start > 800) {
      const fallback = resolveTarget(step.fallback)
      if (fallback) return fallback
    }
    await new Promise(requestAnimationFrame)
  }
  if (current === generation && step.fallback) return resolveTarget(step.fallback)
}

function closeGuide(restoreFocus = true) {
  generation++
  launching.value = false
  active = false
  const last = spotlight
  spotlight = undefined
  last?.destroy()
  card?.remove()
  card = undefined
  endSpotlight(closeGuide)
  if (restoreFocus) (overall && overviewTrigger.value ? overviewTrigger.value : trigger.value?.closest('details')?.querySelector('summary'))?.focus({ preventScroll: true })
}

async function finish(outcome, { message, buttons }) {
  if (saving) return
  saving = true
  const available = buttons.filter(button => !button.disabled)
  available.forEach(button => { button.disabled = true })
  message.textContent = ''
  try {
    if (!recorded) await api('usage-guide/', { outcome })
    recorded = true
    try { localStorage.setItem(storageKey, '1') } catch { /* The account result has been stored. */ }
    closeGuide()
  } catch {
    message.textContent = '引导状态保存失败，请重试。'
    available.forEach(button => { button.disabled = false })
    available[1]?.focus()
    spotlight?.refresh()
  } finally {
    saving = false
  }
}

async function showStep(index) {
  if (props.route?.page === 'monthly' && props.route.allowed) monthlySearch = props.route.search
  const step = steps[index]
  if (!step) return closeGuide()
  const href = stepLocation(step)
  if (href && props.route.href !== href && !props.canNavigate(href)) {
    if (!spotlight) closeGuide()
    return
  }
  const current = ++generation
  const last = spotlight
  spotlight = undefined
  last?.destroy()
  card?.remove()
  card = undefined
  launching.value = true
  if (href && props.route.href !== href) await props.navigate(href)
  await nextTick()
  let target = await waitForTarget(step, current)
  if (current !== generation) return
  if (!target) {
    const [, title, description] = step.targets[0]
    const root = document.querySelector('.workspace-view:not([style*="display: none"])') || document.querySelector('main')
    card = demoCard(root, title)
    target = { element: card, title, description, note: '当前状态下没有该步骤的操作控件。达到条件后可从本页进入实际操作。' }
  }
  stepIndex = index
  spotlight = renderSpotlight({ target: target.element, title: target.title, description: target.description,
    note: target.note, index, total: steps.length, move: next => { if (!saving) void showStep(next) }, finish,
    dismissed: () => {
      if (!spotlight) return
      if (overall) rememberDismissal()
      closeGuide()
    },
    missing: () => { if (spotlight && !saving) void showStep(index) },
    canDismiss: () => !saving,
  })
  launching.value = false
}

function stepLocation(step) {
  if (!step.page) return ''
  const params = new URLSearchParams(monthlySearch)
  if (step.page === '/monthly/') {
    if (step.section && params.has('project')) params.set('section', step.section)
    return step.page + (params.size ? '?' + params : '')
  }
  if (step.revenue && params.has('project')) {
    const revenue = new URLSearchParams({ revenueProject: params.get('project') })
    if (params.has('month')) revenue.set('revenueMonth', params.get('month'))
    return '/?' + revenue
  }
  return step.page
}

function openDirectory() {
  if (spotlightRunning() || directory.value.open || document.querySelector('dialog[open]')) return
  directory.value.showModal()
}

function rememberDismissal() {
  if (recorded) return
  try { localStorage.setItem(storageKey, '1') } catch { /* Persist through the API when possible. */ }
  void api('usage-guide/', { outcome: 'skipped' }).then(() => { recorded = true }).catch(() => {})
}

function closeDirectory() {
  directory.value.close()
  overviewTrigger.value?.focus({ preventScroll: true })
  rememberDismissal()
}

function followOverview(event, href) {
  if (!props.canNavigate(href)) {
    event.preventDefault()
    return
  }
  if (event.button || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return
  event.preventDefault()
  closeDirectory()
  void props.navigate(href, { focus: true })
}

function startRole() {
  trigger.value.closest('details').open = false
  begin()
}

function begin(useOverview = false) {
  if (active || !props.route) return
  overall = useOverview
  steps = overall ? overviewSpotlights(props.account) : roleSteps
  if (!steps.length || !startSpotlight(closeGuide)) return
  directory.value?.close()
  active = true
  monthlySearch = props.route.page === 'monthly' && props.route.allowed ? props.route.search : ''
  void showStep(0)
  if (!spotlight && !launching.value) closeGuide()
}

function dismissOnEscape(event) {
  if (event.key !== 'Escape' || !active || saving) return
  event.preventDefault()
  event.stopImmediatePropagation()
  if (overall) rememberDismissal()
  closeGuide()
}

watch(() => props.route, (route, previous) => {
  if (!active || !spotlight || route?.href === previous?.href) return
  if (!overall && stepIndex === 0 && route?.page === 'monthly' && steps[1]?.page === '/monthly/') void showStep(1)
  else if (route?.page === 'monthly' && steps[stepIndex]?.page === '/monthly/') void showStep(stepIndex)
  else if (route?.id !== previous?.id || !route?.allowed) closeGuide(false)
})

watch(() => props.route?.page, async page => {
  if (page !== 'home' || recorded) return
  try { if (localStorage.getItem(storageKey)) return } catch { /* The server still records the outcome. */ }
  await nextTick()
  if (directory.value) openDirectory()
}, { immediate: true })

onMounted(() => window.addEventListener('keydown', dismissOnEscape, true))
onUnmounted(() => {
  window.removeEventListener('keydown', dismissOnEscape, true)
  closeGuide(false)
})
</script>

<template>
  <button v-if="route?.page === 'home'" ref="overviewTrigger" class="usage-guide-button" type="button" :aria-busy="launching" @click="openDirectory">
    <Compass :size="16" aria-hidden="true" />总引导
  </button>
  <Teleport to="#user-guide-entry"><button ref="trigger" type="button" @click="startRole">角色引导</button></Teleport>
  <Teleport to="body">
    <dialog ref="directory" class="help-dialog" aria-labelledby="overview-title" @cancel.prevent="closeDirectory">
      <div class="help-dialog-header"><h2 id="overview-title">总引导 · {{ account.roleLabel }}</h2>
        <button class="icon-button" type="button" aria-label="关闭总引导" @click="closeDirectory"><X :size="20" /></button></div>
      <div class="help-dialog-body overview-catalog" tabindex="0" role="region" aria-label="总引导正文">
        <p>从首页查看待办，进入下列页面处理本角色的工作。聚光演示可以直接走完，无需填写或保存业务记录。</p>
        <ol><li v-for="[href, title, description] in catalog.steps" :key="title">
          <a :href="href" @click="followOverview($event, href)">{{ title }}</a><p>{{ description }}</p>
        </li></ol>
        <h3>可用页面</h3>
        <nav aria-label="引导目录"><a v-for="[href, label] in catalog.modules" :key="href" :href="href" @click="followOverview($event, href)">{{ label }}</a></nav>
      </div>
      <div class="help-dialog-footer"><button type="button" class="button" @click="closeDirectory">关闭</button>
        <button type="button" class="button primary" @click="begin(true)">开始聚光演示</button></div>
    </dialog>
  </Teleport>
</template>

<style>
.usage-guide-button { display: inline-flex; align-items: center; flex: none; gap: 5px; min-height: 34px; padding: 2px 8px; border: 1px solid #ffffff75; border-radius: 4px; color: #fff; background: transparent; white-space: nowrap; }
.usage-guide-button:hover { background: #ffffff26; }
@media (max-width: 420px) {
  .usage-guide-button { min-height: 38px; padding-inline: 6px; }
  .usage-guide-button svg { display: none; }
  .identity .brand { flex: none; }
  .header-tools .user-menu .user-name { max-width: 52px; }
}
@media (max-width: 345px) {
  .header-tools .user-menu summary { padding-inline: 4px; gap: 4px; }
}
</style>
