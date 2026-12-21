import { createApp } from 'vue'
import Guide from './Guide.vue'
import './style.css'

const host = document.querySelector('#app')
createApp(Guide, { page: host.dataset.page }).mount(host)
