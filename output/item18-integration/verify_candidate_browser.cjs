const { chromium } = require('playwright')
const assert = require('node:assert/strict')
const fs = require('node:fs/promises')

const base = 'http://127.0.0.1:15282'
const out = 'D:/ERP/output/item18-integration'
const fixture = require('./candidate.local.json')
const project = require('./candidate-fixture.json')
const evidence = { checks: [], screenshots: [] }

async function login(browser, role) {
  const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } })
  const page = await context.newPage()
  page.setDefaultTimeout(16000)
  await page.goto(base)
  const form = page.locator('form.role-form')
  await form.locator('select').selectOption(role)
  await page.locator('input[autocomplete="username"]').fill('m18-' + role)
  await page.locator('input[type="password"]').fill(fixture.password)
  await page.locator('button[type="submit"]').click()
  await page.locator('.user-name').waitFor()
  return page
}

async function shot(page, name) {
  await page.screenshot({ path: out + '/' + name + '.png', fullPage: true })
  evidence.screenshots.push(name + '.png')
}

(async () => {
  const browser = await chromium.launch({ channel: 'msedge', headless: true })
  try {
    const lead = await login(browser, 'lead')
    assert.equal(await lead.title(), '首页 | 伍德项目成本管理系统')
    await lead.locator('.monthly-queue').getByText('编制月度预算', { exact: true }).waitFor()
    assert.equal(
      await lead.locator('nav.side-nav').getByRole('link', { name: '月度项目工作', exact: true }).count(),
      1,
    )
    await lead.getByRole('link', { name: /^编制月度预算 M18-CUSTOM$/ }).click()
    await lead.locator('.monthly-project').getByText('M18-CUSTOM', { exact: true }).waitFor()
    await lead.locator('nav.monthly-tabs').getByRole('link', { name: '月度决算' }).waitFor()
    evidence.checks.push('role landing task, monthly navigation and direct project link')
    await lead.goto(base + '/budgets/')
    await lead.getByRole('link', { name: '月度预算和决算', exact: true }).waitFor()
    await lead.goto(base + '/projects/')
    await lead.getByRole('link', { name: '月度收支', exact: true }).waitFor()
    evidence.checks.push('budget and project monthly entries')
    await lead.setViewportSize({ width: 390, height: 844 })
    await lead.goto(base + `/monthly/?project=${project.project}&month=${project.month}&section=final`)
    await lead.getByRole('heading', { name: project.month + ' 月度决算' }).waitFor()
    const layout = await lead.evaluate(() => ({
      width: window.innerWidth,
      scrollWidth: document.documentElement.scrollWidth,
    }))
    assert.equal(layout.scrollWidth, layout.width)
    evidence.checks.push('narrow page has no outer horizontal overflow')
    await shot(lead, 'lead-monthly-narrow')

    const finance = await login(browser, 'finance')
    await finance.goto(base + `/monthly/?project=${project.project}&month=${project.month}&section=budget`)
    await finance.getByText('冻结基线 #', { exact: false }).waitFor()
    assert.equal(await finance.getByRole('button', { name: '冻结预算', exact: true }).count(), 0)
    evidence.checks.push('finance sees frozen baseline and has no duplicate freeze control')

    const management = await login(browser, 'management')
    await management.goto(base + '/monthly/?month=' + project.month)
    await management.getByRole('link', { name: /^跟进预算毛利预警 M18-CUSTOM$/ }).click()
    await management.getByRole('heading', { name: project.month + ' 毛利预警' }).waitFor()
    const managementText = await management.locator('main').innerText()
    assert.match(managementText, /预算毛利率\s+70\.00%/)
    assert.match(managementText, /警戒线\s+75%/)
    assert.doesNotMatch(managementText, /已确认 \/ 已入账实际/)
    evidence.checks.push('management alert projection shows budget margin and threshold only')
    await shot(management, 'management-alert')
    await management.goto(base + '/costs/')
    await management.getByText('当前角色无此页面权限', { exact: true }).waitFor()
    evidence.checks.push('management is denied the original costs ledger page')
  } finally {
    await browser.close()
  }
  await fs.writeFile(out + '/browser-evidence.json', JSON.stringify(evidence, null, 2))
  console.log('Candidate browser checks passed:', evidence.checks.length)
})().catch(error => {
  console.error(error)
  process.exitCode = 1
})
