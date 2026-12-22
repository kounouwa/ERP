# Item 18 主树集成候选报告

## 结论

已把第一份隔离交付接入 `D:\ERP` 当前基线，形成一个可审查、可启动但未上线的工作区候选。未执行 Git 提交，未运行任何 MySQL 迁移，未重启或写入正式实例。候选只使用 `output\item18-integration\candidate.sqlite3`、独立端口 18282/15282 和独立 Vite cacheDir。

开工时主工作区唯一有实际内容的未提交改动是 `operations/models.py` 中 `BudgetLine`、`MarginAlertReview` 的设计，迁移尚未落地。该改动原样保留为合并基础，并在其中补齐隔离实现使用的 `other_cost`。隔离交付报告 `REPORT.md` 与 `changed-source/` 清单不完整，遗漏了首页待办、项目/预算直达、系统阈值设置、导航图标、收入定位及品牌接入；这些文件已逐项对照并补齐，当前 `operations`、`contacts`、`finance_site`、`frontend` 与隔离源的 125 个源码文件哈希一致（排除依赖、构建产物、缓存和数据库）。

## 实际合并文件

修改的既有文件（15 个）：

- `operations/models.py`：保留开工时的月度模型设计并补 `other_cost`。
- `operations/monthly.py`、`operations/monthly_views.py`、`operations/migrations/0018_monthly_workbench.py`、`operations/test_monthly.py`：新增后端月度模型逻辑、受控接口、迁移和 4 项回归。
- `operations/organization.py`、`operations/urls.py`、`operations/versions.py`、`operations/views.py`：阈值参数、路由、版本快照、菜单权限和旧预算接口保护。
- `frontend/src/pages/MonthlyWorkbench.vue`、`frontend/src/pages/MonthlyTasks.vue`、`frontend/src/monthly.css`、`frontend/monthly/index.html`：月度工作台、待办、样式和多页入口。
- `frontend/src/Shell.vue`、`frontend/src/WorkspaceNav.vue`、`frontend/src/data.js`、`frontend/src/boot.js`、`frontend/src/pages/Dashboard.vue`、`frontend/src/pages/RoleLedger.vue`、`frontend/src/pages/RevenuePanel.vue`、`frontend/vite.config.js`、`frontend/index.html`、`frontend/src/RoleLogin.vue`：首页/导航/预算项目入口、系统阈值、收入凭据直达、品牌与构建入口。

准确清单见 `modified-existing.txt`、`new-files.txt` 和 `merged-files.json`。`output/item18-monthly/` 与 `output/item18-integration/` 为报告和验收材料，不进入业务路径。

## 冲突与修正

- `operations/models.py` 的开工改动已存在于主树，未回退；与隔离源哈希核对后只在模型设计基础上补上 `other_cost`，迁移 `0018` 的字段与当前模型一致。
- 主树其余文件与隔离源逐文件比较没有独立未提交改动冲突；使用定向复制而非整树覆盖，避免带入 `instance`、依赖、数据库、账号或缓存。
- 初版交付清单遗漏了 8 个前端接入文件，导致合并后项目负责人首页没有月度待办，预算/项目页没有月度直达，系统页没有阈值设置，决算页收入凭据定位也不生效。已从隔离源按哈希补入并重新构建验证；这是前次交付不完整，不是业务口径变化。
- 未改变会议既定口径：预警阈值缺省为空，会议示例 20% 没有设为默认；管理层只收到预算毛利预警和反馈/确认，不开放实际金额或原成本台账；月度决算不绕过原收入、成本、审批和项目结项流程。

## 验证命令与结果

在主树执行，全部使用 SQLite 内存测试库，不连接 MySQL：

```powershell
$env:PYTHONPATH = 'D:\ERP'
$env:DJANGO_SETTINGS_MODULE = 'finance_site.settings'
$env:ERP_DJANGO_DB = 'sqlite'
$env:ERP_SQLITE_PATH = ':memory:'
& 'D:\ERP\.venv\Scripts\python.exe' 'D:\ERP\manage.py' check
& 'D:\ERP\.venv\Scripts\python.exe' 'D:\ERP\manage.py' makemigrations --check --dry-run
& 'D:\ERP\.venv\Scripts\python.exe' 'D:\ERP\manage.py' test operations contacts --noinput
```

