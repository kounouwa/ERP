<script setup>
import { Bell, Building2, CircleHelp, Menu, X } from '@lucide/vue'
import { ref } from 'vue'
import { nav } from './data'

defineProps({ page: Object, active: String })
const menu = ref(false)
</script>

<template>
  <header class="topbar">
    <div class="shell">
      <div class="identity">
        <a class="brand" href="/">
          <span class="brand-mark"><Building2 :size="20" /></span>
          <span>项目财务工作台<small>FINANCE OPERATIONS</small></span>
        </a>
        <div class="header-tools">
          <a class="icon-button" href="/contact/" title="联系支持" aria-label="联系支持"><CircleHelp :size="19" /></a>
          <a class="icon-button notification" href="/timesheets/" title="审批待办" aria-label="审批待办"><Bell :size="19" /></a>
          <span class="avatar" title="演示财务工作区">财</span>
          <button class="icon-button mobile-menu" type="button" :aria-expanded="menu"
                  :aria-label="menu ? '关闭导航' : '打开导航'" @click="menu = !menu">
            <X v-if="menu" :size="22" /><Menu v-else :size="22" />
          </button>
        </div>
      </div>
      <nav class="nav" :class="{ open: menu }" aria-label="主导航">
        <a v-for="[key, href, label] in nav" :key="key" :href="href"
           :aria-current="key === active ? 'page' : undefined">{{ label }}</a>
      </nav>
    </div>
  </header>
  <main class="shell workspace"><component :is="page" :page-key="active" /></main>
</template>
