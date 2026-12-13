# 人员登录与项目财务试点

Vue 顶栏「人员登录」选择岗位。账号与岗位不匹配时系统拒绝登录。Django 后台保留原超级管理员入口；后台登录页也提供「业务人员登录」链接。岗位账号不能进入 Django 管理后台。

在配置好 MySQL 后执行：

```powershell
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py provision_erp_user <个人账号> <角色> <部门> --name <姓名> --generate
```

角色参数为 `lead`、`member`、`finance`、`resource`、`management`。每人独立账号；随机密码只在命令成功时显示，由管理员单独交付，或去掉 `--generate` 交互输入。重置须传 `--rotate` 并匹配原角色和部门，命令拒绝修改超级管理员。

工作树可用 `ERP_MYSQL_CONFIG` 指向本机已有的配置文件，无需复制凭据。若使用非默认前端或后端地址，同时配置 `ERP_FRONTEND_URL`、`DJANGO_CSRF_ORIGINS`、`ERP_BACKEND_URL` 与 `VITE_ERP_ADMIN_URL`。

超级管理员在「ERP 人员与项目」维护人员角色和项目分派。项目需设置部门、负责人和成员；负责人本人填报时另设一名项目线代理。行政线按人员所属部门审核，部门名称必须一致。

项目负责人在「预算管理」编制新版本，财务冻结后作为当前基线。「工时审批」记录发生日期、阶段、任务、工时分钟和费用；项目线和行政线分别审核，退回重提后两条线重审。双审通过后，财务按适用小时费率核算入账，再从「成本分析」按部门、日期内已入账直接工时分摊。零基数或涉及已决算项目时保留为未分配；可按原单号和原参数重跑。决算锁定冻结基线，拒绝存在未入账投入或部门未分摊批次的项目。成本及经营汇总可导出 CSV。

试点未开放费率版本管理、分摊批次撤销和跨期冲销，不能直接修改已决算数据。未经业务和财务验收不用于正式关账。

```powershell
$env:ERP_DJANGO_DB = 'sqlite'
.\.venv\Scripts\python.exe manage.py test operations contacts
npm.cmd --prefix frontend run build
```
