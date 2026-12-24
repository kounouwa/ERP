# WD项目成本管理系统 MySQL 使用指南

当前架构：Vue 页面通过 Django API 访问数据库，浏览器不直接连接 MySQL。下面的连接信息已在本机验证。

| 项目 | 本机配置 |
| --- | --- |
| 类型 | MySQL |
| 主机 | `127.0.0.1` |
| 端口 | `3307`（不使用默认的 3306） |
| 数据库 | `erp_contacts` |
| 应用数据库账号 | `erp_app` |
| 密码 | 由管理员在本机 `D:/ERP/instance/django-mysql.json` 核对 `password`；不要发到聊天、邮件或 Git |

数据库账号、Django 超级管理员及 Vue 人员账号是三类独立账号。日常查询请使用权限仅为 SELECT 的专用账号，由数据库管理员在 MySQL 中开通；应用账号用于本机 Django 连接。不要把端口直接开放给互联网。

## 用 Navicat 连接和查询

1. 在本机打开 Navicat，选「连接」→「MySQL」，连接名可填 `ERP 本地库`。
2. 输入以上主机与端口、管理员批准的数据库账号和密码，点击「测试连接」，成功后保存。
3. 展开 `erp_contacts` →「表」。双击表可浏览记录；或打开「新建查询」，执行下面的只读 SQL。

```sql
USE erp_contacts;
SELECT DATABASE() AS current_db, @@port AS mysql_port;
SHOW TABLES;

SELECT code, name, department
FROM operations_project
ORDER BY code
LIMIT 20;

SELECT id, subject, status, created_at
FROM contact_submissions
ORDER BY created_at DESC
LIMIT 20;
```

| 表 | 用途 |
| --- | --- |
| `auth_user`、`operations_staffprofile` | 登录账号、岗位角色和所属部门；不直接修改密码列 |
| `operations_project`、`operations_project_members` | 项目、负责人、代理审核人及成员关系 |
| `operations_budget`、`operations_entry` | 预算版本、工时费用和双审状态 |
| `operations_allocation`、`operations_cost`、`operations_finalaccount` | 分摊批次、成本明细和项目决算 |
| `operations_actionlog`、`contact_submissions` | 业务操作记录、前台联系表单 |

试点项目在 Django 后台「ERP 人员与项目 → 项目分派」录入；预算、工时、审核、入账和决算由人员在 Vue 操作。不要在 Navicat 直接更新业务表，否则会绕过权限、双审和操作日志。

## 开发和维护

在包含本版本 `manage.py` 的工作树根目录执行。终端修改环境变量只影响该终端及其启动的子进程。

```powershell
Remove-Item Env:ERP_DJANGO_DB -ErrorAction SilentlyContinue
$env:ERP_MYSQL_CONFIG = 'D:/ERP/instance/django-mysql.json'
$python = 'D:/ERP/.venv/Scripts/python.exe'
& $python manage.py check
& $python manage.py showmigrations operations contacts
& $python manage.py migrate --plan
# 确认计划并备份后再应用迁移：
& $python manage.py migrate
```

迁移前可由授权人员使用 Navicat 备份或 `mysqldump`。示例通过密码提示输入，备份路径要置于非共享、受限目录。先在独立测试库验证恢复，不在当前库试导入。

```powershell
mysqldump --host=127.0.0.1 --port=3307 --user=erp_app --password --single-transaction --no-tablespaces --result-file=erp_contacts_backup.sql erp_contacts
```

若连接失败，先执行 `Test-NetConnection 127.0.0.1 -Port 3307`。端口通但提示拒绝访问时，核对账号、密码和对应账号的来源主机授权；若查询成功却没有项目数据，请检查是否已创建并分派试点项目。
