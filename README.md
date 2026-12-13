# 项目成本工作台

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
