# WD项目成本管理系统

## Vue 财务站点和 Django 后台

Vue 导航包含工作台、月度项目工作、组织管理、项目管理、预算管理、工时与费用、财务核算、财务报表和系统管理；登录后可通过「使用引导」查看当前角色的主要操作步骤。项目决算报表保留 `/final-accounts/` 直达入口，联系表单使用 `/contact/`。财务页面通过登录账号读取 Django 数据，工作台和报表均遵循服务端授权范围。业务操作、迁移和独立验收说明见 [项目财务说明](operations/README.md)。

## 研发交付工作台（对照 pms-distribution 增量实现）

在保留原有财务、预算、工时、成本分摊和决算业务的前提下，`delivery` 应用补充了参考项目已具备的研发项目管理能力：

- `/`：经营财务首页，按角色展示待办、预算与成本、预计完工、收入确认；不再与研发工作台混排。
- `/workbench/`：研发工作台（仅 Django 超级管理员可见），集中展示研发任务、项目行动中心、逾期提醒、最近动态与站内通知；
- `/projects/`：统一项目管理入口，在「项目档案与财务」与「企业交付看板」两个视图间切换；后者复用 ERP 项目主数据与里程碑，增加交付等级、业务线、健康、优先级和交付状态，并支持交付流程节点；旧 `/portfolio/` 地址自动转到看板视图；
- `/requirements/`、`/topics/`、`/stories/`：需求、专题、故事 CRUD、筛选和详情，支持归属系统/项目、需求→专题/故事与迭代关系、可配置的流程节点、节点负责人/排期/成果、完成与退回、节点任务、评论和操作记录；
- `/iterations/`：独立或项目内迭代，关联故事、任务、系统版本、负责人与排期；
- `/system-versions/`：业务系统与版本状态（计划中/开发中/已发布/已归档）、发布日期和变更说明；
- `/workflow-templates/`：需求、项目、专题、故事四类标准流程模板；管理员可创建草稿、发布并设默认模板；
- `/delivery-audit/`：统一审计日志，将原有财务/运营 `ActionLog` 与新增研发协作 `ActivityLog` 按时间汇合；仅超级管理员可查看两类来源并按来源筛选。原系统管理页保留参数与权限配置，并链接到统一审计；评论中的 `@用户名`、任务指派和流程推进产生站内通知。

新接口位于 `/api/erp/delivery/`，数据通过 Django 迁移创建并支持 SQLite/MySQL，权限、归属项目范围和写入规则由服务端校验。此模块不改变既有财务接口或计算规则；参考项目中的 AI CLI/Orchestrator、LDAP/OIDC 登录等可选集成不在本轮页面与产品功能范围内。

> 权限：研发交付模块（左侧“研发管理”、首页“我的工作台”、项目里的“企业交付看板”、流程模板、交付审计日志及 `/api/erp/delivery/` 接口）仅 Django 超级管理员可用。其他业务角色的会话不返回相关菜单，直接访问页面无权限，接口返回 403。

## 成本准确性整改（缺陷清单 BUG-01～07 / REQ-01～04）

- **人日工时上限**：工时按小时录入并兼容原分钟接口，保存、重提、审核、入账统一按“人员+日期”跨项目校验；默认上限 1440 分钟，可在系统管理配置。工时列表显示定额度、超限标记和预计人工成本，填报表单支持最近 5 条记录复用。
- **预计完工成本**：项目负责人可查看本人项目并保存预测草稿；财务复核通过后锁定版本，复核结果以追加记录留痕。费用类别缺失时预测可以使用“未分类”，零剩余类别可勾选“无剩余”自动生成依据；支持按项目成员批量排工时、从剩余预算或后续月计划一键带入三类估算。
- **预测与实际对照**：按项目、版本、月份和直接人工/直接费用/间接分摊展示剩余估算、截止日后已入账、待入账、偏差与执行率；可按月/类别记录偏差原因并导出 CSV。
- **月度预算基线**：没有月度明细的历史冻结年度预算会按项目执行月份等比生成只读对照基线，并可一键固化为月度预算明细，避免月度对照被 blocked。
- **口径与软约束**：项目成本报表及 CSV 将全量成本/预算合计与仅已决算项目的决算/差异合计分组；月成本计划金额区间改为系统参数，超出只作软提醒。

