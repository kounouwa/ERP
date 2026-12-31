<script setup>
import { BookOpenText, Building2, Calculator, CalendarDays, CalendarRange, ChartColumn, ChevronDown, ChevronRight,
  ClipboardList, FileChartColumn, FileText, FolderKanban, House, Layers, MessagesSquare,
  LayoutDashboard, ScrollText, Settings, Timer, Wallet, Workflow } from '@lucide/vue'
import { computed, ref, watch } from 'vue'
import { nav } from './data'
import { reportKinds } from './navigation'

const props = defineProps({ account: Object, route: Object, idPrefix: String })
const expanded = ref({ business: true, reports: false, delivery: true, governance: true })
const icons = { home: House, organization: Building2, projects: FolderKanban, budgets: Wallet,
  timesheets: Timer, costs: Calculator, reports: ChartColumn, system: Settings, monthly: CalendarDays,
  workbench: LayoutDashboard, requirements: ClipboardList, topics: BookOpenText, stories: FileText,
  iterations: CalendarRange, 'system-versions': Layers, 'workflow-templates': Workflow,
  'delivery-audit': ScrollText, contact: MessagesSquare }
const link = key => {
  const [, href, label] = nav.find(([item]) => item === key)
  return { key, href, label, icon: icons[key] }
}
const business = computed(() => ['projects', 'budgets', 'timesheets']
  .filter(key => props.account.menus.includes(key) || (key === 'projects' && props.account.menus.includes('portfolio')))
  .map(link))
const reports = computed(() => props.account.menus.includes('reports')
  ? reportKinds.filter(([kind]) => props.account.reports.includes(kind)).map(([kind, label]) => ({
    key: 'report:' + kind, href: kind === 'final' ? '/final-accounts/' : '/reports/?kind=' + kind, label, icon: FileChartColumn,
  })) : [])
const delivery = computed(() => ['workbench', 'requirements', 'topics', 'stories', 'iterations', 'system-versions']
  .filter(key => props.account.menus.includes(key)).map(link))
const governance = computed(() => ['workflow-templates', 'delivery-audit']
  .filter(key => props.account.menus.includes(key)).map(link))
const groups = computed(() => [
  { ...link('home') },
  { key: 'delivery', label: '研发管理', icon: Layers, children: delivery.value },
  { ...link('monthly'), label: props.account.role === 'management' ? '毛利预警' : link('monthly').label },
  { ...link('organization') },
  { key: 'business', label: '业务管理', icon: ClipboardList, children: business.value },
  { ...link('costs') },
  { key: 'reports', label: '财务报表', icon: ChartColumn, children: reports.value },
  { key: 'governance', label: '配置管理', icon: Workflow, children: governance.value },
  { ...link('system') },
  { ...link('contact'), label: '反馈中心' },
].filter(item => item.children ? item.children.length : (item.key === 'contact' || props.account.menus.includes(item.key))))

watch(() => props.route?.id, id => {
  const parent = groups.value.find(group => group.children?.some(child => child.key === id))
  if (parent) expanded.value[parent.key] = true
}, { immediate: true })
</script>

<template>
  <nav class="side-nav" aria-label="主导航" data-workspace-nav>
    <template v-for="item in groups" :key="item.key">
      <template v-if="item.children">
        <button class="nav-item nav-group" type="button"
          :class="{ 'contains-current': item.children.some(child => child.key === route?.id) }"
          :aria-expanded="expanded[item.key]" :aria-controls="idPrefix + '-' + item.key"
          @click="expanded[item.key] = !expanded[item.key]">
          <component :is="item.icon" :size="17" /><span>{{ item.label }}</span>
          <component :is="expanded[item.key] ? ChevronDown : ChevronRight" class="nav-chevron" :size="14" />
        </button>
        <div v-show="expanded[item.key]" :id="idPrefix + '-' + item.key" class="nav-children">
          <a v-for="child in item.children" :key="child.key" class="nav-item" :href="child.href" data-remember-tab
             :aria-current="route?.id === child.key ? 'page' : undefined">
            <component :is="child.icon" :size="15" /><span>{{ child.label }}</span>
          </a>
        </div>
      </template>
      <a v-else class="nav-item" :href="item.href" data-remember-tab :aria-current="route?.id === item.key ? 'page' : undefined">
        <component :is="item.icon" :size="17" /><span>{{ item.label }}</span>
      </a>
    </template>
  </nav>
</template>
