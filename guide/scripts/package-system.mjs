import { execFileSync } from 'node:child_process'
import { createHash } from 'node:crypto'
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'

const guide = new URL('../', import.meta.url)
const repository = new URL('../', guide)
const release = JSON.parse(readFileSync(new URL('release.json', guide), 'utf8'))
const directory = new URL('public/releases/', guide)
const archive = new URL(release.file, directory)
mkdirSync(directory, { recursive: true })
execFileSync('git', [
  'archive', '--format=zip', '--prefix=erp-finance/', '--output=' + fileURLToPath(archive),
  release.commit, '.gitignore', 'README.md', 'agent.md', 'requirements-django.txt',
  'requirements.txt', 'manage.py', 'finance_site', 'contacts', 'operations', 'frontend',
  'run.py', 'src', 'tests',
], { cwd: fileURLToPath(repository), stdio: 'inherit' })
const bytes = readFileSync(archive)
const sha256 = createHash('sha256').update(bytes).digest('hex')
writeFileSync(new URL('release-info.json', directory), JSON.stringify({ ...release, bytes: bytes.length, sha256 }))
writeFileSync(new URL(release.file + '.sha256', directory), sha256 + '  ' + release.file + '\n')