结果：`System check identified no issues`；`No changes detected`；`Ran 39 tests ... OK`。其中 `operations.test_monthly` 覆盖月度预算、冻结、实际汇总、决算原因、财务确认、预警反馈/确认、越权与重复提交。`git diff --check` 退出码为 0。完整测试中途有一次因手工指定不存在的 `contacts.test_contact` 标签导致测试加载失败；改用仓库真实标签 `contacts` 后 39 项全部通过，没有业务测试失败。

前端真实构建：

```powershell
cd D:\ERP\frontend
npm run build -- --outDir 'D:\ERP\output\item18-integration\dist' --emptyOutDir --configLoader native
```

结果：Vite 8.4.2 成功构建 2245 个模块，包含 `dist/monthly/index.html`、首页、项目、预算、财务和报表入口。构建产物位于 `output\item18-integration\dist`，未覆盖正式静态目录。

## 独立候选启动方法

候选文件位于 `D:\ERP\output\item18-integration\candidate`，是主树源码的独立副本，前端缓存由 `vite.integration.config.js` 指向 `output\item18-integration\vite-cache`。候选数据库是全新 SQLite，已执行全部迁移到 `operations.0018_monthly_workbench`，使用全新随机本地验收密码；未复制正式用户、账号或数据库。

后端启动（当前候选已在 18282 运行，进程 26888）：

```powershell
$env:PYTHONPATH = 'D:\ERP\output\item18-integration\candidate'
$env:DJANGO_SETTINGS_MODULE = 'finance_site.settings'
$env:ERP_DJANGO_DB = 'sqlite'
$env:ERP_SQLITE_PATH = 'D:\ERP\output\item18-integration\candidate.sqlite3'
$env:ERP_COOKIE_NAMESPACE = 'integration18'
$env:ERP_LAN_MODE = '0'
$env:DJANGO_CSRF_ORIGINS = 'http://127.0.0.1:15282'
$env:ERP_FRONTEND_URL = 'http://127.0.0.1:15282/'
& 'D:\ERP\.venv\Scripts\python.exe' 'D:\ERP\output\item18-integration\candidate\manage.py' runserver 127.0.0.1:18282 --noreload
```

前端启动（当前候选已在 15282 运行，进程 33136）：

```powershell
cd 'D:\ERP\output\item18-integration\candidate\frontend'
$env:ERP_BACKEND_URL = 'http://127.0.0.1:18282'
$env:ERP_FRONTEND_PORT = '15282'
$env:VITE_ERP_ADMIN_URL = 'http://127.0.0.1:18282/admin/'
& 'C:\Program Files\nodejs\node.exe' 'node_modules\vite\bin\vite.js' --host 127.0.0.1 --config vite.integration.config.js
```

候选的验收凭据在 `candidate.local.json`，仅用于本机独立验收，不复制到业务路径、报告正文或提交。`candidate-fixture.json` 记录演示项目和月份。

## 候选实测证据

- `verify_candidate_api.py` 通过：真实 HTTP 使用候选账号完成负责人预算保存/提交、旧令牌 409、财务冻结与重复冻结 409、冻结基线保留、管理员设置 75% 阈值、管理层只读预警投影与原成本台账 403、范围外项目 403。
- `verify_candidate_browser.cjs` 通过 6 项真实 Edge 浏览器检查：负责人首页待办与直达、侧栏月度入口、预算与项目直达、390×844 无外层横向溢出、财务看到冻结基线和无重复冻结按钮、管理层预警只含预算毛利/警戒线并拒绝 `/costs/`。
- 截图：`lead-monthly-narrow.png`、`management-alert.png`。浏览器证据：`browser-evidence.json`。候选 API 证据在 `candidate.sqlite3` 对应的真实接口调用及脚本退出成功结果中。
- 正式端口 8010/5173 在开工和结束时均无监听；未运行正式 MySQL 迁移、未重启正式服务、未修改正式数据库。旧的 18182/15182 隔离验收进程保留未动，新的候选为 18282/15282。

## 未完成范围与交接

本次只集成并验证已验收阶段，不扩展到按月复制、批量编辑或额外分摊。没有执行生产迁移或上线；部署者需在目标数据库副本先执行 `manage.py migrate --plan` 和 `manage.py migrate`，确认 `operations.0018_monthly_workbench`，再按仓库现有部署流程发布前端。当前候选保留在 `output\item18-integration` 供独立验收；合并文件清单和上述命令可直接复核。
