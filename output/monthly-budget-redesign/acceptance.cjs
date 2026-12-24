const fs = require('node:fs')
const path = require('node:path')
const assert = require('node:assert/strict')
const { chromium } = require(process.env.ITEM20_PLAYWRIGHT)
const vault = 'D:/ERP/instance/item20-tour-polish-workshop'
const fixture = JSON.parse(fs.readFileSync(vault + '/monthly-fixture.json'))
const password = fs.readFileSync(vault + '/review-password.txt', 'utf8')
const base = 'http://127.0.0.1:5206'
const report = { fixture, actions: [], screenshots: [], errors: [] }
const flush = () => fs.writeFileSync(path.join(__dirname, 'acceptance.json'), JSON.stringify(report, null, 2))
let browser
async function login(role, width = 1440) {
  const context = await browser.newContext({ viewport: { width, height: width === 1440 ? 960 : 650 } })
  const page = await context.newPage()
  page.on('pageerror', error => report.errors.push(error.message))
  await page.goto(base + '/')
  await page.locator('input[autocomplete=username]').fill('m18-' + role)
  await page.locator('input[type=password]').fill(password)
  await page.locator('select').first().selectOption(role)
  await page.getByRole('button', { name: '登录', exact: true }).click()
  await page.locator('.workspace-view:visible').waitFor()
  await page.getByRole('button', { name: '总引导', exact: true }).waitFor()
  const guide = page.getByRole('dialog', { name: /^总引导/ })
  if (await guide.isVisible()) await guide.getByRole('button', { name: '关闭总引导' }).click()
  return page
}
async function shot(page, name) {
  await page.screenshot({ path: path.join(__dirname, name + '.png'), fullPage: true })
  report.screenshots.push(name)
  flush()
}
async function detail(page, period = fixture.period) {
  const response = await page.request.get(base + '/api/erp/monthly/projects/' + fixture.project + '/?month=' + period)
  assert.equal(response.status(), 200)
  return await response.json()
}
async function post(page, endpoint, body, expected = 200) {
  const result = await page.evaluate(async ({ endpoint, body }) => {
    const csrf = document.cookie.split('; ').find(value => /_csrf=/.test(value))?.split('=').slice(1).join('=')
    const response = await fetch('/api/erp/' + endpoint + '/', { method: 'POST', headers: {
      'Content-Type': 'application/json', 'X-CSRFToken': decodeURIComponent(csrf || ''),
    }, body: JSON.stringify(body) })
    return { status: response.status, data: await response.json() }
  }, { endpoint, body })
  assert.equal(result.status, expected, JSON.stringify({ endpoint, result }))
  report.actions.push({ endpoint, status: result.status, id: result.data.id })
  flush()
  return result.data
}
const monthly = action => 'monthly/projects/' + fixture.project + '/' + action
const url = period => base + '/monthly/?project=' + fixture.project + '&month=' + period
async function saveUI(page) {
  await page.getByRole('button', { name: '保存预算草稿', exact: true }).click()
  await page.getByRole('status').filter({ hasText: '草稿已保存。' }).waitFor()
  await page.getByRole('button', { name: '提交财务审核', exact: true }).waitFor()
}

