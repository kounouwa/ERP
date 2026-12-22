<script setup>
import { Compass } from '@lucide/vue'
import { nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { driver } from 'driver.js'
import { api } from './erp-api'
import { workspaceRoute } from './navigation'
import { guideSteps } from './guide-steps'
import 'driver.js/dist/driver.css'

const props = defineProps({ account: Object, route: Object, navigate: Function, canNavigate: Function })
const trigger = ref(null)
const launching = ref(false)
const storageKey = 'erp-guide-shown:' + props.account.username
const steps = guideSteps(props.account).filter(step => !step.page || workspaceRoute(step.page, props.account)?.allowed)

let active = false
let recorded = props.account.guideSeen
let saving = false
let generation = 0
let stepIndex = -1
let spotlight
let monthlySearch = ''

function elementFor(name) {
  return [...document.querySelectorAll('[data-guide="' + name + '"]')].find(element =>
    element.checkVisibility() && !element.matches(':disabled'))
}

function resolveTarget([name, title, description]) {
  const element = elementFor(name)
  return element && { element, title, description, help: name.endsWith('-help') }
}

async function waitForTarget(step, current) {
  const deadline = performance.now() + 6500
  while (current === generation && performance.now() < deadline) {
    const ready = step.page !== '/monthly/' || elementFor('monthly-month')
    if (ready) {
      for (const definition of step.targets) {
        const target = resolveTarget(definition)
        if (target) return target
      }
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
  if (restoreFocus) trigger.value?.focus({ preventScroll: true })
}

async function finish(outcome, message, buttons) {
  if (saving) return
  saving = true
  buttons.forEach(button => { button.disabled = true })
  message.textContent = ''
  try {
    if (!recorded) await api('usage-guide/', { outcome })
    recorded = true
    closeGuide()
  } catch {
    message.textContent = '引导状态保存失败，请重试。'
    buttons.forEach(button => { button.disabled = false })
    buttons.at(-1).focus()
    spotlight?.refresh()
  } finally {
    saving = false
  }
}

async function showStep(index, direction = 1) {
  if (props.route?.page === 'monthly' && props.route.allowed) monthlySearch = props.route.search
  const step = steps[index]
  if (!step) return closeGuide()
  const href = stepLocation(step)
  if (href && props.route.href !== href && !props.canNavigate(href)) return
  const current = ++generation
  const last = spotlight
  spotlight = undefined
  last?.destroy()
  launching.value = true
  if (href && props.route.href !== href) await props.navigate(href)
  await nextTick()
  const target = await waitForTarget(step, current)
  if (current !== generation) return
  if (!target) return index === 0 && direction < 0 ? showStep(1) : showStep(index + direction, direction)
  stepIndex = index
  const isLast = index === steps.length - 1
  const message = document.createElement('p')
  message.className = 'erp-guide-error'
  message.setAttribute('role', 'alert')
  const skip = document.createElement('button')
  skip.type = 'button'
  skip.className = 'driver-popover-footer-btn erp-guide-skip'
  skip.textContent = '跳过'
  let nextButton
  function record(outcome) {
    void finish(outcome, message, [skip, nextButton])
  }
  skip.addEventListener('click', () => record('skipped'))
  const highlighted = { element: target.element, popover: {
    title: target.title, description: target.description, side: target.help ? 'top' : 'bottom', align: 'start',
  } }
  const tour = driver({
    animate: false, allowClose: true, allowScroll: true, overlayOpacity: 0.61,
    overlayClickBehavior: 'none', stagePadding: 4, stageRadius: 5,
    scrollIntoView: { block: 'center', inline: 'nearest' },
    showButtons: ['previous', 'next'], popoverClass: 'erp-guide-popover', showProgress: true,
    progressText: '第 {{current}} 步 / 共 {{total}} 步',
    prevBtnText: '上一步', nextBtnText: '下一步', doneBtnText: '完成',
    onPrevClick: () => { if (index > 0 && !saving) void showStep(index - 1, -1) },
    onNextClick: () => { if (!saving && !isLast) void showStep(index + 1) },
    onDoneClick: () => record('completed'),
    onDestroyed: () => { if (spotlight === tour) closeGuide() },
    onElementMissing: () => {
      if (spotlight === tour && !saving) void showStep(index)
      return false
    },
    onPopoverRender: ({ wrapper, footerButtons, nextButton: next, progress }) => {
      nextButton = next
      progress.setAttribute('aria-live', 'polite')
      footerButtons.prepend(skip)
      wrapper.append(message)
    },
    // Vue resolves and authorizes the current target before handing positioning to Driver.js.
    steps: steps.map(() => highlighted),
  })
  spotlight = tour
  launching.value = false
  tour.drive(index)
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

function begin(automatic = false) {
  if (active || !props.route) return
  active = true
  monthlySearch = props.route.page === 'monthly' && props.route.allowed ? props.route.search : ''
  if (automatic) {
    try { sessionStorage.setItem(storageKey, '1') } catch { /* The server still records the outcome. */ }
  }
  const start = automatic && monthlySearch ? steps.findIndex(step => step.page === '/monthly/') : 0
  void showStep(Math.max(0, start))
  if (!spotlight && !launching.value) active = false
}

function dismissOnEscape(event) {
  if (event.key !== 'Escape' || !active || saving) return
  event.preventDefault()
  event.stopImmediatePropagation()
  closeGuide()
}

watch(() => props.route, (route, previous) => {
  if (!active || !spotlight || route?.href === previous?.href) return
  if (stepIndex === 0 && route?.page === 'monthly' && steps[1]?.page === '/monthly/') void showStep(1)
  else if (route?.page === 'monthly' && steps[stepIndex]?.page === '/monthly/') void showStep(stepIndex)
  else if (route?.id !== previous?.id || !route?.allowed) closeGuide(false)
})

onMounted(async () => {
  window.addEventListener('keydown', dismissOnEscape, true)
  if (recorded) return
  try { if (sessionStorage.getItem(storageKey)) return } catch { /* The server still records the outcome. */ }
  await nextTick()
  if (trigger.value) begin(true)
})
onUnmounted(() => {
  window.removeEventListener('keydown', dismissOnEscape, true)
  closeGuide(false)
})
</script>

<template>
  <button ref="trigger" class="usage-guide-button" type="button" :aria-busy="launching" @click="begin()">
    <Compass :size="16" aria-hidden="true" />使用引导
  </button>
</template>

<style>
.usage-guide-button { display: inline-flex; align-items: center; flex: none; gap: 5px; min-height: 34px; padding: 2px 8px; border: 1px solid #ffffff75; border-radius: 4px; color: #fff; background: transparent; white-space: nowrap; }
.usage-guide-button:hover { background: #ffffff26; }
.driver-popover.erp-guide-popover { --driver-popover-font-family: inherit; max-width: min(350px, calc(100vw - 20px)); min-width: min(250px, calc(100vw - 20px)); color: var(--ink); border-radius: 8px; }
.erp-guide-popover .driver-popover-title { font-size: 17px; }
.erp-guide-popover .driver-popover-footer { flex-wrap: wrap; gap: 6px 12px; }
.erp-guide-popover .driver-popover-navigation-btns { gap: 5px; }
.erp-guide-popover .driver-popover-footer-btn { min-height: 36px; padding: 5px 10px; border-color: var(--control-line); font: inherit; }
.erp-guide-popover .driver-popover-navigation-btns button + button { margin-inline-start: 0; }
.erp-guide-popover .driver-popover-next-btn { background: var(--blue); border-color: var(--blue); color: #fff; }
.erp-guide-popover .driver-popover-next-btn:hover { background: var(--blue-dark); }
.erp-guide-popover button:focus-visible { outline: 2px solid var(--blue-dark); outline-offset: 2px; }
.erp-guide-error { color: #a21c2b; margin-top: 6px; }
.erp-guide-error:empty { display: none; }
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
