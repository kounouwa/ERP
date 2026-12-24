const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { chromium } = require(process.env.ITEM20_PLAYWRIGHT)
const password = fs.readFileSync(path.resolve(__dirname, '../../instance/item20-tour-polish/review-password.txt'), 'utf8')
const base = 'http://127.0.0.1:5200'
const summary = {}
let label = ''

;(async () => {
  const browser = await chromium.launch({channel:'msedge'})
  async function signIn(role, route = '/') {
    const context = await browser.newContext({ viewport:{width:1440,height:960} })
    const page = await context.newPage()
    await page.goto(base + '/')
    await page.locator('input[autocomplete=username]').fill('review-' + role)
    await page.locator('input[type=password]').fill(password)
    await page.locator('select').first().selectOption(role)
    await page.getByRole('button', {name:'登录',exact:true}).click()
    await page.getByRole('button', {name:'总引导',exact:true}).waitFor()
    await page.goto(base + route)
    return {page, context}
  }
  async function options(control, includes) {
    await control.waitFor()
    const option = control.locator('option').filter({hasText: includes}).first()
    await option.waitFor({state:'attached'})
    return option.getAttribute('value')
  }
  async function guideLocate(page, name, advance, locator) {
    await page.getByRole('button', {name,exact:true}).click()
    const tutorial = page.getByRole('dialog', {name,exact:true})
    if (advance) await tutorial.locator('ol li button').nth(advance).click()
    await tutorial.getByRole('button', {name:'定位此步骤'}).click()
    const hit = page.locator(locator + '.page-help-highlight')
    await hit.waitFor()
    assert.equal(await hit.isEnabled(), true)
    return hit
  }
  function save(page, endpoint, click) {
    return Promise.all([page.waitForResponse(r => r.url().includes(endpoint) && r.request().method() === 'POST'), click()]).then(([reply]) => reply)
  }
  async function replay(context, response) {
    const request = response.request()
    const body = request.postDataJSON()
    const result = await response.json()
    assert(response.ok(), JSON.stringify(result))
    const second = await context.request.post(response.url(), {data:body,headers:{'X-CSRFToken':request.headers()['x-csrftoken']}})
    assert(second.ok())
    const repeated = await second.json()
    assert.equal(repeated.id,result.id)
    assert.equal(repeated.replayed,true)
    return {id:result.id, code:result.code || result.reference, repeated:true}
  }
  try {
    label = 'project'
    const {page: admin, context: adminContext} = await signIn('admin','/projects/')
    await admin.getByRole('button',{name:'新增项目',exact:true}).click()
    const project = admin.getByRole('dialog',{name:'新增项目档案',exact:true})
    await project.getByText('项目编号 · 系统自动生成（降序发放）').waitFor()
    assert.equal(await project.locator('input[name=code], [data-tutorial=entity-code] input').count(),0)
    const name = await guideLocate(admin,'项目档案表单教程',0,'[data-tutorial=entity-name] input')
    await admin.screenshot({path:path.join(__dirname,'isolated-form-project-number.png')})
    await name.fill('两级教程编号验收')
    const company = project.getByLabel('所属公司', {exact:false})
    await company.selectOption(await options(company,'RV-A'))
    const department = project.getByLabel('主责部门', {exact:false})
    await department.selectOption(await options(department,'工程项目部'))
    const lead = project.locator('[data-tutorial=entity-lead] select')
    await lead.selectOption(await options(lead,'项目负责人'))
    const saved = await save(admin,'/organization/actions/project/',()=>project.getByRole('button',{name:'保存',exact:true}).click())
    summary.project = await replay(adminContext,saved)
    assert.equal(summary.project.code,'PRJ-300')
    await admin.getByText('资料已保存。编号 '+summary.project.code).waitFor()
    await adminContext.close()

    label = 'allocation'
    const {page: finance, context: financeContext} = await signIn('finance','/costs/')
    await guideLocate(finance,'间接成本分摊教程',0,'[data-tutorial=new-allocation]')
    await finance.getByRole('button',{name:'分摊间接成本',exact:true}).click()
    const allocation = finance.getByRole('dialog',{name:'分摊间接成本',exact:true})
    await allocation.getByText('分摊单号 · 系统自动生成（降序发放）').waitFor()
    const pool = await guideLocate(finance,'分摊间接成本教程',0,'[data-tutorial=action-department_id] select')
    await finance.screenshot({path:path.join(__dirname,'isolated-form-allocation-number.png')})
    await pool.selectOption(await options(pool,'工程项目部'))
    await allocation.getByLabel('待分摊金额（元）', {exact:false}).fill('11.23')
    const method = allocation.getByLabel('分摊方法', {exact:false})
    await method.selectOption('headcount')
    const allocationReply = await save(finance,'/actions/allocate/',()=>allocation.getByRole('button',{name:'确认执行',exact:true}).click())
    summary.allocation = await replay(financeContext,allocationReply)
    assert.equal(summary.allocation.code,'ALLOC-2')
    await finance.getByRole('cell',{name:summary.allocation.code,exact:true}).waitFor()
    await financeContext.close()

    label='monthly form'
    const {page: owner, context: ownerContext} = await signIn('lead','/monthly/')
    const chooser = owner.getByLabel('项目',{exact:true})
    await chooser.selectOption(await options(chooser,'RV-100'))
    await owner.getByRole('heading',{name:'月度收支预算'}).waitFor()
    const note = await guideLocate(owner,'月度预算教程',1,'[data-guide=monthly-budget-note]')
    await owner.screenshot({path:path.join(__dirname,'isolated-form-monthly-anchor.png')})
    await note.fill('隔离浏览器仅验证预算字段定位')
    assert.equal(await owner.getByRole('button',{name:'保存预算草稿',exact:true}).isEnabled(),true)
    summary.monthly={ anchor: 'monthly-budget-note', formEnabled:true }
    await ownerContext.close()
  } catch(e) {
    summary.error=label+': '+e.message
    throw e
  } finally {
    fs.writeFileSync(path.join(__dirname,'isolated-actions.json'),JSON.stringify(summary,null,2))
    await browser.close()
  }
})().catch(e=>{ console.error(label,e); process.exitCode=1 })
