<script setup>
import PageHelp from '../PageHelp.vue'
import {computed,ref,watch} from 'vue'
import {api} from '../erp-api'
import {homeLabel,money} from '../data'
import ForecastPanel from './ForecastPanel.vue'
import RevenuePanel from './RevenuePanel.vue'
import MonthlyTasks from './MonthlyTasks.vue'
import DeliveryWorkbench from '../components/DeliveryWorkbench.vue'
import RoleWorkbench from '../components/RoleWorkbench.vue'
const props=defineProps({account:Object,data:Object,active:Boolean,refresh:Number,search:String}),today=()=>new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Shanghai'}).format(new Date()),d=today()
const filters=ref({project:'',year:d.slice(0,4),month:d.slice(5,7)}),report=ref(null),loading=ref(false),error=ref(''),options=ref([]);let seq=0
const canRead=computed(()=>props.account.role!=='management'&&props.account.reports?.includes('project')),rows=computed(()=>report.value?.rows||[]),totals=computed(()=>report.value?.totals||{})
const canForecast=computed(()=>['lead','finance','admin'].includes(props.account.role))
const role=computed(()=>props.account.role)
const showFinanceOverview=computed(()=>!['member','resource'].includes(role.value))
const showDeliveryWorkbench=computed(()=>Boolean(props.account?.superuser))
const projects=computed(()=>{const m=new Map((props.data?.projects||[]).map(x=>[String(x.id),x]));return rows.value.map(x=>Object.assign({},m.get(String(x.id)),x))}),period=computed(()=>filters.value.year+'年'+(filters.value.month?Number(filters.value.month)+'月':'全年'))
const cats=computed(()=>[['labor','直接人工'],['expense','直接费用'],['allocated','间接分摊']].map(([key,label])=>({key,label,value:totals.value[key]})).filter(x=>x.value!=null)),sum=computed(()=>cats.value.reduce((a,x)=>a+Number(x.value),0)),pct=x=>sum.value?Number(x.value)/sum.value*100:0
const pie=computed(()=>{let a=0;const colors=['#3178b7','#e0a440','#59a58d'];const parts=cats.value.map((x,i)=>{const b=a+pct(x),s=colors[i]+' '+a+'% '+b+'%';a=b;return s});return{background:sum.value?'conic-gradient('+parts.join(',')+')':'#e9edf2'}})
const visible=computed(()=>['budget','cost','labor','expense','allocated'].some(k=>totals.value[k]!=null)),metrics=computed(()=>[['授权项目',rows.value.length],['冻结预算',totals.value.budget==null?'无金额权限':money(totals.value.budget)],['期间成本',totals.value.cost==null?'无金额权限':money(totals.value.cost)]])
watch(()=>[filters.value.project,filters.value.year,filters.value.month,canRead.value],async(_,__,cleanup)=>{const id=++seq;let cancel=false;cleanup(()=>cancel=true);report.value=null;error.value='';if(!canRead.value){options.value=[];loading.value=false;return}loading.value=true;const q=new URLSearchParams({year:filters.value.year});if(filters.value.month)q.set('month',filters.value.month);if(filters.value.project)q.set('project',filters.value.project);try{const r=await api('reports/project/?'+q);if(!cancel&&seq===id){report.value=r;options.value=r.filtersAvailable?.projects||[]}}catch(e){if(!cancel&&seq===id)error.value=e.message}finally{if(!cancel&&seq===id)loading.value=false}},{immediate:true})
function quick(month){const x=today();filters.value.year=x.slice(0,4);filters.value.month=month?x.slice(5,7):''}
</script>
<template>
<h1 class="sr-only">{{ homeLabel }}</h1>
<RoleWorkbench :account="account" :data="data" :active="active" :refresh="refresh" />
<DeliveryWorkbench v-if="showDeliveryWorkbench" :account="account" :active="active" />
<div v-if="showFinanceOverview" class="unified-finance-block">
<div class="unified-finance-heading"><h2>经营与财务概览</h2><p>预算执行、成本构成、预计完工与收入确认等财务视图集中在这里。</p></div>
<MonthlyTasks :account="account" :active="active" :refresh="refresh" compact />
<section v-if="account.role!=='management'" class="surface dashboard-filter-panel"><h2>预算与成本范围</h2><PageHelp title="首页预算与成本" :active="active" :steps="['用项目和年、月筛选授权范围。系统按期末适用冻结版本显示预算，并汇总期内已入账的成本。','从首页待办进入可用的月度或投入工作，核对详情可打开授权报表。筛选只改变查看范围。']" :anchors="['[data-tutorial=dashboard-period]', '[data-guide=home-monthly], [data-tutorial=dashboard-period]']" /><p>当前范围 {{ period }}</p><div class="dashboard-filters"><label>项目<select v-model="filters.project" :disabled="!canRead||!report"><option value="">全部授权项目</option><option v-for="[id,code,name] in options" :key="id" :value="String(id)">{{ code }} · {{ name }}</option></select></label><label>年份<input data-tutorial="dashboard-period" v-model="filters.year" type="number" min="1900" max="9999"></label><label>月份<select v-model="filters.month"><option value="">全年</option><option v-for="m in 12" :key="m" :value="String(m).padStart(2,'0')">{{ m }}月</option></select></label><div class="dashboard-shortcuts"><button class="button" @click="quick(true)">本月</button><button class="button" @click="quick(false)">本年</button></div></div><p class="quiet">预算为期间末适用完整冻结版本金额，成本为期间已入账金额。</p></section>
<p v-if="account.role!=='management'&&loading" role="status">正在更新…</p><p v-if="account.role!=='management'&&error" role="alert">{{ error }}</p><p v-if="account.role!=='management'&&!canRead">当前角色没有项目金额报表权限。</p>
<section v-if="account.role!=='management'" class="metrics"><div v-for="[label,value] in metrics" :key="label" class="metric"><span class="metric-label">{{ label }}</span><strong>{{ value }}</strong></div></section>
<ForecastPanel v-if="canForecast" :active="active" :filters="filters" :projects="options" :today="d" />
<RevenuePanel :active="active" v-if="['finance','management','admin'].includes(account.role)" :account="account" :search="search" />
<div v-if="account.role!=='management'" class="dashboard-panels dashboard-cost-panels"><section class="surface"><h2>成本构成 · {{ period }}</h2><div v-if="totals.cost!=null&&cats.length" class="dashboard-pie-layout"><div class="dashboard-donut" :style="pie" role="img" :aria-label="cats.map(x=>x.label+' '+money(x.value)+' '+pct(x).toFixed(1)+'%').join('，')"><span>{{ money(sum) }}</span></div><ul class="dashboard-category-list"><li v-for="(x,i) in cats" :key="x.key"><span><i :style="{background:['#3178b7','#e0a440','#59a58d'][i]}"></i>{{ x.label }}</span><strong>{{ money(x.value) }}</strong><small>{{ pct(x).toFixed(1) }}%</small></li></ul></div><p v-else-if="report?.laborBreakdownRestricted">当前范围包含可识别的个人成本，实际总额、分类金额和占比受逐人金额权限限制。</p><p v-else>{{ projects.length&&totals.cost==null?'当前账号没有实际成本金额查看权限':visible?'所选范围没有已入账成本':'所选范围没有项目记录' }}</p></section><section class="surface"><h2>项目状态与待办</h2><span>实时口径</span><p>{{ (props.data?.projects||[]).length }} 个授权项目</p><a href="/timesheets/">查看待办</a></section></div>
<section v-if="account.role!=='management'" class="surface ledger-panel dashboard-table"><h2>项目预算与成本 · {{ period }}</h2><div class="table-scroll table-responsive" tabindex="0" role="region" aria-label="项目预算与成本表格"><table><thead><tr><th>项目编号</th><th>项目名称</th><th>主责部门</th><th>冻结预算</th><th>已入账成本</th></tr></thead><tbody><tr v-for="x in projects" :key="x.id"><td class="code" data-label="项目编号">{{ x.code }}</td><td class="cell-primary" data-label="项目名称">{{ x.project||x.name }}</td><td data-label="主责部门">{{ x.department||'—' }}</td><td data-label="冻结预算">{{ x.budget==null?'无金额权限':money(x.budget) }}</td><td data-label="已入账成本">{{ x.cost==null?'无金额权限':money(x.cost) }}</td></tr><tr v-if="!projects.length" class="empty-row"><td colspan="5">{{ loading?'正在加载':'所选范围没有授权项目' }}</td></tr></tbody></table></div></section>
</div>
</template>
