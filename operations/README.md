# WD财务系统业务与运维说明

Vue 使用既有工作台 `/`，以及 `/organization/`、`/projects/`、`/budgets/`、`/timesheets/`、`/costs/`、`/reports/` 和 `/system/`。`/final-accounts/` 可直达决算报表，`/contact/` 提供联系表单。财务接口位于 `/api/erp/`。

## 本地启动

在仓库根目录安装依赖并迁移到配置好的本地数据库。默认 MySQL 连接和副本配置见 [仓库说明](../README.md)。

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-django.txt
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py createsuperuser
$env:DJANGO_DEBUG = '1'
$env:DJANGO_CSRF_ORIGINS = 'http://127.0.0.1:5173,http://localhost:5173'
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8010
```

在另一个终端启动 Vite。

```powershell
cd frontend
npm ci
npm run dev
```

前台是 `http://127.0.0.1:5173/`，Django 后台是 `http://127.0.0.1:8010/admin/`。管理员可在 Django 后台创建个人账号，再在「组织管理」维护人员、主部门任职、项目分派和数据授权。沿用 `provision_erp_user <个人账号> <角色> <部门> --name <姓名> --generate` 也可创建账号，随后补录正式公司与任职。支持 `lead`、`member`、`finance`、`resource`、`management` 五种业务角色。

## 自动编号

公司、部门、岗位、成本中心、费用类别、员工、项目、分摊规则和分摊批次的编号均由服务端在保存时生成，页面、接口参数和 Django 后台都不能再手工指定。规则为 `前缀 + 固定宽度序号`：`CO-`、`DP-`、`PS-`、`CC-`、`EC-`、`EMP-`、`PRJ-`、`AR-` 使用 4 位数字，分摊单 `AL-` 使用 6 位数字。序号保存在 `operations_numbersequence` 并加行锁分配；导入或测试显式写入的带前缀编号会推进序号，生成时也会跳过已存在编号。公司、项目、员工、规则、分摊台账和下拉选项按编号升序返回；部门保持组织树层级，同一层级按编号排列，前端再按编号排序一次以兼容历史编号。已有编号不重写，空编号在迁移 `operations.0020_auto_numbering` 中补齐；收入凭据的票据号可由系统预填，也可改为实际签收单或发票号。

## 独立浏览器验收

以下命令从仓库根目录运行。验收使用一份空的 SQLite 数据库、独立端口和 Cookie 命名空间。设置本次验收使用的密码。

```powershell
$env:ERP_DJANGO_DB = 'sqlite'
$env:ERP_SQLITE_PATH = Join-Path $env:TEMP ('erp-review-' + [guid]::NewGuid() + '.sqlite3')
$env:ERP_REVIEW_PASSWORD = '<自设验收密码>'
$env:ERP_COOKIE_NAMESPACE = 'finance_review'
$env:DJANGO_DEBUG = '1'
$env:ERP_FRONTEND_URL = 'http://127.0.0.1:5184/'
$env:DJANGO_CSRF_ORIGINS = 'http://127.0.0.1:5184'
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py seed_erp_review
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8018
```

另开终端运行前端，浏览器打开 `http://127.0.0.1:5184/`。

```powershell
$env:ERP_BACKEND_URL = 'http://127.0.0.1:8018'
$env:ERP_FRONTEND_PORT = '5184'
$env:VITE_ERP_ADMIN_URL = 'http://127.0.0.1:8018/admin/'
npm.cmd --prefix frontend run dev
```

验收账号为 `review-admin`、`review-lead`、`review-delegate`、`review-member`、`review-resource`、`review-resource-ops`、`review-finance` 和 `review-management`。样本含多级部门、跨部门调岗、待审批、退回、待入账、超预算、待分摊、已决算项目及第二公司隔离数据。

## 旧数据迁移

将 Django 财务试点库复制到隔离路径，用 `ERP_SQLITE_PATH` 或独立 MySQL 连接参数指定副本。`ERP_MYSQL_CONFIG` 可指定本地配置文件。先运行 `manage.py migrate --plan`，再运行 `manage.py migrate`。`operations.0005` 至 `0012` 从 `codex/finance-roles` 的 `0004` 增量升级，保留项目、人员和财务 ID、财务版本、待审状态及锁定决算。早于 `0004` 且已被覆盖的记录只有迁移时的基线。

