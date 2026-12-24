const assert = require('node:assert/strict')
const fs = require('node:fs')
const { chromium } = require(process.env.PW_WORKSHOP)
const readable = require('../item20-tour-polish-workshop/readable.cjs')

const base = 'http://127.0.0.1:5173'
const vault = 'D:/ERP/instance/item20-tour-polish-workshop'
const output = __dirname
const after = process.argv[2] !== 'before'
const evidence = []

async function open(browser, role, width, height) {
  const context = await browser.newContext({viewport: {width, height}, storageState: vault + '/formal-' + role + '.json'})
  await context.route('**/api/**', route => route.request().method() === 'GET' ? route.continue() : route.abort())
  return context
}

;(async () => {
  const browser = await chromium.launch({channel: 'msedge'})
  try {
    for (const [width, height] of [[1440, 960], [390, 650], [320, 460]]) {
      const context = await open(browser, 'admin', width, height)
      const page = await context.newPage()
      const monthList = await (await context.request.get(base + '/api/erp/monthly/tasks/')).json()
      assert(monthList.projects.some(item => item.id === 6), 'Expected formal project is unavailable')
      const id = 6
      await page.goto(base + '/monthly/?project=' + id + '&month=' + monthList.month)
      const panel = page.locator('.monthly-panel:visible').first()
      await panel.waitFor()
      const record = {width, height, project: id, url: page.url()}
      if (after) {
        await page.getByRole('heading', {name: '全年收支预算', exact:true}).waitFor()
        const table = page.getByRole('table', {name:'全年预算明细，单位元'})
        assert.equal(await table.locator('tbody tr').count(), 12)
        const scroll = table.locator('..')
        record.table = await scroll.evaluate(el => {
          const th = el.querySelector('tbody th')
          const left = th.getBoundingClientRect().left
          el.scrollLeft = el.scrollWidth
          const report = {outer:document.documentElement.scrollWidth, viewport:innerWidth, scrollLeft:el.scrollLeft,
            scrollWidth:el.scrollWidth, clientWidth:el.clientWidth, sticky:Math.abs(left - th.getBoundingClientRect().left) < 1}
          el.scrollLeft = 0
          return report
        })
        assert(record.table.outer <= width + 1, JSON.stringify(record.table))
        if (width < 600) assert(record.table.scrollLeft > 0 && record.table.sticky, JSON.stringify(record.table))
        await page.getByRole('button', {name:'上个月', exact:true}).click()
        assert.notEqual(await page.getByLabel('预算月份', {exact:true}).inputValue(), monthList.month)
        await page.getByRole('button', {name:'下个月', exact:true}).click()
        assert.equal(await page.getByLabel('预算月份', {exact:true}).inputValue(), monthList.month)
      }
      await page.screenshot({path:output + '/formal-budget-' + (after ? 'after-' : 'before-') + width + '.png', fullPage:true})
      await page.getByRole('button', {name:'月度预算教程', exact:true}).click()
      const help = page.getByRole('dialog', {name:'月度预算教程', exact:true})
      await help.locator('.help-terms dt').first().scrollIntoViewIfNeeded()
      await help.screenshot({path:output + '/help-layout-' + (after ? 'after-' : 'before-') + width + '.png'})
      if (after) {
        record.help = await readable(help)
        const terms = record.help.filter(row => row.text.includes('财务审核通过后锁定'))
        assert(terms.length === 1 && terms[0].width >= (width < 600 ? width * .65 : 500), JSON.stringify(terms))
        await help.getByRole('button', {name:'开始聚光演示'}).click()
        const spotlight = page.locator('.driver-popover')
        await spotlight.waitFor()
        await spotlight.getByRole('button', {name:'下一步', exact:true}).click()
        await page.locator('.driver-popover-progress-text').filter({hasText: /^第 2 步/}).waitFor()
        record.spotlight = await readable(spotlight)
        await page.keyboard.press('Escape')
        await spotlight.waitFor({state:'hidden'})
        const admin = await open(browser, 'admin', width, height)
        const adminPage = await admin.newPage()
        const org = await (await admin.request.get(base + '/api/erp/organization/')).json()
        const company = org.companies.find(item => item.id === org.defaultCompanyId)
        assert.equal(company?.name, 'WDERP 本机演示公司')
        await adminPage.goto(base + '/admin/operations/project/add/')
        assert.equal(await adminPage.locator('#id_company').inputValue(), String(company.id))
        assert.equal(await adminPage.locator('input[name=code]').count(), 0)
        record.defaultCompany = company.name
        await admin.close()
      }
      evidence.push(record)
      await context.close()
    }
  } finally {
    fs.writeFileSync(output + '/formal-edge-' + (after ? 'after' : 'before') + '.json', JSON.stringify(evidence, null, 2))
    await browser.close()
  }
})().catch(error => { console.error(error); process.exitCode = 1 })
