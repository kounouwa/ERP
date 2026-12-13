<script setup>
import { ArrowUpRight, BarChart3, CalendarDays, ClipboardList, FolderKanban, Wallet } from '@lucide/vue'
import { money, projects } from '../data'

const budget = projects.reduce((sum, row) => sum + row[4], 0)
const cost = projects.reduce((sum, row) => sum + row[5], 0)
const spend = Math.round(cost / budget * 100)
const metrics = [
  ['预算总额', money(budget), '当前项目组合', Wallet],
  ['累计项目成本', money(cost), '直接成本与分摊成本', BarChart3],
  ['执行中项目', projects.filter(row => row[6] === '执行中').length, '项目台账', FolderKanban],
  ['待审核周报', '3', '项目线与行政线待办', ClipboardList],
]
</script>

<template>
  <div class="breadcrumb">财务运营 / 总览</div>
  <div class="page-heading dash-heading">
    <div><h1>财务工作台</h1><p class="quiet">项目预算、成本执行与审批总览</p></div>
    <span class="period"><CalendarDays :size="17" />2026 年 12 月 <span class="demo">演示数据</span></span>
  </div>
  <section class="metrics" aria-label="财务关键指标">
    <div v-for="[label, amount, note, icon] in metrics" :key="label">
      <span class="metric-label">{{ label }}<component :is="icon" :size="18" /></span>
      <strong>{{ amount }}</strong><small>{{ note }}</small>
    </div>
  </section>
  <div class="dashboard-cols">
    <section class="surface">
      <div class="section-heading"><h2>预算与成本对比</h2><a href="/costs/">成本分析 <ArrowUpRight :size="16" /></a></div>
      <div class="chart">
        <div class="legend"><span><i></i>累计成本</span><span><i></i>可用预算</span></div>
        <div v-for="row in projects.slice(0, 4)" :key="row[0]" class="chart-row">
          <div><strong>{{ row[1] }}</strong><span>{{ money(row[5]) }} / {{ money(row[4]) }}</span></div>
          <div class="track"><span :style="{ width: row[5] / row[4] * 100 + '%' }"></span></div>
        </div>
      </div>
    </section>
    <section class="surface">
      <div class="section-heading"><h2>执行概况</h2></div>
      <div class="overview">
        <span class="quiet">总体预算执行率</span><strong>{{ spend }}%</strong>
        <div class="track"><span :style="{ width: spend + '%' }"></span></div>
        <dl><dt>剩余预算</dt><dd>{{ money(budget - cost) }}</dd><dt>待决算项目</dt><dd>1 项</dd></dl>
        <a class="button" href="/final-accounts/">查看项目决算 <ArrowUpRight :size="16" /></a>
      </div>
    </section>
  </div>
  <section class="surface">
    <div class="section-heading"><h2>近期项目</h2><a href="/projects/">全部项目 <ArrowUpRight :size="16" /></a></div>
    <div class="table-scroll"><table>
      <thead><tr><th>项目编号</th><th>项目名称</th><th>负责人</th><th>当前阶段</th><th>累计成本</th><th>状态</th></tr></thead>
      <tbody><tr v-for="row in projects.slice(0, 4)" :key="row[0]">
        <td class="code">{{ row[0] }}</td><td>{{ row[1] }}</td><td>{{ row[2] }}</td><td>{{ row[3] }}</td>
        <td>{{ money(row[5]) }}</td><td><span class="status" :data-status="row[6]">{{ row[6] }}</span></td>
      </tr></tbody>
    </table></div>
  </section>
</template>