存量主数据补齐、测试项目归档、有效率缺失报告和年度预算月度基线固化由幂等命令完成。默认只读预览，确认后再写入：

```powershell
.\.venv\Scripts\python.exe manage.py remediate_cost_data
.\.venv\Scripts\python.exe manage.py remediate_cost_data --apply --actor <管理员或财务账号>
```

命令会补齐常用费用类别、标准阶段/任务和按工时/部门直接成本/固定权重三类分摊规则，归档零合同、无冻结预算、无已入账成本的数字或测试命名项目并撤回其草稿预算。无有效费率人员默认只报告，不代替业务编造费率；确需统一补录时必须显式增加 `--default-rate <元/小时>`。`manage.py check_test_data` 可只读检查遗留测试项目和缺失费率。

## 角色工作台与流程简化

- **角色工作台**：首页顶部按当前角色展示主要待办卡片，并直达对应筛选或操作页面。项目成员和资源/部门负责人不再加载经营财务概览；非超级管理员不加载个人研发工作台（研发交付模块仅超级管理员可用）。角色待办由 `/api/erp/workbench/` 汇总，包含今日工时额度、待审核、被退回、待入账、待复核预测、待分摊、月度待办等与当前角色相关的计数。
- **代员工填报投入**：仅 Django 超级管理员在“填报投入”时可通过“人员”下拉选择其他在职员工代填；后端按所选员工校验有效性、发生日主部门、项目范围和该员工当日工时额度，以所选员工生成投入记录，并在操作日志中记录实际操作人及被代填员工。其他角色仍只能填报本人，保存时不能指定他人。
- **成员与资源负责人首页**：`/api/erp/workbench/` 额外返回按角色裁剪的 `home` 数据。成员首页展示本月每日工时与记录状态、最近 5 条本人填报及退回原因；资源/部门负责人首页展示待审核投入（仅当前账号有审核权限的项目线/部门线记录）以及授权部门、在职成员、负责/代理项目统计和快捷入口。范围复用现有权限函数，不新增接口或数据库字段。
- **页签栏**：页签较多时提供左右滚动按钮、鼠标滚轮横向滚动、边缘渐隐和“全部页签”菜单（可直接跳转或关闭页签）；刷新恢复多页签时自动定位当前页签。移动端保留滑动与“全部页签”入口，关闭按钮触控宽度 36px；关闭未保存页签仍弹出确认。
- **窄屏表格**：760px 以下只读宽表（报表、审计、项目组合、项目/预算/工时/成本/分摊/决算台账、组织与系统列表、收入汇总、预测明细等）按行转为卡片，主字段置顶，其余字段带标签显示，长报表/项目组合可通过“展开字段/更多”查看全部信息。含输入行的表格（项目里程碑与月计划、年度预算、收入凭据确认、预测偏差原因）保留横向滚动，并提供“左右滑动”提示、滚动阴影、键盘聚焦支持和首列固定。
- **同部门单次审核**：员工发生日主部门与项目主责部门相同时，只需项目负责人一次审核，部门线显示「无需部门复核」；员工发生日部门与项目主责部门不同时，项目线和部门线保持并行、互相独立复核，两条线均完成后由财务入账。管理员、财务及月度“可入账”计数使用同一审批判定，避免重复审批。
- **月度成本闭环**：月度项目工作的默认页签为「成本闭环」，同一页从上到下依次为月度成本确认单摘要、预算基线、成本预测（EAC）与预测/实际偏差、月度决算及差异说明；原「预算编制」「月度决算」「毛利预警」页签仍保留，便于按单项处理或旧链接兼容。

## 上线前整改（2026-12-31 第三批：巡检整改）

- **自助改密**：`POST /api/erp/password/` 需登录，校验当前密码与新密码规则（10 次/10 分钟限流），成功后当前会话保持、其他设备会话失效，并写入统一审计「修改本人密码 / 账号」；顶栏账号菜单新增「修改密码」。
- **登录页**：记住上次角色与账号，登录失败清空密码并聚焦密码框；默认不显示 Django 管理后台链接，本地需要时构建前设置 `VITE_ERP_SHOW_ADMIN_LINK=1`（`ERP_LAN_MODE=1` 同样显示）。
- **预算列表**：台账预算不再返回已归档项目的预算版本（含已撤回的测试预算 B-61）。
- **教程页与部署**：移除教程页隐藏的源码包下载链接与 `frontend/public/downloads`；Nginx 配置与 HTTPS 模板见 `deploy/nginx/`，服务器执行步骤见 `deploy/上线整改手册_2026-12-31.md`；多 worker 共享限流可设 `ERP_DB_CACHE=1`（先运行 `manage.py createcachetable`）。

