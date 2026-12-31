import './tutorial.css'
import { endSpotlight, renderSpotlight, startSpotlight } from './spotlight'

const searchInputs = [...document.querySelectorAll('#guide-search, #guide-search-mobile')]
const sections = [...document.querySelectorAll('[data-guide-section]')]
const emptyResult = document.querySelector('#search-empty')
const imagePreview = document.querySelector('#image-preview')
const previewImage = imagePreview.querySelector('img')
const mobileToc = document.querySelector('.mobile-toc')

function filterSections(value) {
  const term = value.trim().toLocaleLowerCase('zh-CN')
  let visible = 0
  for (const section of sections) {
    const matches = !term || section.textContent.toLocaleLowerCase('zh-CN').includes(term)
    section.hidden = !matches
    visible += Number(matches)
  }
  emptyResult.hidden = visible > 0
}

for (const input of searchInputs) input.addEventListener('input', () => filterSections(input.value))

for (const link of document.querySelectorAll('.guide-toc a, .mobile-toc nav a')) {
  link.addEventListener('click', () => {
    if (searchInputs.some(input => input.value)) {
      for (const input of searchInputs) input.value = ''
      filterSections('')
    }
    mobileToc.open = false
  })
}

for (const image of document.querySelectorAll('.screenshot-card img')) {
  image.addEventListener('click', () => {
    previewImage.src = image.src
    previewImage.alt = image.alt
    imagePreview.showModal()
  })
}

imagePreview.querySelector('button').addEventListener('click', () => imagePreview.close())
imagePreview.addEventListener('click', event => {
  if (event.target === imagePreview) imagePreview.close()
})

const downloadLinks = [
  document.querySelector('#source-download-aside'),
  document.querySelector('#source-download-hero'),
  document.querySelector('#source-download-section'),
]
const checksumLink = document.querySelector('#source-checksum-section')

// 旧 WDERP-source.zip 只包含早期演示代码，尚无与当前线上版本一致的源码包。
for (const link of downloadLinks) link.hidden = true
checksumLink.hidden = true
document.querySelector('#download-status').innerHTML = '<span class="download-orbit" aria-hidden="true">i</span><div><h3>当前站点不提供与线上版本一致的源码下载</h3><p>旧 WDERP-source.zip 仅作历史演示源码，不含月度工作台、研发交付和后续整改；请联系代码维护者获取带提交号、迁移清单和校验值的当前发布包。</p></div>'

const preview = document.querySelector('#manual-preview')
let tour
let illustratedSteps
function stopPreview() {
  const last = tour
  tour = undefined
  last?.destroy()
  endSpotlight(stopPreview)
  preview.focus({ preventScroll: true })
}

function showSection(index) {
  const last = tour
  tour = undefined
  last?.destroy()
  const { heading, description } = illustratedSteps[index]
  heading.scrollIntoView({ behavior: 'instant', block: 'center', inline: 'nearest' })
  tour = renderSpotlight({ target: heading, title: heading.textContent.trim(), description,
    index, total: illustratedSteps.length, move: showSection, finish: stopPreview,
    dismissed: () => { if (tour) stopPreview() }, missing: stopPreview })
}

preview.addEventListener('click', () => {
  if (!startSpotlight(stopPreview)) return
  filterSections('')
  for (const input of searchInputs) input.value = ''
  mobileToc.open = false
  illustratedSteps = sections.map(section => ({ heading: section.querySelector('h2'),
    description: section.querySelector('.section-lead')?.textContent.trim() || '在图文教程中查看这一节的步骤和说明。' }))
    .filter(({ heading }) => heading)
  showSection(0)
})

document.title = 'WD项目成本管理系统使用教程'