旧部门文本及无法确定有效期的项目分派保留为待确认。管理员建立正式组织和人员任职、确认项目主责部门及分派日期，可在「工时与费用」按发生日确认待审投入归属，再由既有审批线继续处理。已入账数据和锁定决算保留原金额。

旧 Flask SQLite 是独立来源。导入命令以只读方式打开源库，保留项目、任务、投入 ID、原始小数工时、已入账金额和审批状态。没有项目任务的旧培训投入保留在旧库和迁入的审计记录中。试运行回滚整个目标事务。

```powershell
.\.venv\Scripts\python.exe manage.py import_legacy_erp --source 'D:\path\to\erp-mvp.db' --dry-run
.\.venv\Scripts\python.exe manage.py import_legacy_erp --source 'D:\path\to\erp-mvp.db'
```

导入目标为 Django 配置的数据库。使用独立路径核对逐项目金额、记录和版本。ID 冲突会使本次导入回滚。迁入账号保留旧标识，使用前由管理员设置密码。

## 项目核算与报表

- 项目主责部门唯一，成员可在同一公司跨部门、多项目任职。项目负责人、代理和人员主任职均按日期生效。项目线匹配发生日有效任职，部门线按发生日主部门授权审批。填报人和已通过另一条审批线的人员不能再次审批。退回后由填报人修改并重新提交双审。
- 项目负责人提交预算版本，财务退回或冻结。新冻结版本记录上一冻结基线。实际成本超过基线时给出超预算提示。费率和逐人金额可分别授权，入账使用发生日有效费率并保存归集版本。
- 间接分摊支持已入账工时、人数、冻结预算、自定义比例、部门直接成本五种方法。批次保存规则版本和计算底稿，按照最大余数法确定分币尾差。零权重和涉及已决算项目的批次留在待办，可用原参数重试。
- 公司综合、部门成本、项目成本、预算执行、人员工时成本、费用统计、分摊明细和项目决算共用入账成本记录。直接成本归到发生日主部门，间接分摊归到受益项目入账时的主责部门。未知旧归属单列。预算执行用期间结束日最新冻结版本，决算按确认日期筛选并使用锁定基线。
- 报表与 CSV 使用同一数据范围和查询。导出记录操作者、筛选条件和结果。管理层看授权汇总。项目负责人未获逐人金额权限时，金额只显示为多人员项目的整项目合计，期间切片及逐人金额由服务端保护。

台账中的「版本」「依据」可查看追加历史。系统管理提供审批参数、字典、操作与角色矩阵和日志。SQLite 下财务版本有数据库触发器，MySQL 的可选数据库触发器见 [财务版本 SQL](finance_version_guards.mysql.sql)。

## 回归范围

```powershell
$env:ERP_DJANGO_DB = 'sqlite'
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe manage.py test operations contacts
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
npm.cmd --prefix frontend run build
```

项目财务沿用试点的财务确认决算流程。分摊撤销、跨期冲销和正式关账审批需要另定业务流程。正式历史归属由业务人员确认。

### 0014–0017 项目经营扩展迁移说明

新增项目类型/合同字段、月成本计划、里程碑、收入凭据与确认、收入冲销、决算预填写及分摊规则有效期均为新增字段或表。既有项目使用默认类型、零合同金额和空起止日期，旧冻结预算和最终决算不回写。先在与正式库同版本的副本运行 `manage.py migrate --plan` 和 `manage.py migrate`，核对既有项目数量、预算冻结基线、锁定决算和成本总额，再单独审查空合同额历史项目的收入录入规则。

`operations.0017` 在 SQLite 和 MySQL 创建收入交易、最终决算不可更新/删除及最终决算后草稿不可改写的触发器。MySQL 触发器 DDL 在事务外执行。启用二进制日志的 MySQL 实例需由具备触发器创建条件的部署账号执行，独立 MySQL 8.4.9 测试实例使用 `log_bin_trust_function_creators=1` 验证。正式升级前在副本验证迁移及回滚，演示服务使用独立 SQLite。
