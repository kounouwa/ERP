<script setup>
import { Check, Copy } from '@lucide/vue'
import { ref } from 'vue'

const props = defineProps({ block: Object })
const state = ref('')
async function copy() {
  try {
    await navigator.clipboard.writeText(props.block.code)
    state.value = '已复制'
  } catch {
    state.value = '请选中文字复制'
  }
}
</script>

<template>
  <div class="code-block">
    <div class="code-header"><span>{{ block.lang }}</span>
      <span class="copy-group"><span role="status">{{ state }}</span>
        <button class="icon" type="button" title="复制命令" aria-label="复制命令" @click="copy">
          <Check v-if="state === '已复制'" :size="17" /><Copy v-else :size="17" />
        </button>
      </span>
    </div>
    <pre><code>{{ block.code }}</code></pre>
  </div>
</template>
