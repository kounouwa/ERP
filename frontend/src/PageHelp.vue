<script setup>
defineProps({
  steps: { type: Array, required: true },
  terms: { type: Array, default: () => [] },
  target: String,
})
</script>

<template>
  <details class="page-help">
    <summary :data-guide="target">本页怎么操作</summary>
    <ol v-if="steps.length"><li v-for="step in steps" :key="step">{{ step }}</li></ol>
    <dl v-if="terms.length"><div v-for="[label, description] in terms" :key="label">
      <dt>{{ label }}</dt><dd>{{ description }}</dd>
    </div></dl>
  </details>
</template>

<style>
.page-help { min-width: 0; margin-block: 6px 13px; border: 1px solid var(--control-line); border-radius: 6px; color: var(--ink); background: #f8fbff; overflow-wrap: anywhere; }
.page-help > summary { min-height: 36px; padding: 7px 12px; color: var(--blue-dark); font-weight: 650; }
.page-help > ol { margin: 0; padding: 0 14px 12px 32px; }
.page-help li + li { margin-top: 6px; }
.page-help > dl { margin: 0; padding: 0 14px 12px; }
.page-help dl div + div { margin-top: 6px; }
.page-help dt { font-weight: 700; }
.page-help dd { margin: 0; }
.field-hint { color: var(--muted); font-size: 0.88rem; font-weight: 400; }
</style>