;(async () => {
  browser = await chromium.launch({ channel: 'msedge' })
  try {
    const lead = await login('lead')
    await lead.goto(url(fixture.period))
    await lead.getByRole('heading', { name: '全年收支预算', exact: true }).waitFor()
    console.log('INITIAL', (await lead.locator('.annual-budget-panel').innerText()).slice(0,260), 'BUTTONS', await lead.getByRole('button',{name:'录入该月预算',exact:true}).count())
    await shot(lead, '01-desktop-annual-before-entry')
    await lead.getByRole('button', { name: '录入该月预算', exact: true }).click()
    const amounts = { '软件收入（元）': '100000', '硬件收入（元）': '20000', '人力成本（元）': '20000', '采购成本（元）': '10000', '其他成本（元）': '0' }
    for (const [name, amount] of Object.entries(amounts)) await lead.getByLabel(name, { exact: true }).fill(amount)
    await lead.getByLabel('本月说明', { exact: true }).fill('软件定制与配套硬件预算')
    await lead.getByLabel('预算编制或调整说明', { exact: true }).fill('分月收入与成本，按交付计划编制')
    await lead.getByRole('button', { name: '上个月', exact: true }).click()
    await lead.getByRole('button', { name: '录入该月预算', exact: true }).click()
    for (const [name, amount] of Object.entries({ '软件收入（元）': '80000', '硬件收入（元）': '10000', '人力成本（元）': '12000', '采购成本（元）': '5000', '其他成本（元）': '1000' })) {
      await lead.getByLabel(name, { exact: true }).fill(amount)
    }
    await lead.getByLabel('本月说明', { exact: true }).fill('独立月份成本超预算对比')
    await lead.getByRole('button', { name: '下个月', exact: true }).click()
    assert.equal(await lead.getByLabel('软件收入（元）', { exact: true }).inputValue(), '100000')
    const table = lead.getByRole('table', { name: '全年预算明细，单位元' })
    assert.equal(await table.locator('tbody tr').count(), 12)
    const totals = await table.locator('tfoot').innerText()
    assert(totals.includes('210,000') && totals.includes('48,000') && totals.includes('162,000'), totals)
    await shot(lead, '02-desktop-two-month-draft')
    await saveUI(lead)
    const old = await detail(lead)
    await post(lead, monthly('save-budget'), { token: 'stale', lines: old.draft.lines, note: 'stale' }, 409)
    await lead.getByRole('button', { name: '提交财务审核', exact: true }).click()
    await lead.getByRole('status').filter({ hasText: '已提交财务审核。' }).waitFor()
    const finance = await login('finance')
    await finance.goto(url(fixture.period))
    await finance.getByRole('button', { name: '冻结预算', exact: true }).waitFor()
    await finance.getByLabel('退回原因', { exact: false }).fill('补充采购依据')
    await finance.getByRole('button', { name: '退回预算', exact: true }).click()
    await finance.getByRole('status').filter({ hasText: '已退回项目负责人。' }).waitFor()
    await shot(finance, '03-finance-returned')
    await lead.reload()
    await lead.getByRole('heading', { name: '全年收支预算', exact: true }).waitFor()
    await lead.getByLabel('预算编制或调整说明', { exact: true }).fill('已核对并补齐采购依据')
    await saveUI(lead)
    await lead.getByRole('button', { name: '提交财务审核', exact: true }).click()
    await lead.getByRole('status').filter({ hasText: '已提交财务审核。' }).waitFor()
    await finance.reload()
    await finance.getByRole('button', { name: '冻结预算', exact: true }).click()
    await finance.getByRole('status').filter({ hasText: '月度预算已冻结。' }).waitFor()
    const frozen = (await detail(finance)).frozen
    report.frozen = frozen
    await shot(finance, '04-finance-frozen-annual')
    const mobile = await login('lead', 390)
    await mobile.goto(url(fixture.period))
    await mobile.getByRole('heading', { name: '全年收支预算', exact: true }).waitFor()
    await shot(mobile, '05-mobile-frozen-annual')
    await mobile.getByRole('button', { name: '从冻结版本新建草稿', exact: true }).click()
    await mobile.getByLabel('软件收入（元）', { exact: true }).fill('100000.01')
    await mobile.getByLabel('预算编制或调整说明', { exact: true }).fill('手机填写和切月保存验证，独立草稿')
    await mobile.getByRole('button', { name: '上个月', exact: true }).click()
    await mobile.getByRole('button', { name: '下个月', exact: true }).click()
    assert.equal(await mobile.getByLabel('软件收入（元）', { exact: true }).inputValue(), '100000.01')
    await shot(mobile, '06-mobile-editable-fields')
    await saveUI(mobile)
    assert.deepEqual((await detail(mobile)).frozen, frozen)
    const member = await login('member')
    const resource = await login('resource')
    for (const [period, count, expense] of [[fixture.period, 5, 2000], [fixture.second, 8, 3000]]) {
      for (let offset = 0; offset < count; offset++) {
        const entry = await post(member, 'actions/entry', { project: fixture.project, day: period + '-' + String(offset + 5).padStart(2, '0'),
          stage: '开发', task: '接口开发', description: '软件定制实际交付', minutes: 480, expense, expense_category: 'PURCHASE' })
        await post(lead, 'actions/review', { project: fixture.project, id: entry.id, decision: 'approved' })
        await post(resource, 'actions/review', { project: fixture.project, id: entry.id, decision: 'approved' })
        await post(finance, 'actions/post', { project: fixture.project, id: entry.id })
      }
      const evidence = await post(finance, 'revenue/actions/evidence', { project: fixture.project, kind: 'acceptance', reference: 'WORKSHOP-' + period,
        amount: period === fixture.period ? 150000 : 90000, expectedOn: period + '-16' }, 201)
      for (const [key, amount] of period === fixture.period ? [['base',100000],['addition',50000]] : [['base',90000]]) {
        await post(finance, 'revenue/actions/recognize', { project: fixture.project, evidence: evidence.id, requestKey: period + '-' + key,
          amount, recognizedOn: period + '-16' }, 201)
      }
      const comparison = (await detail(lead, period)).comparison
      assert.equal(comparison.blocked, false)
      if (period === fixture.period) {
        assert.equal(comparison.actual.revenue, '150000.00')
        assert.equal(comparison.actual.labor, '20000.00')
        assert.equal(comparison.actual.gross, '120000.00')
      } else {
        assert(Number(comparison.actual.cost) > Number(comparison.budget.cost))
      }
      const submitted = await post(lead, monthly('submit-final'), { month: period, token: comparison.token, review: null,
        note: period === fixture.period ? '月中增补五万元已签收，人力未增加。' : '工时和采购超过预算，已核对实际依据。' }, 201)
      await post(finance, monthly('confirm-final'), { month: period, token: comparison.token, review: submitted.id, note: '核对冻结预算及已入账确认依据。' }, 201)
      report[period] = (await detail(finance, period)).comparison
    }
    await finance.goto(url(fixture.period) + '&section=final')
    await finance.getByRole('heading', { name: fixture.period + ' 月度决算', exact: true }).waitFor()
    await shot(finance, '07-actual-income-addition-unchanged-labor')
    await finance.goto(url(fixture.second) + '&section=final')
    await finance.getByRole('heading', { name: fixture.second + ' 月度决算', exact: true }).waitFor()
    await shot(finance, '08-actual-cost-overrun')
    assert.deepEqual((await detail(finance)).frozen, frozen)
    report.passed = true
    flush()
  } catch (error) { report.failure = error.stack; flush(); throw error }
  finally { await browser?.close() }
})().catch(error => { console.error(error); process.exitCode = 1 })
