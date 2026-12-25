import { resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

const root = fileURLToPath(new URL('.', import.meta.url))
const backend = process.env.ERP_BACKEND_URL || 'http://127.0.0.1:8010'
const proxy = { '/api': backend, '/admin': backend, '/static/admin': backend }
const entries = ['index', 'organization', 'projects', 'budgets', 'timesheets', 'costs', 'reports',
  'monthly', 'system', 'final-accounts', 'contact', 'guide', 'workbench', 'portfolio', 'requirements',
  'topics', 'stories', 'iterations', 'system-versions', 'workflow-templates', 'delivery-audit']

export default defineConfig({
  plugins: [vue()],
  appType: 'mpa',
  server: { host: '127.0.0.1', port: Number(process.env.ERP_FRONTEND_PORT || 5173), strictPort: true, proxy },
  preview: { proxy },
  build: {
    rolldownOptions: {
      input: Object.fromEntries(entries.map(name => [
        name, resolve(root, name === 'index' ? 'index.html' : `${name}/index.html`),
      ])),
    },
  },
})