## 上线前整改（2026-12-31 第一批）

- **历史预算只读**：已替代、已冻结、已撤回预算在页面和 API 均不可编辑或撤回；只能从当前冻结基线或未被替代的退回版本修订。
- **月度自动拆分预算**：年度冻结预算自动拆分的金额存入“待分类/未分摊预算”列，不再填入“其他成本”；财务确认分类前，月度对照只展示总预算/总成本，不参与人力、直接和其他成本的分类差异评价。迁移 `operations.0032` 会转换已有的自动拆分明细。
- **交付看板**：无任务、排期或进展证据时不显示“健康”，改为“未评估”；已决算/已归档项目按“已完成”展示，交付健康分布同步展示未评估数量。
- **台账服务端分页**：工时费用、财务核算、预算、项目台账由接口按页返回（默认每页 20 条），筛选条件由服务端执行，点击“显示更多”按页追加；旧调用不传分页参数时仍返回全量数组，以兼容已有调用。
- **首页与研发工作台拆分**：经营财务首页只保留角色待办和财务概览；研发工作台迁至仅超级管理员可见的 `/workbench/`，其他角色访问会被拒绝。
- **移动端首屏任务视图**：760px 以下首页首屏显示“我的任务”，列出待审核、待重提、待入账等具体事项并可直达对应筛选；原角色卡片在移动端隐藏，财务面板继续位于任务之后。桌面端布局不变。
- **审计业务语言**：统一审计按“业务动作 / 业务对象 / 业务说明”展示，财务动作、工时、预算、项目、分摊、预测等对象尽量解析为业务名称与编号，不再显示 `entry`、`budget` 等内部键；支持按“冻结预算”“导出业务数据”等中文业务动作搜索。原始依据仍保留在可展开明细中。
- **源码包与教程**：教程页不再提供旧 `WDERP-source.zip` 下载，明确标注为历史演示源码；`python scripts/package_source.py --commit <部署提交>` 可生成带提交号、构建时间、依赖锁文件哈希、迁移清单和页面清单的源码包及 SHA-256 文件。
- **工程治理**：新增 `.github/workflows/ci.yml`（后端测试、迁移检查、前端构建）、`CHANGELOG.md` 和内部保留权利声明 `LICENSE`。

### 生产安全配置（需运维配合）

以下开关在完成 HTTPS 和证书配置后设置，生产当前仍为 HTTP，不能提前开启重定向或 Secure Cookie，否则会导致登录失效：

```powershell
$env:ERP_BEHIND_TLS_PROXY = '1'              # Nginx 传递 X-Forwarded-Proto
$env:DJANGO_SECURE_SSL_REDIRECT = '1'        # HTTP 跳转 HTTPS
$env:DJANGO_SESSION_COOKIE_SECURE = '1'
$env:DJANGO_CSRF_COOKIE_SECURE = '1'
$env:DJANGO_SECURE_HSTS_SECONDS = '31536000' # 确认证书稳定后再开启
```

以下事项属于运维、财务和管理层决策，需单独批准后在生产执行：超级管理员/演示账号口令轮换与停用共享账号、Django 后台限制为 VPN/固定出口、在生产 Linux 上完成 MySQL 切换与 gunicorn 多 worker 最终验收、真实数据与演示环境隔离、异常已入账工时逐条处置、正常日工时阈值与加班审批、同部门单审是否保留、管理员代填授权范围、研发交付模块处置和仓库许可证最终条款。

### MySQL 8.4 多 worker 验证（2026-12-31）

- 本机使用 MySQL 8.4.9 与 3 个独立 Django 服务进程验证（Windows 开发机不能运行 gunicorn 的 fork worker；生产 Linux 仍需用 gunicorn 多 worker 做最终验收）。
- 结果：3 个进程共享登录会话；同一 `submissionId` 的 3 次并发工时提交只生成 1 条记录，9 个并发新工时全部成功且记录唯一；同一 `submissionId` 的 3 次并发项目创建只生成 1 个项目，9 个并发项目生成 9 个不重复编号。
- **触发器迁移前置条件**：`operations.0017` 和 `operations.0030` 会安装 MySQL 触发器。MySQL 开启二进制日志时，需由 DBA 设置 `SET GLOBAL log_bin_trust_function_creators = 1;`（或写入服务器配置并重启）；否则应用账号运行迁移会报 `1419`。应用账号仍只需业务库权限和 `TRIGGER` 权限，不应授予 `SUPER`。
- 验证应使用独立测试库，验证后销毁或保留为隔离测试资产，不能指向生产库。

