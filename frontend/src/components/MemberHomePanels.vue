<script setup>
import { computed } from 'vue'

const props = defineProps({ home: Object, month: String })
const todayText = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai' }).format(new Date())

const monthLabel = computed(() => {
  const [year, month] = (props.month || '').split('-')
  return year && month ? `${year}年${Number(month)}月` : '本月'
})

const days = computed(() => {
  const [year, month] = (props.month || '').split('-').map(Number)
  if (!year || !month) return []
  const total = new Date(year, month, 0).getDate()
  const minutesByDay = new Map((props.home?.monthDaily || []).map(item => [item.day, Number(item.minutes || 0)]))
  return Array.from({ length: total }, (_, index) => {
    const day = index + 1
    const key = `${year}-${String(month).padStart(2, '0')}-${String(day).padStart(2, '0')}`
    return { day, key, minutes: minutesByDay.get(key) || 0, isToday: key === todayText }
  })
})

const maxMinutes = computed(() => Math.max(60, ...days.value.map(day => day.minutes)))
const barHeight = day => `${day.minutes ? Math.max(4, Math.round(day.minutes / maxMinutes.value * 100)) : 0}%`
const barGridStyle = computed(() => ({ gridTemplateColumns: `repeat(${Math.max(days.value.length, 1)}, minmax(0, 1fr))` }))
const labelDays = computed(() => {
  const last = days.value[days.value.length - 1]?.day
  return new Set([1, 8, 15, 22, last].filter(Boolean))
})
const monthMinutes = computed(() => (props.home?.monthDaily || [])
  .reduce((sum, item) => sum + Number(item.minutes || 0), 0))
const monthHours = computed(() => (monthMinutes.value / 60).toFixed(2))
const hintDate = day => {
  const [, month, date] = day.split('-')
  return `${Number(month)}月${Number(date)}日 · ${(Number((props.home?.monthDaily || [])
    .find(item => item.day === day)?.minutes || 0) / 60).toFixed(2)} 小时`
}

const statuses = computed(() => [
  { key: 'pending', label: '待审核' },
  { key: 'toPost', label: '待入账' },
  { key: 'posted', label: '已入账' },
  { key: 'returned', label: '被退回' },
].map(item => ({ ...item, value: Number(props.home?.entryStatus?.[item.key] || 0) })))

const recent = computed(() => props.home?.recentEntries || [])
const statusTone = row => ({ pending: '待审核', toPost: '待入账', posted: '已入账', returned: '已退回' }[row.status] || row.statusLabel)
const recentHref = row => row.status === 'returned' ? '/timesheets/?queue=returned' : '/timesheets/'
</script>

<template>
  <section class="surface role-home-panel" aria-labelledby="member-month-title">
    <div class="role-home-head">
      <div>
        <h2 id="member-month-title">本月工时 · {{ monthLabel }}</h2>
        <p>按天查看本人已填报的工时及审核状态；每日上限以系统设置为准。</p>
      </div>
      <div class="role-home-actions">
        <a class="button primary" href="/timesheets/">填报工时</a>
        <a class="button" href="/projects/">项目管理</a>
        <a class="button" href="/reports/?kind=person">个人工时报表</a>
      </div>
    </div>
    <div class="role-home-overview-grid">
      <div class="role-home-chart">
        <div class="role-home-chart-head">
          <strong>本月合计 {{ monthHours }} 小时</strong>
          <span class="quiet">单位：小时；柱高按当月单日最高值等比显示</span>
        </div>
        <div class="role-home-bars" :style="barGridStyle" role="img" :aria-label="`${monthLabel}每日工时柱状图，本月合计 ${monthHours} 小时`">
          <div v-for="day in days" :key="day.key" class="role-home-bar-column" :title="hintDate(day.key)">
            <div class="role-home-bar-track">
              <span class="role-home-bar" :class="{ 'is-today': day.isToday }" :style="{ height: barHeight(day) }"></span>
            </div>
            <small>{{ labelDays.has(day.day) ? day.day : '' }}</small>
          </div>
        </div>
        <p class="quiet role-home-hint">深蓝色柱表示今天；空白表示当天没有填报记录。</p>
      </div>
      <div class="role-home-status">
        <h3>本月记录状态</h3>
        <ul class="role-home-status-list">
          <li v-for="item in statuses" :key="item.key">
            <span><i class="role-home-dot" :class="'is-' + item.key"></i>{{ item.label }}</span>
            <strong>{{ item.value }}<small>条</small></strong>
          </li>
        </ul>
        <a class="role-home-link" href="/timesheets/">查看全部工时记录 →</a>
      </div>
    </div>
  </section>

  <section class="surface role-home-panel" aria-labelledby="member-recent-title">
    <div class="role-home-head">
      <div>
        <h2 id="member-recent-title">最近填报</h2>
        <p>最近 5 条本人记录；被退回的记录可进入“待重提”队列修改后重新提交。</p>
      </div>
      <a class="button" href="/timesheets/">查看全部</a>
    </div>
    <ul v-if="recent.length" class="role-home-entry-list">
      <li v-for="row in recent" :key="row.id">
        <a :href="recentHref(row)" class="role-home-entry">
          <span class="role-home-entry-date">{{ row.day }}</span>
          <span class="role-home-entry-project"><b>{{ row.projectCode }}</b>{{ row.projectName }}</span>
          <span class="role-home-entry-hours">{{ row.hours }}<small>小时</small></span>
          <span class="status home-entry-status" :data-status="statusTone(row)">{{ row.statusLabel }}</span>
        </a>
        <p v-if="row.returnNote" class="role-home-return-note">退回原因：{{ row.returnNote }}</p>
      </li>
    </ul>
    <p v-else class="role-home-empty">还没有填报记录。<a href="/timesheets/">去填报第一笔工时 →</a></p>
  </section>
</template>
