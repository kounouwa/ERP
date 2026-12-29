<script setup>
import { computed } from 'vue'

const props = defineProps({ home: Object })
const reviewQueue = computed(() => props.home?.reviewQueue || [])
const org = computed(() => props.home?.orgSummary || {})
const lineLabel = line => ({ project_review: '项目线', resource_review: '部门线' }[line] || line)
</script>

<template>
  <div class="role-home-resource">
    <section class="surface role-home-panel" aria-labelledby="resource-review-title">
      <div class="role-home-head">
        <div>
          <h2 id="resource-review-title">待我审核</h2>
          <p>仅显示当前账号可处理的项目线、部门线待审投入，最多 6 条。</p>
        </div>
        <a class="button primary" href="/timesheets/?queue=review">进入审核队列</a>
      </div>
      <ul v-if="reviewQueue.length" class="role-home-review-list">
        <li v-for="row in reviewQueue" :key="row.id">
          <a class="role-home-review-item" href="/timesheets/?queue=review">
            <span class="role-home-entry-date">{{ row.day }}</span>
            <span class="role-home-review-main">
              <b>{{ row.author }}</b>
              <small>{{ row.projectCode }} · {{ row.projectName }}</small>
            </span>
            <span class="role-home-review-side">
              <span class="role-home-entry-hours">{{ row.hours }}<small>小时</small></span>
              <span class="role-home-line-tags">
                <i v-for="line in row.lines" :key="line" class="role-home-tag">{{ lineLabel(line) }}</i>
              </span>
            </span>
          </a>
        </li>
      </ul>
      <p v-else class="role-home-empty">当前没有待你审核的投入。</p>
    </section>

    <section class="surface role-home-panel" aria-labelledby="resource-org-title">
      <div class="role-home-head">
        <div>
          <h2 id="resource-org-title">我的部门与项目</h2>
          <p>部门与人员范围来自当前账号的组织授权。</p>
        </div>
      </div>
      <div class="role-home-stats">
        <div><span>授权部门</span><strong>{{ org.departments ?? '—' }}<small>个</small></strong></div>
        <div><span>在职成员</span><strong>{{ org.staff ?? '—' }}<small>人</small></strong></div>
        <div><span>负责/代理项目</span><strong>{{ org.leadProjects ?? '—' }}<small>个</small></strong></div>
      </div>
      <ul class="role-home-quick-links">
        <li><a href="/organization/">组织管理 →</a></li>
        <li><a href="/projects/">项目管理 →</a></li>
        <li><a href="/reports/?kind=department">部门成本报表 →</a></li>
        <li><a href="/reports/?kind=person">人员工时成本报表 →</a></li>
      </ul>
    </section>
  </div>
</template>
