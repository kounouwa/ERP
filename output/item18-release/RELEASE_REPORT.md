# Item 18 正式站发布与验收

2026-12-22，月度工作台和「使用引导」已发布到 D:/ERP 的 WD财务系统。项目启动器通过原有 5173 入口提供 D:/ERP/frontend/dist 的构建产物。月度预算、月度决算和毛利预警继续使用后端角色与项目范围授权。

## 版本与服务

| 服务 | 版本或发布内容 | 监听 | 核验 |
| --- | --- | --- | --- |
| Vue 前端 | Vue 3.5.47、Vite 8.4.2、Driver.js 1.14.0、Node.js 26.14.0 | 127.0.0.1:5173，PID 34832 | 首页、月度工作台、使用教程和 API 代理响应 200 |
| Django | 6.0.11，项目原有本机 runserver | 127.0.0.1:8010，PID 35344 | 后台登录页响应 200，直连与代理均能识别已登录业务会话 |
| MySQL | 8.4.9，erp_contacts | 127.0.0.1:3307，PID 34924 | 迁移至 operations.0019_usage_guide_result |

Git 基线为 cfe236d，发布包含主工作树中已验收的 item 18 与本轮引导改动。本轮未提交 Git。源码下载包 SHA-256 与发布前一致。 [构建日志](build.log)

Driver.js 从与指定 GitHub 仓库对应的 npm 包安装并锁定 1.14.0。引导等待登录确认和页面控件出现，经授权导航高亮真实控件。有对应待办或工作表单时可定位到对应控件，空待办时有项目选择或刷新入口。完成或显式跳过保存到账号级记录。顶部入口可从首页或当前月度工作台开始重看。

## 数据库备份与对账

- 冷备份位于 C:/Users/asus/AppData/Local/ERPWorkbench/migration-backups/item18-release-task_74deac4159a9/cold-datadir。备份时 MySQL 已停止，正式目录、冷备和启动前的演练副本共 247 个文件、219,510,986 字节，逐文件 SHA-256 一致。同级保存 cold-manifest.json 和旧前端产物 previous-dist。
- 使用同版 MySQL 在独立目录和回环端口 13307 启动副本。正式库与副本的迁移前逐表快照和迁移计划一致。两者分别成功执行 0018_monthly_workbench 和 0019_usage_guide_result。正式站前后端在迁移期间保持离线，演练端口现已关闭。
- 正式库从 42 表、2,045 行增至 45 表、2,062 行。三张新表 operations_budgetline、operations_marginalertreview、operations_usageguideresult 均为空。增加的 17 行来自 Django 迁移、内容类型及权限元数据，已有 13 个触发器一致。正式与副本的新权限编号分配及迁移时间戳有差异，权限语义、已有授权、迁移列表和表结构一致。
- 既有业务及账号表逐表内容摘要一致。包括 38 个用户、31 个项目、62 条预算、132 条投入、396 条成本、7 条项目决算、79 条财务版本及 9 条操作记录。验收未新建正式业务记录，正式毛利警戒线继续由管理员按现有设置流程配置。
- 正式浏览器使用现有角色账号，业务接口仅执行读操作。完成和跳过的技术写入已验真并回收。共删除 2 条验收引导结果、9 个本轮会话，并还原 4 个验收账号的原登录时间。最终正式快照与迁移后、浏览器验收前的快照逐表一致。

备份同级保存 clone-before.json、clone-after.json、formal-before.json、formal-after.json、formal-final.json 和两份迁移计划。快照包含表行数、内容摘要、结构摘要和触发器摘要。

## 验收结果

- 正式 Edge 159.0.4402.72，1440×960 与 390×844。登录前无引导。项目负责人首次登录后自动出现，实测下一步、上一步、点击被照亮的入口、步骤进度、完成和跳过。清空浏览器会话存储后刷新仍保留账号结果。顶部入口可用 Enter 重开，Escape 后焦点回到入口。已检查的提示框与高亮控件互不重叠，页面无横向溢出。 [正式浏览器证据](browser-evidence.json)
- 正式财务角色出现审核步骤，月度任务接口返回 200，页面无负责人提交按钮。总经理角色出现毛利预警步骤，月度页面无预算和决算步骤，成本账页拒绝访问，后台接口返回 403。两角色访问 Django 管理页均转到登录页。当前验收账号的正式待办为空，实测落点为「刷新数据」。
- 内存 SQLite 共 40 项测试通过，含月预算提交、冻结、预算基线、月度决算、预警、越权、重复提交及账号级引导状态。独立 SQLite 实例使用正式构建产物复验财务审核、负责人反馈、总经理确认控件的聚光位置与可点击区域，并通过浏览器登录该实例的 Django 管理后台。业务写入限于独立 SQLite，隔离监听现已关闭。 [隔离浏览器证据](isolated-browser-evidence.json)
- 正式后台登录界面、业务会话和越权拒绝已实测。本机现有保管材料未提供可用于当前正式超级管理员的有效凭据，正式后台管理员登录后页面仍待有权管理员验证。

## 截图

- 正式站项目负责人 [桌面首页](lead-desktop-home.png) · [桌面月度工作台](lead-desktop-workbench.png) · [窄屏首页](lead-narrow-home.png) · [窄屏月度工作台](lead-narrow-workbench.png)
- 正式站 [财务桌面首页](finance-desktop-home.png) · [总经理窄屏月度工作台](management-narrow-workbench.png)
- 隔离 SQLite [财务预算审核](isolated-finance-review.png) · [总经理沟通确认](isolated-management-confirm.png)