### 生产/演示环境隔离与数据清理

- 环境用 `ERP_ENVIRONMENT=production|demo` 标记；`seed_wderp_demo` 仅允许在 `ERP_ENVIRONMENT=demo` 且使用独立 SQLite 数据库时执行。演示环境登录后页面显示“演示环境”标识。
- `manage.py check_environment` 为只读检查命令：生产环境若发现 `WD-DEMO` 演示公司、`demo-*` 账号或 `DEBUG=True` 会返回失败；SQLite、未开启 Secure Cookie也会以警告提示。
- 2026-12-31 只读盘点发现当前生产库仍为 `WD-DEMO` 演示数据：30 个演示项目 + 3 个已归档测试桩，132 条已入账工时、396 条成本；系统未设置日工时参数，在默认 24 小时上限下共有 36 个人员日期、69 条已入账工时超限。生产端只读报告位于 `/opt/wderp/reports/20261231-data-review/`，包含 `overlimit-posted-entries.csv` 与 `project-inventory.csv`，供财务和管理层逐条签字确认。
- **未执行任何生产清理。** 建议确认后新建干净生产库、把当前 `WD-DEMO` 数据整体迁入独立演示环境并分别配置域名、账号和备份；不要在未确认的情况下批量删除已入账工时或成本。

环境要求为 Python 3.12 或以上，以及 Node 20.19+（20 系列）或 22.12+。新工作树先用 `py -m venv .venv` 创建自己的 Python 环境。先启动 MySQL，创建 `erp_contacts` 库和仅获该库权限的账号，再配置连接参数。首次配置可用 MySQL 管理账号执行以下 SQL，将示例密码替换为新生成的本地密码。

```sql
CREATE DATABASE erp_contacts CHARACTER SET utf8mb4;
CREATE USER 'erp_app'@'127.0.0.1' IDENTIFIED BY '<local-password>';
GRANT ALL PRIVILEGES ON erp_contacts.* TO 'erp_app'@'127.0.0.1';
```

执行迁移前设置 `ERP_MYSQL_PASSWORD`，或在当前工作树的 `instance/django-mysql.json` 中设定 `password` 和 `port`。使用已有数据库时，先按项目财务说明从副本演练迁移并完成对账。

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-django.txt
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py showmigrations contacts operations
$env:DJANGO_DEBUG = '1'
$env:DJANGO_CSRF_ORIGINS = 'http://127.0.0.1:5173,http://localhost:5173,http://127.0.0.1:4173,http://localhost:4173'
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8010
```

在另一个终端运行前端。Django 后台入口为 `http://127.0.0.1:8010/admin/`。
后台的「查看站点」默认打开 `http://127.0.0.1:5173/`。前台使用其他地址时，在启动 Django 前设置 `ERP_FRONTEND_URL`。

```powershell
cd frontend
npm ci
npm run dev
npm run build
```

### MySQL 表和接口

默认数据库是 MySQL。连接参数为 `ERP_MYSQL_HOST`、`ERP_MYSQL_PORT`、`ERP_MYSQL_DATABASE`、`ERP_MYSQL_USER`、`ERP_MYSQL_PASSWORD`。缺省地址和端口为 `127.0.0.1:3306`，库名和应用账号分别为 `erp_contacts` 和 `erp_app`。本机配置也可写入 Git 忽略的 `instance/django-mysql.json`，其中 `port` 为数字，`password` 为应用账号密码。设置 `ERP_DJANGO_DB=sqlite` 可用隔离的本地 SQLite 调试。

既有本机 MySQL 实例采用端口 `3307`。需要运行该实例时可使用以下命令，再启动 Django。

```powershell
$mysqlBase = Join-Path $env:LOCALAPPDATA 'ERPWorkbench/mysql/mysql-8.4.9-winx64'
$dataDir = Join-Path (Get-Location) 'instance/mysql-data'
& (Join-Path $mysqlBase 'bin/mysqld.exe') --no-defaults "--basedir=$mysqlBase" "--datadir=$dataDir" --port=3307 --bind-address=127.0.0.1 --mysqlx=OFF --console
```

