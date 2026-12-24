const assert = require('node:assert/strict')

// Measure actual rendered glyphs, including inline descendants. A zero-width
// definition can have no horizontal overflow while every glyph forms a new line.
async function readable(root) {
  const selectors = 'h2,h3,p,dt,dd,li > button,.driver-popover-title,.driver-popover-description'
  const results = []
  for (const element of await root.locator(selectors).all()) {
    if (!await element.isVisible()) continue
    await element.scrollIntoViewIfNeeded()
    results.push(await element.evaluate(el => {
      const style = getComputedStyle(el)
      const box = el.getBoundingClientRect()
      const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT)
      const lines = new Map()
      const characters = []
      let node
      while ((node = walker.nextNode())) {
        for (let i = 0; i < node.length; i++) {
          if (!node.textContent[i].trim()) continue
          const range = document.createRange()
          range.setStart(node, i)
          range.setEnd(node, i + 1)
          const rect = range.getBoundingClientRect()
          if (!rect.height) continue
          const y = Math.round(rect.top)
          const line = lines.get(y) || { left: rect.left, right: rect.right, count: 0 }
          line.left = Math.min(line.left, rect.left)
          line.right = Math.max(line.right, rect.right)
          line.count++
          lines.set(y, line)
          characters.push(rect)
        }
      }
      const widths = [...lines.values()].map(line => line.right - line.left)
      const widest = Math.max(0, ...widths)
      const font = parseFloat(style.fontSize)
      const room = box.width - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight)
      const body = el.closest('.help-dialog-body, .driver-popover-description')
      const parent = body?.getBoundingClientRect()
      const text = el.textContent.trim()
      const narrow = text.length >= 12 && (room < font * 5 || lines.size > 2 && widest < font * 3)
      const outside = characters.some(r => r.left < box.left - 2 || r.right > box.right + 2)
      const sibling = el.nextElementSibling
      const other = sibling?.getBoundingClientRect()
      const overlap = other && Math.min(box.right, other.right) - Math.max(box.left, other.left) > 2 &&
        Math.min(box.bottom, other.bottom) - Math.max(box.top, other.top) > 2
      const clipped = parent && (Math.max(parent.top, box.top) >= Math.min(parent.bottom, box.bottom) ||
        box.left < parent.left - 2 || box.right > parent.right + 2)
      return { text: text.slice(0, 55), width: box.width, room, widest, ratio: widest / Math.max(1, room), lines: lines.size,
        narrow, outside, overlap: !!overlap, clipped: !!clipped }
    }))
  }
  const failures = results.filter(item => item.narrow || item.outside || item.overlap || item.clipped)
  assert.deepEqual(failures, [], JSON.stringify(failures))
  return results
}

module.exports = readable
