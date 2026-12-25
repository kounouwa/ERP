import { createApp } from 'vue'
import Shell from './Shell.vue'
import './style.css'
import './monthly.css'
import './delivery.css'

export function mount() {
  createApp(Shell).mount('#app')
}
