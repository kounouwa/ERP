const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { chromium } = require(process.env.ITEM20_PLAYWRIGHT)
const readable = require('./readable.cjs')
const output = __dirname
const privateDir = path.resolve(output, '../../instance/item20-tour-polish-workshop')
const mode = process.argv[2] || 'isolated'
const size = process.argv[3] || '1440'
const run = mode + '-' + size
const formal = mode === 'formal'
const base = process.env.WORKSHOP_BASE || 'http://127.0.0.1:' + (formal ? '5173' : '5201')
const password = formal ? undefined : fs.readFileSync(path.join(privateDir, 'review-password.txt'), 'utf8')
const evidence = { mode, origin: base, roles: {} }
const reports = { company:'公司综合', department:'部门成本', project:'项目成本', budget:'预算执行', person:'人员工时成本', expense:'费用统计', allocation:'分摊明细', final:'项目决算' }
const orgTabs = { departments:'部门', companies:'公司', staff:'员工档案', appointments:'任职记录', positions:'岗位', costCenters:'成本中心', projects:'项目档案', assignments:'项目成员与角色', stages:'项目阶段', tasks:'项目任务', expenseCategories:'费用类别', rates:'有效费率', allocationRules:'分摊规则', departmentScopes:'部门授权', managementScopes:'管理范围' }
let currentCase = ''

