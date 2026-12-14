const assert = require('node:assert/strict')

async function main() {
  const base = process.env.ERP_TEST_FRONTEND
  if (!base) throw new Error('Set ERP_TEST_FRONTEND to a dedicated, disposable test instance.')
  const { chromium } = require(process.env.ERP_PLAYWRIGHT_MODULE || 'playwright')
  const browser = await chromium.launch({
    channel: process.env.ERP_BROWSER_CHANNEL || undefined,
    args: ['--disable-extensions', '--disable-features=EdgeImportOnFirstRun,msEdgeSidebarV2'],
  })
  try {
    const page = await browser.newPage()
    const subject = 'E2E contact retry ' + Date.now()
    const keys = []
    const ids = []
    const statuses = []
    await page.route('**/api/contact-submissions/', async route => {
      keys.push(route.request().headers()['idempotency-key'])
      const response = await route.fetch()
      statuses.push(response.status())
      ids.push((await response.json()).id)
      if (keys.length === 1) await route.abort('failed')
      else await route.fulfill({ response })
    })
    await page.goto(new URL('/contact/', base).href)
    await page.getByLabel('登录角色').selectOption('member')
    await page.getByLabel('账号').fill(process.env.ERP_TEST_MEMBER_USER || 'web-member')
    await page.getByLabel('密码').fill(process.env.ERP_TEST_MEMBER_PASSWORD || '')
    await page.getByRole('button', { name: '登录', exact: true }).click()
    await page.locator('#name').fill('测试联系人')
    await page.locator('#email').fill('test@example.invalid')
    await page.locator('#subject').fill(subject)
    await page.locator('#message').fill('模拟保存成功但响应丢失。')
    const submit = page.getByRole('button', { name: '提交表单' })
    await submit.click()
    await page.getByRole('alert').waitFor()
    assert.equal(await page.locator('#subject').inputValue(), subject)
    await submit.click()
    const receipt = await page.getByRole('status').textContent()
    assert.ok(keys[0])
    assert.equal(keys[1], keys[0])
    assert.deepEqual(statuses, [201, 200])
    assert.equal(ids[0], ids[1])
    assert.match(receipt, new RegExp('#' + ids[0] + '。'))
    console.log('Contact retry retained one record and reused the original receipt.')
  } finally {
    await browser.close()
  }
}

main().catch(error => {
  console.error(error)
  process.exitCode = 1
})
