<script setup>
import { ArrowDownToLine, ArrowLeft, ArrowRight, ArrowUpRight, BookOpen, ChevronRight, CircleHelp, Code2, Database, FileArchive, Menu, Search, X, ZoomIn } from '@lucide/vue'
import { computed, nextTick, onMounted, ref } from 'vue'
import CodeBlock from './CodeBlock.vue'
import { tutorials as basicTutorials, deployment, questions } from './content.js'
import { roleTutorials } from './role-tutorials.js'
import release from '../release.json'

const props = defineProps({ page: String })
const pages = [
  ['home', '/', '概览', BookOpen],
  ['tutorial', '/tutorial/', '使用教程', BookOpen],
  ['download', '/download/', '下载系统', ArrowDownToLine],
  ['deploy', '/deploy/', '安装部署', Code2],
  ['faq', '/faq/', '常见问题', CircleHelp],
]
const current = pages.find(([id]) => id === props.page)
const menu = ref(false)
const searchBox = ref(null)
const query = ref('')
const tutorials = [...basicTutorials, ...roleTutorials]
const topicGroups = [
  { label: '按人员职责', items: roleTutorials },
  { label: '按功能查看', items: basicTutorials },
]
const topic = ref(tutorials[0])
const figures = computed(() => topic.value[4] || [[topic.value[0], topic.value[1]]])
const topicIndex = computed(() => tutorials.findIndex(([id]) => id === topic.value[0]))
const db = ref('sqlite')
const preview = ref(null)
const activeFigure = ref(null)
const releaseInfo = ref(null)
const infoFailed = ref(false)
const archive = '/releases/' + release.file
const systemUrl = import.meta.env.VITE_ERP_SITE_URL || 'http://127.0.0.1:5173/'
const lanMode = import.meta.env.VITE_ERP_LAN_MODE === '1'
const adminUrl = import.meta.env.VITE_ERP_ADMIN_URL || 'http://127.0.0.1:8010/admin/'
const results = computed(() => [
  ...tutorials.map(([id, title, summary, steps]) => [title, summary, '/tutorial/#' + id, steps.join(' ')]),
  ...deployment.map(({ id, title, text }) => [title, text, '/deploy/#' + id]),
  ...questions.map(([title, text], i) => [title, text, '/faq/#q-' + (i + 1)]),
].filter(([title, summary, , details = '']) =>
  [title, summary, details].some(text => text.toLowerCase().includes(query.value.trim().toLowerCase()))))

function readTopic() {
  topic.value = tutorials.find(([id]) => '#' + id === window.location.hash) || tutorials[0]
}
function selectTopic(item) {
  topic.value = item
  history.replaceState(null, '', '#' + item[0])
}
function showSearch() {
  query.value = ''
  searchBox.value.showModal()
}
function openFigure(figure) {
  activeFigure.value = figure
  preview.value.showModal()
}
async function revealAnchor() {
  if (props.page === 'tutorial') {
    readTopic()
    if (location.hash === '#' + topic.value[0]) {
      await nextTick()
      document.getElementById(topic.value[0])?.scrollIntoView()
    }
  }
  if (props.page === 'faq') {
    const item = document.getElementById(location.hash.slice(1))
    if (item?.tagName === 'DETAILS') {
      item.open = true
      item.scrollIntoView()
    }
  }
  if (props.page === 'deploy' && deployment.some(step => '#' + step.id === location.hash)) {
    document.getElementById(location.hash.slice(1)).scrollIntoView()
  }
}
onMounted(async () => {
  revealAnchor()
  window.addEventListener('hashchange', revealAnchor)
  if (props.page === 'download') {
    try {
      const result = await fetch('/releases/release-info.json')
      if (!result.ok) throw new Error()
      releaseInfo.value = await result.json()
    } catch {
      infoFailed.value = true
    }
  }
})
</script>

