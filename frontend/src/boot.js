import { createApp } from 'vue'
import Shell from './Shell.vue'
import './style.css'

export function mount(page, key) {
  createApp(Shell, { page, active: key }).mount('#app')
}
