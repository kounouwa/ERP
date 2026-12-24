<script setup>
import { CircleHelp, X } from '@lucide/vue'
import { onBeforeUnmount, ref, useId, watch } from 'vue'
import { demoCard, endSpotlight, findAnchor, renderSpotlight, spotlightRunning, startSpotlight } from './spotlight'

const props = defineProps({
  title: { type: String, required: true },
  steps: { type: Array, required: true },
  anchors: { type: Array, default: () => [] },
  terms: { type: Array, default: () => [] },
  target: String,
  related: String,
  active: { type: Boolean, default: true },
})
const id = useId()
const dialog = ref(null)
const trigger = ref(null)
const index = ref(0)
const stepList = ref(null)
const locationStatus = ref('')
let tour
let card
let parentDialog
let highlighted
let timer
let returnAnchor

function clearHighlight() {
  clearTimeout(timer)
  highlighted?.classList.remove('page-help-highlight')
  highlighted = null
}

function root() {
  return trigger.value?.closest('dialog, .workspace-view, main')
}

function stop(restore = true) {
  const current = tour
  tour = undefined
  current?.destroy()
  card?.remove()
  card = undefined
  parentDialog?.removeEventListener('close', parentClosed)
  parentDialog = undefined
  endSpotlight(stop)
  if (restore && props.active && trigger.value?.checkVisibility()) trigger.value.focus({ preventScroll: true })
}

function parentClosed() { stop(false) }

function showStep(position) {
  const current = tour
  tour = undefined
  current?.destroy()
  card?.remove()
  card = undefined
  index.value = position
  const anchor = findAnchor(root(), props.anchors[position])
  if (!anchor) card = demoCard(trigger.value.parentElement, props.title)
  tour = renderSpotlight({ target: anchor || card, title: props.title, description: props.steps[position],
    note: anchor ? undefined : '当前权限、筛选或记录状态下没有该步骤的操作控件。此处可以阅读流程，符合条件后请回业务页面操作。',
    index: position, total: props.steps.length, move: showStep, finish: () => stop(),
    dismissed: () => { if (tour) stop() }, missing: () => { if (tour) showStep(position) } })
}

function begin() {
  if (!props.steps.length || !startSpotlight(stop)) return
  const position = index.value
  parentDialog = trigger.value.closest('dialog[open]')
  parentDialog?.addEventListener('close', parentClosed)
  dialog.value.close()
  showStep(position)
}

function locate() {
  const candidate = findAnchor(root(), props.anchors[index.value])
  if (!candidate) {
    locationStatus.value = '当前权限、筛选或记录状态下没有可定位的控件。可继续查看其他步骤。'
    return
  }
  clearHighlight()
  returnAnchor = candidate
  dialog.value.close()
  highlighted = candidate
  highlighted.classList.add('page-help-highlight')
  highlighted.scrollIntoView({ block: 'center', inline: 'nearest' })
  if (highlighted.tabIndex >= 0) highlighted.focus({ preventScroll: true })
  timer = setTimeout(clearHighlight, 6000)
}

function open() {
  if (spotlightRunning()) return
  index.value = 0
  clearHighlight()
  returnAnchor = null
  dialog.value.showModal()
}

function closed() {
  if (!returnAnchor && !spotlightRunning() && props.active && trigger.value?.checkVisibility()) trigger.value.focus({ preventScroll: true })
  returnAnchor = null
}

function select(i) {
  index.value = i
  stepList.value?.children[i]?.scrollIntoView({ block: 'nearest' })
}

watch(() => props.title, () => { if (tour) stop(false); select(0) })
watch(index, () => { locationStatus.value = '' })
watch(() => props.active, active => {
  if (!active) {
    dialog.value?.close()
    if (tour) stop(false)
    clearHighlight()
  }
})
onBeforeUnmount(() => { if (tour) stop(false); clearHighlight() })
</script>

<template>
  <div class="page-help">
    <button ref="trigger" type="button" class="button page-help-trigger" :data-guide="target" :aria-label="title + '教程'" @click="open">
      <CircleHelp :size="16" aria-hidden="true" />{{ title }}教程
    </button>
    <dialog ref="dialog" class="help-dialog" :aria-labelledby="id" @close="closed" @cancel.prevent="dialog.close()">
      <div class="help-dialog-header">
        <h2 :id="id">{{ title }}教程</h2>
        <button type="button" class="icon-button" aria-label="关闭教程" @click="dialog.close()"><X :size="20" /></button>
      </div>
      <div class="help-dialog-body" tabindex="0" role="region" aria-label="教程正文">
        <ol ref="stepList" class="help-step-list" aria-label="操作步骤">
          <li v-for="(item, i) in steps" :key="i"><button type="button" :aria-current="i === index ? 'step' : undefined" @click="select(i)">{{ item }}</button></li>
        </ol>
        <p v-if="related" class="help-related"><a :href="related">查看月度项目工作完整流程</a></p>
        <dl v-if="terms.length" class="help-terms"><div v-for="[label, description] in terms" :key="label">
          <dt>{{ label }}</dt><dd>{{ description }}</dd>
        </div></dl>
      </div>
      <div class="help-dialog-footer">
        <p v-if="locationStatus" class="help-location-status" role="status">{{ locationStatus }}</p>
        <span aria-live="polite">第 {{ index + 1 }} 步 / 共 {{ steps.length }} 步</span>
        <button v-if="anchors[index]" type="button" class="button" @click="locate">定位此步骤</button>
        <button type="button" class="button primary" @click="begin">开始聚光演示</button>
      </div>
    </dialog>
  </div>
</template>

<style>
.page-help { min-width: 0; margin-block: 6px 13px; }
.page-help-trigger { color: var(--blue-dark); white-space: normal; text-align: left; }
.page-help-trigger svg { flex: none; }
.page-help-highlight { outline: 3px solid #176ab4 !important; outline-offset: 3px; }
.field-hint { color: var(--muted); font-size: 0.88rem; font-weight: 400; }
</style>
