# 编号升序与删除/撤回能力实施报告

实施日期：2026-12-24
工作目录：`D:\ERP`
本机正式站：`http://127.0.0.1:5173/`（Django `8010`，MySQL `3307 / erp_contacts`）
隔离验收站：`http://127.0.0.1:5174/`（Django `8011`，MySQL `3317 / erp_item22_clone`）

## 1. 完成结论

已完成两项追加需求，并已发布到本机正式站：

1. 业务编号改为按同系列历史有效最大数字的下一号自动递增（升序），保留旧前缀、历史编号、旧倒序高水位和预留表，删除不回退、不回收、不重填。
2. 对前台和 Django 后台的主要可创建对象补充了与新增入口对应的删除、撤回、归档或停用路径；服务端统一校验权限、资源范围、关联和业务状态，写入审计，不破坏已入账、已冻结、已审批、已决算和审计记录。

未提交 Git。未操作云端 ECS；当前无云端授权通道，不能声称云端已发布。

## 2. 编号策略与实际入口

### 2.1 实际服务与入口

- 统一编号服务：`operations/business_numbers.py`、`operations/submissions.py`
- 编号与回执表：`BusinessNumberSequence`、`BusinessNumberReservation`、`BusinessSubmission`
- 迁移：`0021_descending_business_numbers`、`0022_organization_number_series`、`0023_ascending_business_numbers`、`0028_preserve_unstarted_watermark`
- 前台入口：
  - 项目：`/projects/` 的“新增项目”，以及 Django Admin 项目新增页
  - 组织管理：`/organization/` 的公司、部门、岗位、成本中心、费用类别、员工档案、分摊规则
  - 分摊：`/costs/` 的“分摊间接成本”
  - Django Admin：公司、部门、岗位、成本中心、费用类别、员工档案、项目新增页
- 编号系列：`COM`、`DEP`、`POS`、`CC`、`EXP`、`EMP`、`RULE`、`PRJ`、`ALLOC`

### 2.2 发号规则

1. 空系列从 `1` 开始，例如 `COM-1`、`PRJ-1`。
2. 同系列已有有效历史编号时，按数值取最大值，下一号为 `最大值 + 1`，按整数比较，不按字符串比较（`PRJ-99` 大于 `PRJ-1000` 的比较不会出现字符串排序错误）。
3. 只将本系列规范编号（`前缀-数字`，以及旧版碰撞后缀 `前缀-数字-数字`）计入该系列自动序列；`WD-*`、`P-*`、`WD-2026-*` 等外部/他族编号不作为本系列自动高水位，也不会被改写。
4. 历史显式编号（包括 `LEGACY-9`、`WD-DEMO`、旧倒序遗留号）原样保留，不批量重编号。
5. 删除、撤回、归档、停用或失败回滚不回收号码，不降低 `next_value`；后续继续向上发号。
6. 每次发号在同一数据库事务中锁定序列、写入预留号、写入业务记录和提交回执；并发请求不会重号。
7. `BusinessSubmission` 以 `(user, scope, key)` 保证重试幂等；同一提交标识和相同内容重放返回原结果，不同内容返回 409。
8. `BusinessNumberReservation` 阻止曾经发放过的号码再次使用；历史编号和删除前的预留均保留。
9. 旧倒序序列（`0021/0022`）已发号时，`0023` 将预留表中的最高水位保留到 `next_value`；未发号但预置了更高水位的序列，发号时取 `max(next_value, 当前历史最大值, 已预置预留最大值) + 1`，不欺骗升序定义。
10. 达到 `2^63 - 1` 时返回 409“编号已用尽”，不会回绕或复用。

### 2.3 正式库编号现状

正式库迁移后序列：

- `COM`: 未启动（当前历史有效同族号为 0）
- `DEP`: `next_value=999999`、`started=True`，预留 `DEP-999998`、`DEP-999999`，兼容旧倒序高水位，下一次从 `DEP-1000000` 继续
- `POS`: `next_value=6`（历史 `WD-01` 等非本族规范号不计入）
- `CC`: `next_value=0`（历史 `CC-AI` 等非数字后缀不计入）
- `EXP`: `next_value=0`
- `EMP`: `next_value=28`（历史 `WD0001` 等不混入本族）
- `RULE`: `next_value=0`
- `PRJ`: `next_value=0`、`started=False`（历史 `WD-*`、`P-01` 等外部格式不混入本族，下一次发 `PRJ-1`）
- `ALLOC`: `next_value=0`、`started=False`（历史 `WD-WD-...` 外部格式不混入本族，下一次发 `ALLOC-1`）

正式库没有因本任务批量重编号，现有业务行数和旧列值保持不变。

## 3. 删除、撤回与保护矩阵

