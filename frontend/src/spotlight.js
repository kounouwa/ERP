import { driver } from 'driver.js'
import 'driver.js/dist/driver.css'
import './guide-ui.css'

let owner

export function startSpotlight(stop) {
  if (owner) return false
  owner = stop
  return true
}

export function endSpotlight(stop) {
  if (owner === stop) owner = undefined
}

export function spotlightRunning() {
  return Boolean(owner)
}

export function findAnchor(root, selectors) {
  if (!root || !selectors) return undefined
  for (const selector of selectors.split(',')) {
    for (const element of root.querySelectorAll(selector)) {
      const target = element.matches('label') ? element.control : element
      if (target?.checkVisibility() && !target.matches(':disabled,[aria-disabled="true"],input[readonly]')) return target
    }
  }
}

export function demoCard(container, title) {
  const card = document.createElement('div')
  card.className = 'guide-demo-card'
  card.innerHTML = '<strong>流程演示</strong><span></span>'
  card.querySelector('span').textContent = title
  container.prepend(card)
  return card
}

function positionPopover(wrapper, arrow, target) {
  const bounds = target.getBoundingClientRect()
  const margin = 10
  const gap = 10
  const below = innerHeight - margin - bounds.bottom - gap
  const above = bounds.top - gap - margin
  wrapper.style.maxHeight = ''
  arrow.style.visibility = ''
  if (Math.max(above, below) < 168) return
  const placeBelow = below >= above
  const available = placeBelow ? below : above
  wrapper.style.maxHeight = Math.floor(available) + 'px'
  const popover = wrapper.getBoundingClientRect()
  const left = Math.max(margin, Math.min(bounds.left, innerWidth - margin - popover.width))
  wrapper.style.left = left + 'px'
  wrapper.style.right = 'auto'
  const top = placeBelow ? bounds.bottom + gap : bounds.top - gap - popover.height
  wrapper.style.top = Math.max(margin, Math.min(top, innerHeight - margin - popover.height)) + 'px'
  wrapper.style.bottom = 'auto'
  arrow.style.visibility = 'hidden'
}

export function renderSpotlight({ target, title, description, note, index, total, move, finish, dismissed, missing, canDismiss }) {
  const step = { element: target, popover: { title: ' ', description: ' ', side: 'bottom', align: 'start' } }
  const tour = driver({
    animate: false, allowClose: true, allowScroll: true, focus: 'popover',
    overlayOpacity: 0.62, overlayClickBehavior: 'none', disableActiveInteraction: true,
    stagePadding: 4, stageRadius: 5, popoverOffset: 8,
    scrollIntoView: false,
    showButtons: ['previous', 'next', 'close'], popoverClass: 'erp-guide-popover', showProgress: true,
    progressText: '第 {{current}} 步 / 共 {{total}} 步', closeBtnLabel: '关闭演示',
    prevBtnText: '上一步', nextBtnText: '下一步', doneBtnText: '完成',
    onPrevClick: () => { if (index > 0) move(index - 1) },
    onNextClick: () => { if (index + 1 < total) move(index + 1) },
    onDoneClick: () => finish('completed', controls),
    onDestroyed: () => {
      window.removeEventListener('keydown', onEscape, true)
      dismissed()
    },
    onElementMissing: () => { missing(); return false },
    onPopoverPositioned: ({ wrapper, arrow }) => positionPopover(wrapper, arrow, target),
    onPopoverRender: ({ wrapper, title: heading, description: content, footerButtons, nextButton, previousButton, closeButton, progress }) => {
      heading.style.display = ''
      heading.textContent = title
      content.style.display = ''
      const stepText = document.createElement('p')
      stepText.textContent = description
      content.replaceChildren(stepText)
      if (note) {
        const hint = document.createElement('p')
        hint.className = 'guide-spotlight-note'
        hint.textContent = note
        content.append(hint)
      }
      content.append(controls.message)
      const skip = document.createElement('button')
      skip.type = 'button'
      skip.className = 'driver-popover-footer-btn erp-guide-skip'
      skip.textContent = '跳过'
      skip.addEventListener('click', () => finish('skipped', controls))
      footerButtons.prepend(skip)
      controls.buttons = [skip, nextButton, previousButton, closeButton]
      progress.setAttribute('aria-live', 'polite')
      wrapper.setAttribute('lang', 'zh-CN')
    },
    // The current Vue target is resolved before Driver positions the mask.
    steps: Array.from({ length: total }, () => step),
  })
  function onEscape(event) {
    if (event.key !== 'Escape') return
    event.preventDefault()
    event.stopImmediatePropagation()
    if (!canDismiss || canDismiss()) tour.destroy()
  }
  window.addEventListener('keydown', onEscape, true)
  const controls = { message: document.createElement('p'), buttons: [] }
  controls.message.className = 'erp-guide-error'
  controls.message.setAttribute('role', 'alert')
  const bounds = target.getBoundingClientRect()
  const header = document.querySelector('.topbar, .guide-top')?.getBoundingClientRect().bottom || 0
  if (innerWidth <= 600 || bounds.top < header + 12 || bounds.bottom > innerHeight - 12 || bounds.left < 0 || bounds.right > innerWidth) {
    target.scrollIntoView({ behavior: 'instant', block: 'center', inline: 'nearest' })
  }
  tour.drive(index)
  return tour
}
