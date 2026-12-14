# 项目成本工作台

## Vue 财务站点和 Django 后台

Vue 提供工作台、项目台账、预算管理、工时审批、成本分析、项目决算和联系表单。登录后按角色显示功能及数据库记录。系统支持预算冻结、工时双审、成本分摊及归集版本追溯。操作流程见[财务试点说明](operations/README.md)。

环境要求为 Python 3.12 或以上，以及 Node 20.19+（20 系列）或 22.12+。新工作树先用 `py -m venv .venv` 创建自己的 Python 环境。先启动 MySQL，创建 `erp_contacts` 库和仅获该库权限的账号，再配置连接参数。首次配置可用 MySQL 管理账号执行以下 SQL，将示例密码替换为新生成的本地密码。

```sql
CREATE DATABASE erp_contacts CHARACTER SET utf8mb4;
CREATE USER 'erp_app'@'127.0.0.1' IDENTIFIED BY '<local-password>';
GRANT ALL PRIVILEGES ON erp_contacts.* TO 'erp_app'@'127.0.0.1';
```

执行迁移前设置 `ERP_MYSQL_PASSWORD`，或在当前工作树的 `instance/django-mysql.json` 中设定 `password` 和 `port`。

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-django.txt
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py showmigrations contacts operations
.\.venv\Scripts\python.exe manage.py createsuperuser
$env:DJANGO_DEBUG = '1'
$env:DJANGO_CSRF_ORIGINS = 'http://127.0.0.1:5173,http://localhost:5173,http://127.0.0.1:4173,http://localhost:4173'
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8010
```

在另一个终端运行前端。Django 后台入口为 `http://127.0.0.1:8010/admin/`。

```powershell
cd frontend
npm ci
npm run dev
npm run build
```

打开 `http://127.0.0.1:5173/`，选择「超级管理员」，使用本次创建的账号登录。通过「管理后台」创建项目和人员角色，给项目分派负责人及成员。

### MySQL 表和接口

默认数据库是 MySQL。连接参数为 `ERP_MYSQL_HOST`、`ERP_MYSQL_PORT`、`ERP_MYSQL_DATABASE`、`ERP_MYSQL_USER`、`ERP_MYSQL_PASSWORD`。缺省地址和端口为 `127.0.0.1:3306`，库名和应用账号分别为 `erp_contacts` 和 `erp_app`。本机配置也可写入 Git 忽略的 `instance/django-mysql.json`，其中 `port` 为数字，`password` 为应用账号密码。设置 `ERP_DJANGO_DB=sqlite` 可用隔离的本地 SQLite 调试。

本次开发使用独立的本机 MySQL 实例，端口 `3307`。重启电脑后可以用以下命令恢复该实例，再启动 Django。

```powershell
$mysqlBase = Join-Path $env:LOCALAPPDATA 'ERPWorkbench/mysql/mysql-8.4.9-winx64'
$dataDir = Join-Path (Get-Location) 'instance/mysql-data'
& (Join-Path $mysqlBase 'bin/mysqld.exe') --no-defaults "--basedir=$mysqlBase" "--datadir=$dataDir" --port=3307 --bind-address=127.0.0.1 --mysqlx=OFF --console
```

并行验收时，可在第二个工作树用独立的 SQLite 开发库。第二个后端终端设置 `ERP_DJANGO_DB=sqlite`、`ERP_COOKIE_NAMESPACE=finance_review`、`DJANGO_CSRF_ORIGINS=http://127.0.0.1:5174`，迁移后运行 `manage.py runserver 127.0.0.1:8011`。第二个前端终端设置 `ERP_FRONTEND_PORT=5174`、`ERP_BACKEND_URL=http://127.0.0.1:8011` 后启动 Vite。并行使用 MySQL 时，为第二套实例另建专用数据库与账号。

迁移 `contacts.0001_initial` 建立 `contact_submissions` 表。字段如下。

| 字段 | 用途 |
|---|---|
| `id`、`request_id` | 自增长主键、唯一提交 UUID。迁移前的历史记录可无提交 UUID |
| `name`、`email` | 联系人和邮箱，必填 |
| `phone`、`organization` | 联系电话和单位或部门，选填 |
| `subject`、`message` | 主题和详细说明，必填 |
| `status` | 处理状态，默认待处理 |
| `created_at`、`updated_at` | 创建及更新时间 |

Vue 先调用 `GET /api/csrf/`，再携带 Cookie、`X-CSRFToken` 及包含 UUID 的 `Idempotency-Key` 向 `POST /api/contact-submissions/` 提交 JSON。首次成功返回 `201` 和记录编号，同一编号及内容的重试返回 `200` 和原编号。编号复用但内容不同返回 `409`，字段校验错误返回 `422`。联系表单需要有业务角色的账号或本机超级管理员登录，单进程本地模式每个来源地址每分钟最多提交 10 条新记录，超限返回 `429`。多进程或对外部署时在入口统一限流。管理后台的「联系表单 → 联系表单」支持查询、搜索、筛选及处理状态更新。

后台可用 `.\.venv\Scripts\python.exe manage.py createsuperuser` 建立账号。昵称使用 Django 用户资料的「名字」字段。本地试用凭据存放于 `instance/`。接入真实数据前需配置持久的 `DJANGO_SECRET_KEY`、运维账号、部署主机和数据库权限。

### 验证

```powershell
$env:ERP_DJANGO_DB = 'sqlite'
.\.venv\Scripts\python.exe manage.py test contacts operations
Remove-Item Env:ERP_DJANGO_DB
```

浏览器回归使用一个可丢弃的演示库和隔离的 Vue 实例。设置 `ERP_TEST_FRONTEND` 为测试实例地址，设置 `ERP_TEST_MEMBER_USER` 和 `ERP_TEST_MEMBER_PASSWORD` 为该实例中的项目成员凭据。可将 `ERP_PLAYWRIGHT_MODULE` 设为已安装的 Playwright 模块路径，并按需设置 `ERP_BROWSER_CHANNEL=msedge`，然后运行 `node frontend/tests/contact-retry.cjs`。该脚本会提交一条测试记录。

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