统一服务：`operations/deletions.py` 的 `delete_instance` / `delete_draft`，API 为 `POST /api/erp/delete/<entity>/<id>/`，请求体 `{ "reason": "..." }`。前台通过原因输入和确认弹窗调用，Django Admin 通过带原因的确认页调用同一服务。

审计：

- 所有成功操作写入 `ActionLog`（动作 `delete`，目标 `<entity>:<id>`）和 `BusinessDeletion`（实体、对象 ID、标签、原因、操作人、时间、删除前完整快照）。
- 软撤回对象保留原记录、编号和审计；物理删除草稿也先保存快照和 ID，再删除，避免审计丢失 ID。
- 已关联/已确认并发删除由行锁、关联查询和数据库外键/完整性异常返回 409；重复撤回或不存在返回 409/404；越权返回 403。

### 3.1 删除矩阵

| 对象 | 新增/创建入口 | 删除/撤回方式 | 权限与范围 | 保护与业务语义 |
|---|---|---|---|---|
| 公司 Company | 组织管理“新增公司”、Admin | 未引用草稿物理删除；已引用提示停用 | 超级管理员；资源范围校验 | 有部门、任职、项目、员工、成本中心、费用类别、管理范围、分摊或阶段引用时 409，不破坏组织和财务引用 |
| 部门 Department | 组织管理“新增部门”、Admin | 未引用草稿物理删除；历史/已引用提示停用 | 超级管理员 | 有下级、任职、员工、项目、成本中心、授权、管理范围、分摊、成本、投入或规则引用时 409；历史部门不可删 |
| 岗位 Position | 组织管理“新增岗位”、Admin | 未引用物理删除；已引用提示停用 | 超级管理员 | 被员工档案或任职引用时 409 |
| 成本中心 CostCenter | 组织管理“新增成本中心”、Admin | 未引用物理删除；已引用提示停用 | 超级管理员 | 被员工或项目引用时 409 |
| 费用类别 ExpenseCategory | 组织管理“新增费用类别”、Admin | 无历史填报物理删除；已使用提示停用 | 超级管理员 | 已有该类别投入历史时 409 |
| 员工档案 StaffProfile | 组织管理“新增员工档案”、Admin | 无业务关联物理删除；有关联提示停用账号 | 超级管理员 | 任职、投入、费率、项目分派、项目、成本、授权、提交回执或操作审计引用时 409；保留账号与历史 |
| 员工任职 EmployeeAppointment | 组织管理“新增有效期任职” | 已到期且非历史遗留任职物理删除 | 超级管理员 | `legacy` 任职及当前/未来有效任职 409，避免删除生效中组织归属 |
| 项目 Project | 项目页“新增项目”、Admin | 未引用草稿归档（`archived=True`） | 超级管理员；负责人仅可维护非决算项目 | 有预算、投入、成本、收入、决算、预测、任务或审计版本时 409；项目不物理删除，保留编号和历史 |
| 项目分派 ProjectAssignment | 组织管理“新增项目角色或成员” | 非历史、非当前负责人的分派物理删除 | 超级管理员 | 历史待确认分派、当前负责人/代理审核人 409；先改派再删除 |
| 项目阶段 ProjectStage | 组织管理“新增项目阶段”、Admin | 无任务且非唯一启用阶段时物理删除 | 超级管理员 | 有任务或为项目唯一启用阶段时 409，可停用保留 |
| 项目任务 ProjectTask | 组织管理“新增项目任务”、Admin | 无历史工时引用时物理删除 | 超级管理员 | 有历史工时记录时 409，可停用保留 |
| 预算 Budget | 预算页编制预算/月度工作台、Admin 只读 | 未提交、未冻结、未决算、未用于决算预填写的草稿软撤回（`withdrawn`） | 负责人限本人项目；财务/管理员按范围；成员仅本人投入 | 冻结、已退回、已提交审核、已用于决算预填写、项目已决算或存在正式财务版本时 409；草稿撤回保留记录和版本 |
| 工时费用 Entry | 工时与费用“填报”、Admin 只读 | 未入账、未审批、未决算的草稿软撤回 | 成员本人；负责人/财务按项目范围；管理员 | 已入账、已进入审批链、已产生财务版本或项目已决算时 409；审批记录和入账凭证不物理删除 |
| 分摊批次 Allocation | 财务“分摊间接成本” | 待分摊、未带规则版本、未入账且未引用决算时物理删除 | 财务/管理员；公司范围 | 已入账、已有成本、已决算、规则版本关联时 409；已入账批次使用现有冲回流程 |
| 分摊规则 AllocationRule | 组织管理“新增分摊规则” | 未启用、无审计版本、无使用版本时物理删除 | 财务/管理员按范围 | 启用或已有 `FinancialVersion`/分摊版本时 409；通过停用和有效期维护 |
| 员工费率 StaffRate | 组织管理“新增有效费率” | 无审计、无成本来源时物理删除 | 财务/管理员按范围 | 已有审计版本或入账成本来源时 409；历史费率保留 |
| 收入凭据 RevenueEvidence | 收入凭据“录入凭据” | 未确认、未决算时软撤回（`RevenueEvidenceWithdrawal`），原行保留 | 财务/管理员；公司项目范围 | 已有收入确认或项目已决算时 409；已确认收入通过现有冲销流程保留原记录 |
| 决算预填写 FinalAccountDraft | 决算页“预填写” | 未最终决算时软撤回（`withdrawn`） | 财务/管理员按范围 | 项目已最终决算时 409；审计版本和预填记录保留 |
| 项目里程碑 ProjectMilestone | 项目计划“新增里程碑” | 未最终决算时停用（`active=False`） | 财务/管理员按范围 | 项目已最终决算时 409；通过项目计划保存完整列表维护 |
| 月度成本计划 ProjectMonthlyPlan | 项目计划“新增月份” | 未入账、未过去月份、未最终决算时停用 | 财务/管理员按范围 | 已入账、过去月份或项目已决算时 409 |
| 部门授权 DepartmentAuthorization | 组织管理授权入口 | 删除授权并审计 | 超级管理员 | 撤销后失去对应范围权限；保留操作日志 |
| 管理范围 ManagementScope | 组织管理管理范围入口 | 删除范围并审计 | 超级管理员 | 撤销后失去对应范围权限；保留操作日志 |
| 成本 Cost、最终决算 FinalAccount、财务版本 FinancialVersion、操作日志 ActionLog、审计 BusinessDeletion | 业务入账/审批/决算自动生成，Admin 只读 | 不提供物理删除 | 无删除入口 | 属于会计依据、审批链和审计，必须保留；更正通过现有冲销/退回/决算流程 |