独立验收可从当前工作区运行两套实例。用 `ERP_SQLITE_PATH` 指定隔离数据库，同时为各自的 Django、Vite 和会话 Cookie 设置独立端口和命名空间。完整命令见 [独立浏览器验收](operations/README.md#独立浏览器验收)。

预计完工成本的首页入口、三类剩余估算对账、隔离浏览器预备及待审批发布步骤见 [预计完工成本验收与发布](operations/completion_forecast_review.md)。

迁移 `contacts.0001_initial` 建立 `contact_submissions` 表。字段如下。

| 字段 | 用途 |
|---|---|
| `id`、`request_id` | 自增长主键、唯一提交 UUID。迁移前的历史记录可无提交 UUID |
| `name`、`email` | 联系人和邮箱，必填 |
| `phone`、`organization` | 联系电话和单位或部门，选填 |
| `subject`、`message` | 主题和详细说明，必填 |
| `status` | 处理状态，默认待处理 |
| `created_at`、`updated_at` | 创建及更新时间 |

Vue 先调用 `GET /api/csrf/`，再携带 Cookie、`X-CSRFToken` 及包含 UUID 的 `Idempotency-Key` 向 `POST /api/contact-submissions/` 提交 JSON。首次成功返回 `201` 和记录编号，同一编号及内容的重试返回 `200` 和原编号。编号复用但内容不同返回 `409`，字段校验错误返回 `422`。联系表单允许访客提交，单进程本地模式每个来源地址每分钟最多提交 10 条新记录，超限返回 `429`。多进程或对外部署时在入口统一限流。管理后台的「联系表单 → 联系表单」支持查询、搜索、筛选及处理状态更新。

后台可用 `.\.venv\Scripts\python.exe manage.py createsuperuser` 建立账号。昵称使用 Django 用户资料的「名字」字段。本地试用凭据存放于 `instance/`。接入真实数据前需配置持久的 `DJANGO_SECRET_KEY`、运维账号、部署主机和数据库权限。

### 验证

```powershell
$env:ERP_DJANGO_DB = 'sqlite'
.\.venv\Scripts\python.exe manage.py test operations contacts
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
npm.cmd --prefix frontend run build
Remove-Item Env:ERP_DJANGO_DB
```

浏览器回归使用一个可丢弃的演示库和隔离的 Vue 实例。必须设置 `ERP_TEST_FRONTEND` 为测试实例地址。可将 `ERP_PLAYWRIGHT_MODULE` 设为已安装的 Playwright 模块路径，并按需设置 `ERP_BROWSER_CHANNEL=msedge`，然后运行 `node frontend/tests/contact-retry.cjs`。该脚本会提交一条测试记录。

## Flask 工时演示

初版使用 Flask、SQLAlchemy 和 SQLite，提供演示周报、审批和人工成本核对。演示费率、负责人和超限阈值用于本地试用。真实数据导入、业务规则配置、预算版本、费用分摊和决算属于后续模块。

## 本地运行

在当前工作树根目录运行。已有虚拟环境可直接使用。新工作树可用 `py -m venv .venv` 创建环境，再运行 `\.venv\Scripts\python.exe -m pip install -r requirements.txt`。

```powershell
.\.venv\Scripts\python.exe -m flask --app run init-demo
.\.venv\Scripts\python.exe run.py
```

默认地址为 `http://127.0.0.1:5000/`。演示账号为 `member`、`manager-a`、`manager-b`、`department`、`delegate` 和 `finance`，密码为账号加后缀 `-demo`。演示库保存在当前工作树的 `instance/erp-mvp.db`，运行范围为本地模拟数据。

并行工作树各自安装依赖并设置不同的 `ERP_PORT`。浏览器会话按工作树路径和端口隔离。需要单独指定库时，在初始化和启动前设置同一个 SQLite `ERP_DATABASE_URI`。初版演示库与早期草稿的 `erp-dev.db` 分开。

## 验证

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m flask --app run check-labor --hours 2 --rate 120
```

测试每次使用独立的内存数据库。命令行和周报核算共用金额舍入函数。浏览器评审可用 2026 年 6 月 30 日和 7 月 1 日的同周工时检查演示费率切换。
