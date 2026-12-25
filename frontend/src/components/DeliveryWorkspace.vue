<script setup>
import { computed, ref } from 'vue'
import DeliveryAudit from './DeliveryAudit.vue'
import DeliveryItems from './DeliveryItems.vue'
import DeliveryIterations from './DeliveryIterations.vue'
import DeliveryPortfolio from './DeliveryPortfolio.vue'
import DeliverySystems from './DeliverySystems.vue'
import DeliveryTemplates from './DeliveryTemplates.vue'
import DeliveryWorkbench from './DeliveryWorkbench.vue'

const props = defineProps({ route: Object, account: Object, active: Boolean })
const options = ref(null)
const page = computed(() => props.route?.page)
const itemKind = computed(() => ({ requirements: 'requirement', topics: 'topic', stories: 'story' }[page.value] || ''))
</script>

<template>
  <DeliveryWorkbench v-if="page === 'workbench'" :account="account" :active="active" />
  <DeliveryPortfolio v-else-if="page === 'portfolio'" :route="route" :account="account" :options="options" @options="options = $event" />
  <DeliveryItems v-else-if="itemKind" :key="page" :kind="itemKind" :route="route" :account="account" :options="options" @options="options = $event" />
  <DeliveryIterations v-else-if="page === 'iterations'" :route="route" :account="account" :options="options" @options="options = $event" />
  <DeliverySystems v-else-if="page === 'system-versions'" :account="account" :options="options" @options="options = $event" />
  <DeliveryTemplates v-else-if="page === 'workflow-templates'" :account="account" :options="options" @options="options = $event" />
  <DeliveryAudit v-else-if="page === 'delivery-audit'" :account="account" :options="options" @options="options = $event" />
</template>