### 3.2 不可删对象说明

- 已入账投入、成本、已确认收入、已冻结预算、已审批记录、已最终决算项目和已发布财务版本均不提供物理删除；界面和 API 返回明确冲突原因，并引导使用现有冲销、退回、冻结或决算流程。
- 主键和关联对象不会被物理删成孤儿；`PROTECT`、审计触发器、`FinancialVersion`、`BusinessDeletion` 和 `RevenueEvidenceWithdrawal` 保留。
- 删除服务不新增绕过冻结、审核或最终决算的入口。

## 4. 迁移、备份与数据保护

### 4.1 备份

正式库迁移前备份：

- SQL：`D:\ERP\instance\item22-ascending-delete\formal-pre-20261224-142446-0027\erp_contacts.sql`（335,746 bytes）
- 迁移前前端：同目录 `previous-dist`
- 迁移前快照：`D:\ERP\output\item22-ascending-delete\formal-before-0027.json`

正式库迁移前状态：`operations.0022_organization_number_series`，48 张表、2098 行、13 个触发器。

### 4.2 正式库迁移

已在本机正式库 `127.0.0.1:3307 / erp_contacts` 执行：

- `0023_ascending_business_numbers`
- `0024_business_deletion`
- `0025_withdrawable_drafts`
- `0026_evidence_withdrawal_audit`
- `0027_finalaccountdraft_withdraw_reason_and_more`
- `0028_preserve_unstarted_watermark`

迁移后快照：`formal-after-0028.json` / `formal-final-readonly.json`，50 张表、2114 行、13 个触发器，迁移号 `0028_preserve_unstarted_watermark`。

核对结果：

- 新增表：`operations_businessdeletion`、`operations_revenueevidencewithdrawal`
- 公司 1→1、部门 6→6、项目 31→31、预算 62→62、投入 132→132、决算草稿 1→1、分摊 132→132
- `auth_permission`、`django_content_type`、`django_migrations` 只增加新模型权限/内容类型/迁移记录
- 旧业务列没有批量重写；`DEP` 高水位保留 `DEP-999998/999999`
- 未发现项目/公司/部门/岗位/成本中心/费用类别/分摊规则/分摊批次的重复规范业务号；历史员工号 `WD0001` 等按原样保留

### 4.3 前端构建

已执行 `npm run build`，正式前端最新主包：

- `frontend/dist/assets/boot-BVBnudWX.js`

正式 5173 页面已确认加载该主包。

## 5. 测试与实测

### 5.1 自动化测试

- SQLite：`manage.py test operations`，`Ran 76 tests ... OK`
- MySQL 8.4.9 隔离库 `127.0.0.1:3317 / erp_item22_test`：`Ran 76 tests ... OK`
- 测试覆盖编号升序、数值比较、显式历史号保留、外部/他族号不混入、旧预留高水位、并发发号、重试幂等、删除不回退、草稿软撤回、冻结/入账/审批/决算拒绝、引用保护、重复删除、越权、审计快照、Django Admin 安全删除与新增。

### 5.2 隔离 MySQL clone 迁移与 API

