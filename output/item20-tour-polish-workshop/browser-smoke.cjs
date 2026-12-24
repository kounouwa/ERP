const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { chromium } = require(process.env.ITEM20_PLAYWRIGHT)
const readable = require('./readable.cjs')
const size = Number(process.argv[2]) || 390
const vault = path.resolve(__dirname,'../../instance/item20-tour-polish-workshop')
const base = process.env.WORKSHOP_BASE || 'http://127.0.0.1:5201'
const formal = process.argv[3] === 'formal'
;(async () => {
  const browser=await chromium.launch({channel:'msedge'})
  try {
    const page=await browser.newPage({viewport:{width:size,height:size === 1440 ? 960 : size === 390 ? 650 : 460}, ...(formal ? {storageState:path.join(vault,'formal-admin.json')} : {})})
    if (formal) await page.route('**/api/**', route => route.request().method() === 'GET' ? route.continue() : route.fulfill({json:{}}))
    page.on('pageerror',e=>console.error(e))
    await page.goto(base + '/')
    if (!formal) {
      await page.locator('input[autocomplete=username]').fill('review-admin')
      await page.locator('input[type=password]').fill(fs.readFileSync(path.join(vault,'review-password.txt'),'utf8'))
      await page.locator('select').first().selectOption('admin')
      await page.getByRole('button',{name:'登录',exact:true}).click()
    }
    const overall=page.getByRole('dialog',{name:/总引导/})
    await page.getByRole('button',{name:'总引导',exact:true}).waitFor()
    const status=await (await page.request.get(base + '/api/erp/session/')).json()
    if (status.account.guideSeen) await page.getByRole('button',{name:'总引导',exact:true}).click()
    await overall.waitFor()
    await readable(overall)
    await overall.getByRole('button',{name:'开始聚光演示'}).click()
    const pop=page.locator('.driver-popover:visible')
    await pop.getByText('核对组织配置').waitFor()
    await page.screenshot({path:path.join(__dirname,'smoke-'+size+'-overview.png')})
    await pop.getByRole('button',{name:'下一步'}).click()
    await pop.getByText('维护项目档案').waitFor()
    await pop.getByRole('button',{name:'跳过'}).click()
    await pop.waitFor({state:'hidden'})
    await page.getByRole('button',{name:'项目管理教程'}).click()
    await page.getByRole('dialog',{name:'项目管理教程',exact:true}).getByRole('button',{name:'开始聚光演示'}).click()
    await page.locator('input.driver-active-element').waitFor()
    await page.screenshot({path:path.join(__dirname,'smoke-'+size+'-page.png')})
    await pop.getByRole('button',{name:'下一步'}).click()
    await page.locator('[data-tutorial=new-project].driver-active-element').waitFor()
    await pop.getByRole('button',{name:'关闭演示'}).click()
    await pop.waitFor({state:'hidden'})
    await page.getByRole('button',{name:'新增项目',exact:true}).click()
    await page.getByRole('button',{name:'项目档案表单教程'}).click()
    await page.getByRole('dialog',{name:'项目档案表单教程'}).getByRole('button',{name:'开始聚光演示'}).click()
    await page.locator('input.driver-active-element').waitFor()
    await page.screenshot({path:path.join(__dirname,'smoke-'+size+'-nested.png')})
    await pop.getByRole('button',{name:'下一步'}).click()
    await page.locator('select.driver-active-element').waitFor()
    await page.keyboard.press('Escape')
    await pop.waitFor({state:'hidden'})
    assert(await page.getByRole('dialog',{name:'新增项目档案'}).isVisible())
    assert(await page.getByRole('button',{name:'项目档案表单教程'}).evaluate(el=>document.activeElement===el))
    await page.goto(base + '/guide/')
    await readable(page.locator('.guide-main'))
    await page.getByRole('button',{name:'开始聚光演示'}).click()
    await pop.getByText('登录并找到自己的工作区').waitFor()
    await page.screenshot({path:path.join(__dirname,'smoke-'+size+'-manual.png')})
    let count=1
    while(await pop.getByRole('button',{name:'下一步',exact:true}).isVisible()) {
      await pop.getByRole('button',{name:'下一步',exact:true}).click()
      await readable(pop)
      count++
      assert.equal(await pop.locator('.driver-popover-progress-text').textContent(),'第 '+count+' 步 / 共 14 步')
      const geometry=await pop.evaluate(el=> {
        const b=el.getBoundingClientRect(); const target=document.querySelector('.driver-active-element').getBoundingClientRect(); const d=el.querySelector('.driver-popover-description');
        const ok=b.x>=0 && b.right<=innerWidth && b.y>=0 && b.bottom<=innerHeight && d.scrollWidth<=d.clientWidth+1 && target.bottom>0 && target.top<innerHeight &&
          !(b.x < target.right && b.right > target.x && b.y < target.bottom && b.bottom > target.y)
        return {ok,box:b.toJSON(),target:target.toJSON(),widths:[d.scrollWidth,d.clientWidth],y:scrollY}
      }); assert(geometry.ok,JSON.stringify({count,...geometry}))
    }
    await page.screenshot({path:path.join(__dirname,'smoke-'+size+'-manual-last.png')})
    await pop.getByRole('button',{name:'完成',exact:true}).click()
    assert(await page.getByRole('button',{name:'开始聚光演示'}).evaluate(el=>document.activeElement===el))
    assert.equal(count,14)
    console.log('Smoke passed')
  } finally { await browser.close() }
})().catch(e=>{console.error(e);process.exitCode=1})