<template>
  <header class="topbar"><div class="top-layout">
    <a class="brand" href="/"><span class="brand-icon"><BookOpen :size="20" /></span><span>财务工作台<small>使用手册</small></span></a>
    <div class="top-actions">
      <button class="search-trigger" type="button" aria-label="搜索文档" @click="showSearch"><Search :size="17" /><span>搜索文档</span></button>
      <a class="app-link" :href="systemUrl">打开系统 <ArrowUpRight :size="15" /></a>
      <button class="icon mobile-toggle" type="button" :aria-expanded="menu" aria-label="切换目录" @click="menu = !menu">
        <X v-if="menu" :size="21" /><Menu v-else :size="21" />
      </button>
    </div>
  </div></header>
  <div class="layout">
    <aside class="sidebar" :class="{ expanded: menu }">
      <nav aria-label="文档导航">
        <a v-for="[id, href, label, icon] in pages" :key="id" :href="href" :aria-current="page === id ? 'page' : undefined">
          <component :is="icon" :size="17" />{{ label }}
        </a>
      </nav>
      <div class="sidebar-version"><span>配套源码</span><code>{{ release.commit }}</code></div>
    </aside>
    <main class="main">
      <div class="crumb"><a href="/">文档中心</a><ChevronRight :size="14" />{{ current[2] }}</div>
      <template v-if="page === 'home'">
        <div class="page-title"><h1>财务工作台使用手册</h1><p>查阅日常操作，获取系统源码，在本机完成安装与部署。</p></div>
        <div class="jump-links">
          <a href="/tutorial/"><BookOpen :size="19" /><span><strong>使用教程</strong><small>图文操作步骤</small></span><ArrowRight :size="17" /></a>
          <a href="/download/"><ArrowDownToLine :size="19" /><span><strong>下载系统</strong><small>源码和校验文件</small></span><ArrowRight :size="17" /></a>
          <a href="/deploy/"><Database :size="19" /><span><strong>安装部署</strong><small>SQLite 试用与 MySQL 配置</small></span><ArrowRight :size="17" /></a>
        </div>
        <section class="home-preview">
          <div class="section-title"><h2>系统界面</h2><a href="/tutorial/">查看操作步骤 <ArrowRight :size="15" /></a></div>
          <figure><img src="/screens/overview.png" alt="项目财务工作台，显示预算、累计成本、待审核周报及近期项目" fetchpriority="high"><figcaption>财务工作台 · 演示数据</figcaption></figure>
        </section>
      </template>
      <template v-else-if="page === 'tutorial'">
        <div class="page-title"><h1>使用教程</h1><p>按人员职责或功能查看实际操作截图和步骤。</p></div>
        <section v-for="{ label, items } in topicGroups" :key="label" class="topic-group">
          <h2>{{ label }}</h2>
          <nav class="topics" :aria-label="label">
            <button v-for="item in items" :key="item[0]" type="button" :aria-pressed="topic[0] === item[0]" @click="selectTopic(item)">{{ item[1] }}</button>
          </nav>
        </section>
        <article class="chapter" :id="topic[0]">
          <h2>{{ topic[1] }}</h2><p>{{ topic[2] }}</p>
          <div v-if="topic[4] && !(lanMode && topic[0] === 'role-admin')" class="chapter-nav">
            <a class="button" :href="topic[0] === 'role-admin' ? adminUrl : systemUrl">
              {{ topic[0] === 'role-admin' ? '打开管理后台' : '打开业务前台' }} <ArrowUpRight :size="15" />
            </a>
          </div>
          <ol class="steps"><li v-for="step in topic[3]" :key="step">{{ step }}</li></ol>
          <figure v-for="figure in figures" :key="figure[0]">
            <button class="screenshot" type="button" :aria-label="'放大截图：' + figure[1]" @click="openFigure(figure)">
              <img :src="'/screens/' + figure[0] + '.png'" :alt="figure[1]" loading="lazy">
              <span><ZoomIn :size="17" /></span>
            </button>
            <figcaption>{{ figure[1] }} · 演示数据</figcaption>
          </figure>
          <div class="chapter-nav">
            <button v-if="topicIndex > 0" class="button" @click="selectTopic(tutorials[topicIndex - 1])"><ArrowLeft :size="16" /> 上一节</button>
            <button v-if="topicIndex < tutorials.length - 1" class="button" @click="selectTopic(tutorials[topicIndex + 1])">下一节 <ArrowRight :size="16" /></button>
          </div>
        </article>
        <dialog ref="preview" class="image-dialog">
          <form method="dialog"><button class="icon" aria-label="关闭截图"><X :size="20" /></button></form>
          <img v-if="activeFigure" :src="'/screens/' + activeFigure[0] + '.png'" :alt="activeFigure[1]">
        </dialog>
      </template>
      <template v-else-if="page === 'download'">
        <div class="page-title"><h1>下载系统</h1><p>获取 Vue 前台、Django 后台及联系表单数据库迁移。</p></div>
        <p class="download-note">当前试点版包含登录、五类业务角色、超级管理员权限、项目财务流程和归集版本追溯。</p>
        <section class="release">
          <FileArchive :size="31" />
          <div><h2>系统源码 ZIP</h2><p>{{ release.file }}</p><span>提交 {{ release.commit }}<template v-if="releaseInfo"> · {{ (releaseInfo.bytes / 1024).toFixed(0) }} KB</template></span></div>
          <a class="button primary" :href="archive" download><ArrowDownToLine :size="17" />下载源码</a>
        </section>
        <section class="chapter"><h2>校验与解压</h2>
          <p>下载后核对 SHA-256，再解压并进入 erp-finance 目录。压缩包内含代码、依赖清单、迁移和 README。数据库与管理员由部署者创建。</p>
          <p v-if="infoFailed" role="alert">暂时无法获取在线校验信息。</p>
          <CodeBlock v-if="releaseInfo" :block="{ lang: 'SHA-256', code: releaseInfo.sha256 }" />
          <div class="chapter-nav"><a class="button" :href="archive + '.sha256'" download>下载校验文件</a><a class="button primary" href="/deploy/">查看部署步骤 <ArrowRight :size="16" /></a></div>
        </section>
      </template>
      <template v-else-if="page === 'deploy'">
        <div class="page-title"><h1>安装部署</h1><p>Windows 本地启动与数据库配置。</p></div>
        <div class="deploy-grid">
          <div class="deploy-body">
            <div class="database-picker"><span>数据库方式</span><button v-for="[value,label] in [['sqlite','SQLite 试用'], ['mysql','MySQL 部署']]" :key="value" type="button" :aria-pressed="db === value" @click="db = value">{{ label }}</button></div>
            <article v-for="(step,i) in deployment" :id="step.id" :key="step.id" class="chapter deploy-step">
              <h2><span class="step-number">{{ String(i+1).padStart(2,'0') }}</span>{{ step.title }}</h2>
              <p>{{ step.text }}</p>
              <CodeBlock v-for="block in (step.blocks || []).filter(item => !item.mode || item.mode === db)" :key="block.lang" :block="block" />
              <div v-if="step.links || step.id === 'verify'" class="chapter-nav">
                <a v-for="[label,url] in step.id === 'verify' ? [['打开 Vue 前台',systemUrl], ...(lanMode ? [] : [['打开 Django 后台',adminUrl]])] : step.links" :key="url" class="button" :href="url">{{ label }} <ArrowUpRight :size="15" /></a>
              </div>
            </article>
          </div>
          <nav class="toc" aria-label="部署目录"><strong>本页目录</strong><a v-for="step in deployment" :key="step.id" :href="'#' + step.id">{{ step.title }}</a></nav>
        </div>
      </template>
      <template v-else>
        <div class="page-title"><h1>常见问题</h1><p>启动、数据库连接和表单提交。</p></div>
        <div class="faq-list">
          <details v-for="[question,answer], i in questions" :id="'q-' + (i + 1)" :key="question" :open="i === 0">
            <summary>{{ question }}</summary><p>{{ answer }}</p>
          </details>
        </div>
      </template>
      <footer><a href="/">财务工作台使用手册</a><a href="/faq/">常见问题</a></footer>
    </main>
  </div>
  <dialog ref="searchBox" class="search-dialog" @click.self="searchBox.close()">
    <div class="search-top"><Search :size="18" /><input v-model="query" aria-label="搜索关键词" autofocus placeholder="搜索教程、部署或常见问题">
      <form method="dialog"><button class="icon" aria-label="关闭搜索"><X :size="19" /></button></form>
    </div>
    <div v-if="query.trim()" class="search-results">
      <a v-for="[title,summary,href] in results" :key="href" :href="href" @click="searchBox.close()"><strong>{{ title }}</strong><small>{{ summary }}</small></a>
      <p v-if="!results.length">没有找到相关内容。</p>
    </div>
    <p v-else class="search-empty">输入关键词，例如「迁移」或「联系表单」。</p>
  </dialog>
</template>