- 从备份恢复的隔离库 `erp_item22_clone` 成功从 `0022` 迁移到 `0027`，旧列逐列核对与备份一致；`DEP` 预留高水位保留。
- `verify_mysql_clone.py` 实测：
  - 公司草稿 `COM-1` 删除后下一号 `COM-2`，继续升序；
  - 项目生成 `PRJ-11`；
  - 预算、投入草稿软撤回；
  - 收入凭据软撤回后原行保留、API 列表隐藏；
  - 负责人本人草稿撤回成功，重复/越权返回 403/409。
- 隔离 API 补充检查：不存在记录 404、负责人/财务越权删除公司 403、被引用公司 409；`BusinessDeletion` 与 `RevenueEvidenceWithdrawal` 计数增长。

### 5.3 真实浏览器 UI 验收（隔离 5174 / 8011）

使用 Microsoft Edge（Playwright CLI，`--browser msedge`）在隔离 clone 上完成：

- 超级管理员登录：`/organization/?tab=companies`
  - 新增公司得到 `COM-3`，页面显示“资料已保存。编号 COM-3”；
  - 点击“撤回草稿”出现原因 prompt 和确认 confirm，确认后显示“记录已撤回或归档，审计记录已保存”，刷新后记录消失；
  - 再次新增得到 `COM-4`，确认删除后不回退；
  - `WD-DEMO` 被引用，撤回时服务端返回并显示“公司仍有关联任职、项目或档案，不能删除；请改为停用。”；
  - 390px 窄屏下组织管理、新增公司和撤回按钮仍可见，窄屏实际撤回 `COM-2` 成功。
- 财务账号 `wd-import-0002`：
  - 登录成功，组织管理页无“新增公司/新增部门/撤回草稿”等管理员入口；
  - 收入凭据区录入 `UI-EXT-ITEM22-1` 后出现“撤回凭据”，填写原因并确认后列表隐藏，刷新后仍不可见。
- 项目负责人账号 `wd-import-0004`：
  - 直接访问 `/organization/` 显示“当前角色无此页面权限”；
  - `/budgets/` 中 `PRJ-11` 的草稿可通过“撤回草稿”填写原因并撤回，页面显示“已撤回”。
- Django Admin：
  - 普通财务账号访问后台被拒绝并提示无访问权限；
  - 超级管理员登录后，公司新增页显示“系统自动生成（按当前有效最大号升序递增）”；
  - 公司变更页有“撤回或归档”入口，确认页要求必填撤回原因，并说明会校验权限、资源范围、关联状态并记录操作人、时间、原因和快照；
  - 空原因提交返回 422，带原因提交成功 302。

截图与证据：

- `isolated-admin-desktop.png`
- `isolated-admin-390.png`
- `isolated-admin-390-after-delete.png`
- `isolated-admin-list.png`
- `isolated-admin-add.png`
- `isolated-admin-delete-confirm.png`

### 5.4 正式站只读验收

正式站只读访问均返回 200：

- `/`
- `/monthly/`
- `/organization/`
- `/guide/`
- `/api/erp/session/`
- `/admin/login/`

正式前端加载 `boot-BVBnudWX.js`，正式库最终快照 `formal-final-readonly.json` 显示 50 张表、2114 行、迁移 `0028`。正式站未执行真实新增、删除、撤回或写入测试。

## 6. 帮助、流程与措辞核对

- 前台项目/组织/预算/收入/计划帮助已更新为“按该组历史有效最大数字的下一号递增发放”“编号不会回收”“草稿可撤回，已生效记录使用冻结、冲销、退回或作废流程”。
- `frontend/src`、`frontend/guide`、`operations/templates` 中未发现“降序/递减/从最大递减/倒序/最大号减”等相反操作说明。
- Django Admin 编号字段为只读展示，新增表单提示“系统自动生成（按当前有效最大号升序递增）”。
- 旧的 `revoke-department-scope`、`revoke-management-scope` API 已接入统一删除服务和审计。

## 7. 认证/SSO 说明

当前仓库未发现 OIDC、SAML、LDAP 等外部 SSO 提供方配置；实际使用现有 `/api/erp/session/` 角色账号密码会话认证和 Django Admin 会话认证。本次已在隔离环境真实核对超级管理员、财务、项目负责人角色及页面/API 权限；正式站仅做只读验证，未改变正式认证配置。

## 8. 未完成/限制

- 云上 ECS 部署：无授权通道，未部署，不能声称已发布。
- 正式站业务数据未写入/删除，删除与编号的写操作验证均在隔离 MySQL clone 和 SQLite/MySQL 测试库完成；这是按任务要求保护正式数据的验证方式。
- 已入账、已确认、已冻结、已审批、已最终决算及审计类记录按业务语义保留，不提供物理删除，需使用现有冲销/退回/决算流程。