;(async () => {
  const browser = await chromium.launch({ channel: 'msedge' })
  evidence.browser = browser.version()
  try {
    for (const role of formal ? ['lead','finance','management','admin'] : ['lead','finance','management','admin','member','resource']) {
      currentCase = role
      const stateFile = path.join(privateDir, 'formal-' + role + '.json')
      const context = await browser.newContext({ viewport: { width: Number(size), height: Number(size) === 1440 ? 960 : Number(size) === 390 ? 650 : 460 }, ...(formal ? { storageState: stateFile } : {}) })
      if (formal) await context.addInitScript(() => {
        const original = fetch
        window.fetch = (resource, options) => String(resource).includes('/api/erp/usage-guide/') && options?.method === 'POST'
          ? Promise.resolve(new Response('{}', { status: 200 })) : original(resource, options)
      })
      const page = await context.newPage()
      const row = { pages: [], errors: [], tours: [] }
      page.on('pageerror', e => row.errors.push(String(e)))
      evidence.roles[role] = row
      const report = () => fs.writeFileSync(path.join(output, run + '-browser.json'), JSON.stringify(evidence, null, 2))
      const shot = name => page.screenshot({ path: path.join(output, run + '-' + role + '-' + name + '.png') })
      await page.goto(base + '/')
      if (!formal) {
        const account = page.locator('input[autocomplete=username]')
        await account.fill('review-' + role)
        await page.locator('input[type=password]').fill(password)
        await page.locator('select').first().selectOption(role)
        await page.getByRole('button', { name: '登录', exact: true }).click()
      }
      const overviewButton = page.getByRole('button', { name: '总引导', exact: true })
      const overview = page.getByRole('dialog', { name: /^总引导/ })
      await overviewButton.waitFor()
      const status = await (await context.request.get(base + '/api/erp/session/')).json()
      if (!status.account.guideSeen) await overview.waitFor()
      const automatic = await overview.isVisible()
      row.automatic = automatic
      if (!status.account.guideSeen) assert.equal(automatic, true)
      if (!automatic) await overviewButton.click()
      await overview.waitFor()
      row.overviewLayout = await readable(overview)
      row.directory = await overview.getByRole('link').evaluateAll(links => links.map(a => [a.getAttribute('href'), a.textContent.trim()]))
      const { account } = await (await context.request.get(base + '/api/erp/session/')).json()
      assert.equal(account.role, role)
      row.allowedMenus = account.menus
      row.allowedReports = account.reports
      for (const [link] of row.directory) {
        const url = new URL(link, base)
        const name = url.pathname.split('/')[1] || 'home'
        if (name === 'reports') assert(account.reports.includes(url.searchParams.get('kind')))
        else if (name === 'final-accounts') assert(account.reports.includes('final'))
        else assert(account.menus.includes(name))
      }
      if (['lead','finance','management'].includes(role)) await shot('overview')
      assert(await overview.getByRole('button', { name: '开始聚光演示' }).isVisible())
      await overview.getByRole('button', { name: '开始聚光演示' }).click()
      const spotlight = page.locator('.driver-popover')
      await spotlight.waitFor()
      async function readSpotlight() {
        await readable(spotlight)
        return await page.evaluate(() => {
          const target = document.querySelector('.driver-active-element')
          const pop = document.querySelector('.driver-popover')
          const content = pop.querySelector('.driver-popover-description'); const heading = pop.querySelector('.driver-popover-title')
          const box = pop.getBoundingClientRect()
          const rect = target?.getBoundingClientRect()
          const controls = [...document.querySelectorAll('.driver-popover button')].filter(x => x.checkVisibility() && !x.disabled && x.getAttribute('aria-disabled') !== 'true')
          return { step: heading.textContent, description: content.textContent, target: target?.dataset.guide || target?.dataset.tutorial || target?.tagName, demo:!!target?.matches('.guide-demo-card'), progress: pop.querySelector('.driver-popover-progress-text').textContent, clip:content.scrollWidth > content.clientWidth + 1 || heading.scrollWidth > heading.clientWidth + 1 || !content.textContent.trim(), focus:pop.contains(document.activeElement),
            fits: box.left >= 0 && box.right <= innerWidth + 1 && box.top >= 0 && box.bottom <= innerHeight + 1,
            targetVisible: rect && rect.bottom > 0 && rect.top < innerHeight && rect.right > 0 && rect.left < innerWidth,
            overlaps: rect && rect.left < box.right && rect.right > box.left && rect.top < box.bottom && rect.bottom > box.top,
            controlsReachable: controls.every(control => { const b = control.getBoundingClientRect(); return control.contains(document.elementFromPoint(b.x + b.width/2, b.y + b.height/2)) }) }
        })
      }
      row.tours.push(await readSpotlight())
      if (['lead','finance','management'].includes(role)) await shot('spotlight')
      const before = row.tours[0].step
      await spotlight.getByRole('button', { name: '下一步', exact: true }).click()
      await page.waitForFunction(title => document.querySelector('.driver-popover-title')?.textContent && document.querySelector('.driver-popover-title').textContent !== title, before)
      row.tours.push(await readSpotlight())
      await spotlight.getByRole('button', { name: '上一步', exact: true }).click()
      await page.waitForFunction(title => document.querySelector('.driver-popover-title')?.textContent === title, before)
      if (['lead','finance','management'].includes(role)) {
        while (await spotlight.getByRole('button', { name: '下一步', exact: true }).isVisible()) {
          const title = (await readSpotlight()).step
          await spotlight.getByRole('button', { name: '下一步', exact: true }).click()
          await page.waitForFunction(value => document.querySelector('.driver-popover-title')?.textContent && document.querySelector('.driver-popover-title').textContent !== value, title)
          row.tours.push(await readSpotlight())
        }
        await spotlight.getByRole('button', { name: '完成', exact: true }).click()
      } else await page.keyboard.press('Escape')
      await spotlight.waitFor({state:'hidden'})
      if (!formal) {
        await page.waitForResponse(r => r.url().endsWith('/api/erp/usage-guide/'), { timeout: 1000 }).catch(() => {})
        assert.equal((await (await context.request.get(base + '/api/erp/session/')).json()).account.guideSeen, true)
      }
      await page.goto(base + '/')
      await overviewButton.waitFor()
      await page.reload()
      await overviewButton.waitFor()
      row.reloadedPrompt = await overview.isVisible()
      if (!formal) assert.equal(row.reloadedPrompt, false)
      if (!row.reloadedPrompt) await overviewButton.click()
      await overview.getByRole('button', { name: '关闭总引导' }).click()
      await page.locator('details.user-menu summary').click()
      await page.getByRole('button', { name: '角色引导', exact: true }).click()
      await spotlight.waitFor()
      row.existingRoleTour = [await readSpotlight()]
      if (['lead','finance','management'].includes(role)) await shot('role-spotlight')
      while (await spotlight.getByRole('button', {name:'下一步',exact:true}).isVisible()) {
        const old = row.existingRoleTour.at(-1).progress
        await spotlight.getByRole('button', {name:'下一步',exact:true}).click()
        await page.waitForFunction(progress => { const value = document.querySelector('.driver-popover-progress-text')?.textContent; return value && value !== progress }, old)
        row.existingRoleTour.push(await readSpotlight())
      }
      await page.keyboard.press('Escape')
      await spotlight.waitFor({state:'hidden'})

      const menu = { projects:'/projects/', budgets:'/budgets/', timesheets:'/timesheets/', costs:'/costs/', organization:'/organization/', monthly:'/monthly/', system:'/system/' }
      const tests = [['/', role === 'management' ? [] : ['首页预算与成本']], ['/contact/', ['联系财务支持']]]
      if (['finance','admin','management'].includes(role)) tests[0][1].push('经营视图')
      if (['finance','admin'].includes(role)) tests[0][1].push('收入凭据与确认','预计完工成本')
      for (const [name, href] of Object.entries(menu)) {
        if (!account.menus.includes(name)) continue
        if (name === 'projects') tests.push([href, ['项目管理', ...(['finance','admin'].includes(role) ? ['项目计划维护'] : [])]])
        if (name === 'budgets') tests.push([href, ['预算管理']])
        if (name === 'timesheets') tests.push([href, ['工时与费用']])
        if (name === 'costs') tests.push([href, ['财务核算', ...(['finance','admin'].includes(role) ? ['间接成本分摊','项目最终决算'] : [])]])
        if (name === 'monthly') tests.push([href, role === 'management' ? ['预警待办与筛选','毛利预警'] : ['月度待办与筛选','月度预算','月度决算','毛利预警']])
        if (name === 'system') tests.push([href, ['系统管理']])
        if (name === 'organization') for (const [key, label] of Object.entries(orgTabs)) {
          if (key === 'rates' && !account.canViewRates || key === 'allocationRules' && !['finance','admin'].includes(role) || key.endsWith('Scopes') && role !== 'admin') continue
          tests.push([href + '?tab=' + key, [label]])
        }
      }
      for (const kind of account.reports.filter(kind => reports[kind])) tests.push([kind === 'final' ? '/final-accounts/' : '/reports/?kind=' + kind, [reports[kind]]])
      for (const [href, keys] of tests) {
        currentCase = role + ' ' + href
        await page.goto(base + href)
        await page.locator('.workspace-view:visible').waitFor()
        const entries = keys
        for (const key of [...new Set(entries)]) {
          currentCase = role + ' ' + href + ' ' + key
          const trigger = page.getByRole('button', { name: key.trim() + '教程', exact: true })
          await trigger.click({timeout: 6500})
          const dialog = page.getByRole('dialog', {name: key.trim() + '教程', exact: true})
          await dialog.waitFor()
          const width = await dialog.evaluate(el => { const r = el.getBoundingClientRect(); return r.x >= 0 && r.right < innerWidth && r.y >= 0 && r.bottom <= innerHeight && document.documentElement.scrollWidth <= innerWidth })
          assert(width, currentCase)
          const layout = await readable(dialog)
          const count = await dialog.locator('ol li').count()
          assert(count >= 1)
          const body = dialog.getByRole('region',{name:'教程正文'}); assert(await body.evaluate(el=>el.scrollWidth<=el.clientWidth+1));
          if (['月度预算','系统管理','收入凭据与确认'].includes(key) && ['lead','finance','admin'].includes(role)) await shot(key)
          const locate = dialog.getByRole('button', {name:'定位此步骤'})
          let anchor = null
          if (await locate.isVisible()) {
            await locate.click()
            if (!await dialog.isVisible()) {
              const target = page.locator('.page-help-highlight').last()
              anchor = await target.evaluate(el => ({ tag:el.tagName, guide:el.dataset.guide || el.dataset.tutorial || el.getAttribute('aria-label'), disabled:el.matches(':disabled') }))
              assert.equal(anchor.disabled, false)
            } else assert(await dialog.getByRole('status').isVisible())
          }
          if (await dialog.isVisible()) await dialog.getByRole('button', {name:'关闭教程'}).click()
          await trigger.click()
          await dialog.getByRole('button',{name:'开始聚光演示'}).click()
          await spotlight.waitFor()
          const steps = [await readSpotlight()]
          if (key === '月度预算' && role === 'lead' || key === '收入凭据与确认' && role === 'finance' || key === '毛利预警' && role === 'management') await shot(key+'-spotlight')
          for(let i=1;i<count;i++) {
            await spotlight.getByRole('button',{name:'下一步',exact:true}).click()
            steps.push(await readSpotlight())
          }
          assert.deepEqual(steps.map(info=>info.progress), Array.from({length:count},(_,i)=>'第 '+(i+1)+' 步 / 共 '+count+' 步'))
          await spotlight.getByRole('button',{name:'完成',exact:true}).click()
          await spotlight.waitFor({state:'hidden'})
          assert(await trigger.evaluate(el=>document.activeElement===el))
          assert.equal(await page.locator('.help-dialog[open], .guide-demo-card').count(),0)
          row.pages.push({ href, key: key.trim(), count, anchor, fits: width, layout, steps })
          report()
        }
      }
      for (const path of ['/system/','/organization/','/costs/']) {
        const key = path.split('/')[1]
        if (account.menus.includes(key)) continue
        await page.goto(base + path)
        await page.getByRole('heading', {name:'当前角色无此页面权限'}).waitFor()
        const response = await context.request.get(base + '/api/erp/' + (key === 'costs' ? 'ledger/?page=costs' : key + '/'))
        assert.equal(response.status(), 403)
      }
      const adminURL = formal ? base + '/admin/' : 'http://127.0.0.1:8101/admin/'
      await page.goto(adminURL)
      if (role === 'admin') {
        await page.getByText('WD财务系统管理后台', {exact:true}).first().waitFor()
        if (formal) {
          await page.goto(adminURL + 'operations/project/add/')
          await page.getByText('系统自动生成（从最大数字起降序发放）', {exact:true}).waitFor()
          assert.equal(await page.locator('input[name=code]').count(), 0)
          await shot('project-admin-number')
        }
      }
      else assert(page.url().includes('/admin/login/'))
      assert.deepEqual(row.errors, [])
      report()
      await context.close()
    }
  } catch (error) {
    evidence.error = currentCase + ' ' + error.message
    fs.writeFileSync(path.join(output, run + '-browser.json'), JSON.stringify(evidence, null, 2))
    throw error
  } finally { await browser.close() }
})().catch(e => { console.error(currentCase, e); process.exitCode = 1 })
