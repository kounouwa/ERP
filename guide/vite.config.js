import { resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

const root = fileURLToPath(new URL('.', import.meta.url))
const pages = ['home', 'tutorial', 'download', 'deploy', 'faq']

export default defineConfig({
  plugins: [vue()],
  appType: 'mpa',
  server: { host: '127.0.0.1', port: 5175, strictPort: true },
  build: {
    rolldownOptions: {
      input: Object.fromEntries(pages.map(name => [
        name, resolve(root, name === 'home' ? 'index.html' : name + '/index.html'),
      ])),
    },
  },
})
