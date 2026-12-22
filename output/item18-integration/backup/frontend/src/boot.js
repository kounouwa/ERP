import { createApp } from 'vue'
import Shell from './Shell.vue'
import './style.css'

export function mount() {
  createApp(Shell).mount('#app')
}
