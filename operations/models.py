from django.conf import settings
from django.db import models
from django.core.serializers.json import DjangoJSONEncoder
from django.db.models import Q

User = settings.AUTH_USER_MODEL


class Role(models.TextChoices):
    LEAD = "lead", "项目负责人"
    MEMBER = "member", "项目成员"
    FINANCE = "finance", "财务人员"
    RESOURCE = "resource", "部门/资源负责人"
    MANAGEMENT = "management", "管理层"


class Company(models.Model):
    code = models.CharField("公司编号", max_length=24, unique=True)
    name = models.CharField("公司名称", max_length=120, unique=True)
    active = models.BooleanField("启用", default=True)

    class Meta:
        verbose_name = "公司"
        verbose_name_plural = "公司"
        ordering = ("code",)

    def __str__(self):
        return f"{self.code} {self.name}"


class Department(models.Model):
    company = models.ForeignKey(Company, verbose_name="所属公司", on_delete=models.PROTECT,
                                null=True, blank=True, related_name="departments")
    parent = models.ForeignKey("self", verbose_name="上级部门", on_delete=models.PROTECT,
                               null=True, blank=True, related_name="children")
    code = models.CharField("部门编号", max_length=32)
    name = models.CharField("部门名称", max_length=120)
    legacy = models.BooleanField("待确认历史归属", default=False)
    active = models.BooleanField("启用", default=True)

    class Meta:
        verbose_name = "部门"
        verbose_name_plural = "部门"
        ordering = ("company_id", "code")
        constraints = [models.UniqueConstraint(fields=("company", "code"), name="erp_department_code")]

    def __str__(self):
        return f"{self.name}（待确认）" if self.legacy else self.name


class Position(models.Model):
    code = models.CharField("岗位编号", max_length=32, unique=True)
    name = models.CharField("岗位名称", max_length=100)
    active = models.BooleanField("启用", default=True)

    class Meta:
        verbose_name = "岗位"
        verbose_name_plural = "岗位"
        ordering = ("code",)

    def __str__(self):
        return self.name


class CostCenter(models.Model):
    company = models.ForeignKey(Company, verbose_name="所属公司", on_delete=models.PROTECT,
                                null=True, blank=True, related_name="cost_centers")
    department = models.ForeignKey(Department, verbose_name="所属部门", on_delete=models.PROTECT,
                                   null=True, blank=True, related_name="cost_centers")
    code = models.CharField("成本中心编号", max_length=32)
    name = models.CharField("成本中心名称", max_length=120)
    active = models.BooleanField("启用", default=True)

    class Meta:
        verbose_name = "成本中心"
        verbose_name_plural = "成本中心"
        constraints = [models.UniqueConstraint(fields=("company", "code"), name="erp_cost_center_code")]

    def __str__(self):
        return f"{self.code} {self.name}"


class ExpenseCategory(models.Model):
    company = models.ForeignKey(Company, verbose_name="所属公司", on_delete=models.PROTECT,
                                null=True, blank=True, related_name="expense_categories")
    code = models.CharField("费用类别编号", max_length=32)
    name = models.CharField("费用类别", max_length=100)
    active = models.BooleanField("启用", default=True)

    class Meta:
        verbose_name = "费用类别"
        verbose_name_plural = "费用类别"
        constraints = [models.UniqueConstraint(fields=("company", "code"), name="erp_expense_category_code")]

    def __str__(self):
        return self.name


class StaffProfile(models.Model):
    user = models.OneToOneField(User, verbose_name="登录账号", on_delete=models.CASCADE, related_name="erp_profile")
    role = models.CharField("业务角色", max_length=16, choices=Role.choices)
    department = models.CharField("所属部门", max_length=80, blank=True)
    employee_code = models.CharField("员工编号", max_length=32, blank=True, db_index=True)
    external_source = models.CharField("外部系统", max_length=40, blank=True)
    external_id = models.CharField("外部员工编号", max_length=80, blank=True)
    company = models.ForeignKey(Company, verbose_name="所属公司", on_delete=models.PROTECT,
                                null=True, blank=True, related_name="staff")
    home_department = models.ForeignKey(Department, verbose_name="主部门", on_delete=models.PROTECT,
                                        null=True, blank=True, related_name="staff_profiles")
    position = models.ForeignKey(Position, verbose_name="当前岗位", on_delete=models.PROTECT,
                                 null=True, blank=True, related_name="staff_profiles")
    cost_center = models.ForeignKey(CostCenter, verbose_name="成本中心", on_delete=models.PROTECT,
                                    null=True, blank=True, related_name="staff_profiles")
    can_view_rates = models.BooleanField("可查看费率", default=False)
    can_view_person_amounts = models.BooleanField("可查看逐人金额", default=False)
    active = models.BooleanField("在职", default=True)

    class Meta:
        verbose_name = "人员角色"
        verbose_name_plural = "人员角色"

    def __str__(self):
        return str(self.user)


class EmployeeAppointment(models.Model):
    user = models.ForeignKey(User, verbose_name="员工", on_delete=models.PROTECT, related_name="appointments")
    company = models.ForeignKey(Company, verbose_name="任职公司", on_delete=models.PROTECT,
                                null=True, blank=True, related_name="appointments")
    department = models.ForeignKey(Department, verbose_name="任职部门", on_delete=models.PROTECT,
                                   related_name="appointments")
    position = models.ForeignKey(Position, verbose_name="任职岗位", on_delete=models.PROTECT,
                                 null=True, blank=True, related_name="appointments")
    cost_center = models.ForeignKey(CostCenter, verbose_name="成本中心", on_delete=models.PROTECT,
                                    null=True, blank=True, related_name="appointments")
    starts_on = models.DateField("生效日期")
    ends_on = models.DateField("失效日期", null=True, blank=True)
    is_primary = models.BooleanField("主部门任职", default=True)
    legacy = models.BooleanField("待确认历史归属", default=False)

    class Meta:
        verbose_name = "有效期任职"
        verbose_name_plural = "有效期任职"
        ordering = ("user_id", "starts_on", "pk")
        indexes = [models.Index(fields=("user", "is_primary", "starts_on", "ends_on"))]


class DepartmentAuthorization(models.Model):
    profile = models.ForeignKey(StaffProfile, verbose_name="部门负责人账号", on_delete=models.CASCADE,
                                related_name="department_authorizations")
    department = models.ForeignKey(Department, verbose_name="授权部门", on_delete=models.PROTECT,
                                   related_name="authorizations")
    can_review = models.BooleanField("可审核投入", default=True)
    can_view_people = models.BooleanField("可查看人员投入", default=True)

    class Meta:
        verbose_name = "部门授权"
        verbose_name_plural = "部门授权"
        constraints = [models.UniqueConstraint(fields=("profile", "department"), name="erp_department_grant")]


class ManagementScope(models.Model):
    profile = models.ForeignKey(StaffProfile, verbose_name="管理层账号", on_delete=models.CASCADE,
                                related_name="management_scopes")
    company = models.ForeignKey(Company, verbose_name="授权公司", on_delete=models.PROTECT,
                                related_name="management_scopes")
    department = models.ForeignKey(Department, verbose_name="授权部门", on_delete=models.PROTECT,
                                   null=True, blank=True, related_name="management_scopes")

    class Meta:
        verbose_name = "管理层数据范围"
        verbose_name_plural = "管理层数据范围"
        constraints = [models.UniqueConstraint(fields=("profile", "company", "department"),
                                                name="erp_management_scope")]


class StaffRate(models.Model):
    user = models.ForeignKey(User, verbose_name="员工", on_delete=models.PROTECT, related_name="erp_rates")
    company = models.ForeignKey(Company, verbose_name="费率公司", on_delete=models.PROTECT, null=True, blank=True)
    starts_on = models.DateField("生效日期")
    ends_on = models.DateField("失效日期", null=True, blank=True)
    hourly_rate = models.DecimalField("小时费率", max_digits=12, decimal_places=4)
    currency = models.CharField("币种", max_length=3, default="CNY")
    created_by = models.ForeignKey(User, verbose_name="录入人", on_delete=models.PROTECT,
                                   related_name="created_erp_rates")
    created_at = models.DateTimeField("录入时间", auto_now_add=True)

    class Meta:
        verbose_name = "有效期费率"
        verbose_name_plural = "有效期费率"
        ordering = ("user_id", "starts_on")


class SystemParameter(models.Model):
    key = models.CharField("参数编号", max_length=64, unique=True)
    label = models.CharField("参数名称", max_length=120)
    value = models.JSONField("参数值", default=dict)
    updated_by = models.ForeignKey(User, verbose_name="更新人", on_delete=models.PROTECT,
                                   null=True, blank=True, related_name="updated_erp_parameters")
    updated_at = models.DateTimeField("更新时间", auto_now=True)

    class Meta:
        verbose_name = "系统参数"
        verbose_name_plural = "系统参数"


class AppendOnlyQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ValueError("These records are append-only.")

    def delete(self):
        raise ValueError("These records are append-only.")


class AppendOnlyRecord(models.Model):
    objects = AppendOnlyQuerySet.as_manager()

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError("These records are append-only.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("These records are append-only.")


class Project(models.Model):
    PROJECT_TYPES = (("delivery", "客户交付"), ("platform", "平台研发"), ("data", "数据建设"), ("ai", "AI 研发"))
    code = models.CharField("项目编号", max_length=32, unique=True)
    name = models.CharField("项目名称", max_length=120)
    project_type = models.CharField("项目类型", max_length=16, choices=PROJECT_TYPES, default="delivery")
    starts_on = models.DateField("项目开始日期", null=True, blank=True)
    ends_on = models.DateField("项目结束日期", null=True, blank=True)
    contract_amount = models.DecimalField("合同金额", max_digits=16, decimal_places=2, default=0)
    planned_cost = models.DecimalField("计划成本", max_digits=16, decimal_places=2, default=0)
    revenue_method = models.CharField("收入确认方式", max_length=12, choices=(("acceptance", "客户签收"), ("invoice", "开票")), default="acceptance")
    department = models.CharField("归属部门", max_length=80)
    lead = models.ForeignKey(User, verbose_name="项目负责人", on_delete=models.PROTECT, related_name="erp_led_projects")
    alternate = models.ForeignKey(User, verbose_name="项目线代理审核人", on_delete=models.PROTECT, null=True, blank=True,
                                  related_name="erp_review_projects")
    members = models.ManyToManyField(User, verbose_name="项目成员", blank=True, related_name="erp_projects")
    company = models.ForeignKey(Company, verbose_name="所属公司", on_delete=models.PROTECT,
                                null=True, blank=True, related_name="projects")
    owner_department = models.ForeignKey(Department, verbose_name="主责部门", on_delete=models.PROTECT,
                                         null=True, blank=True, related_name="owned_projects")
    ownership_confirmed = models.BooleanField("主责部门已确认", default=True)
    cost_center = models.ForeignKey(CostCenter, verbose_name="成本中心", on_delete=models.PROTECT,
                                    null=True, blank=True, related_name="projects")
    phase = models.CharField("项目阶段", max_length=80, blank=True)
    description = models.TextField("项目档案说明", max_length=2000, blank=True)
    archived = models.BooleanField("归档", default=False)

    class Meta:
        verbose_name = "项目分派"
        verbose_name_plural = "项目分派"

    def __str__(self):
        return f"{self.code} {self.name}"


class ProjectAssignment(models.Model):
    LEAD = "lead"
    DELEGATE = "delegate"
    MEMBER = "member"
    ROLES = ((LEAD, "项目负责人"), (DELEGATE, "代理审核人"), (MEMBER, "项目成员"))
    project = models.ForeignKey(Project, verbose_name="项目", on_delete=models.PROTECT, related_name="assignments")
    user = models.ForeignKey(User, verbose_name="员工", on_delete=models.PROTECT, related_name="project_assignments")
    role = models.CharField("项目角色", max_length=12, choices=ROLES)
    starts_on = models.DateField("生效日期")
    ends_on = models.DateField("失效日期", null=True, blank=True)
    legacy = models.BooleanField("待确认历史任职", default=False)

    class Meta:
        verbose_name = "项目任职与成员"
        verbose_name_plural = "项目任职与成员"
        ordering = ("project_id", "role", "starts_on", "pk")
        indexes = [models.Index(fields=("user", "role", "starts_on", "ends_on"))]


class ProjectStage(models.Model):
    project = models.ForeignKey(Project, verbose_name="项目", on_delete=models.PROTECT, null=True, blank=True,
                                related_name="stages")
    company = models.ForeignKey(Company, verbose_name="公司", on_delete=models.PROTECT, null=True, blank=True,
                                related_name="project_stages")
    name = models.CharField("阶段名称", max_length=80)
    sort_order = models.PositiveSmallIntegerField("排序", default=0)
    active = models.BooleanField("启用", default=True)

    class Meta:
        verbose_name = "项目阶段"
        verbose_name_plural = "项目阶段"
        ordering = ("sort_order", "pk")
        constraints = [models.UniqueConstraint(fields=("project", "name"), name="erp_project_stage_name")]


class ProjectTask(models.Model):
    project = models.ForeignKey(Project, verbose_name="项目", on_delete=models.PROTECT, null=True, blank=True,
                                related_name="tasks")
    stage = models.ForeignKey(ProjectStage, verbose_name="项目阶段", on_delete=models.PROTECT,
                              related_name="tasks")
    name = models.CharField("任务名称", max_length=120)
    active = models.BooleanField("启用", default=True)

    class Meta:
        verbose_name = "项目任务"
        verbose_name_plural = "项目任务"
        constraints = [models.UniqueConstraint(fields=("stage", "name"), name="erp_project_task_name")]


class ProjectMilestone(models.Model):
    project = models.ForeignKey(Project, verbose_name="项目", on_delete=models.PROTECT, related_name="milestones")
    name = models.CharField("里程碑名称", max_length=120)
    due_on = models.DateField("计划日期")
    amount = models.DecimalField("计划金额", max_digits=16, decimal_places=2, default=0)
    weight = models.DecimalField("权重", max_digits=7, decimal_places=4, default=0)
    progress = models.DecimalField("进度", max_digits=5, decimal_places=2, default=0)
    evidence = models.CharField("凭据", max_length=255, blank=True)
    active = models.BooleanField("有效", default=True)

    class Meta:
        verbose_name = "项目里程碑"
        verbose_name_plural = "项目里程碑"
        ordering = ("project_id", "due_on", "pk")


class ProjectMonthlyPlan(models.Model):
    project = models.ForeignKey(Project, verbose_name="项目", on_delete=models.PROTECT, related_name="monthly_plans")
    month = models.DateField("执行月份")
    labor_cost = models.DecimalField("计划人工成本", max_digits=14, decimal_places=2, default=0)
    direct_cost = models.DecimalField("计划直接费用", max_digits=14, decimal_places=2, default=0)
    allocated_cost = models.DecimalField("计划分摊成本", max_digits=14, decimal_places=2, default=0)
    actual = models.BooleanField("已入账月份", default=False)
    active = models.BooleanField("有效", default=True)

    class Meta:
        verbose_name = "项目月度成本计划"
        verbose_name_plural = "项目月度成本计划"
        ordering = ("month", "project_id")
        constraints = [models.UniqueConstraint(fields=("project", "month"), name="erp_project_month_plan")]


class RevenueEvidence(AppendOnlyRecord):
    SIGNATURE = "acceptance"
    INVOICE = "invoice"
    KINDS = ((SIGNATURE, "客户签收/验收"), (INVOICE, "发票"))
    project = models.ForeignKey(Project, verbose_name="项目", on_delete=models.PROTECT, related_name="revenue_evidence")
    kind = models.CharField("凭据类型", max_length=12, choices=KINDS)
    reference = models.CharField("凭据编号", max_length=100)
    amount = models.DecimalField("凭据金额", max_digits=16, decimal_places=2)
    expected_on = models.DateField("预计日期")
    created_by = models.ForeignKey(User, verbose_name="录入人", on_delete=models.PROTECT)
    created_at = models.DateTimeField("录入时间", auto_now_add=True)

    class Meta:
        verbose_name = "收入签收或开票凭据"
        verbose_name_plural = "收入签收或开票凭据"
        constraints = [models.UniqueConstraint(fields=("project", "kind", "reference"), name="erp_revenue_evidence_ref")]


class RevenueRecognition(AppendOnlyRecord):
    evidence = models.ForeignKey(RevenueEvidence, verbose_name="收入依据", on_delete=models.PROTECT, related_name="recognitions")
    request_key = models.CharField("幂等编号", max_length=80)
    amount = models.DecimalField("确认金额", max_digits=16, decimal_places=2)
    recognized_on = models.DateField("确认日期")
    created_by = models.ForeignKey(User, verbose_name="确认人", on_delete=models.PROTECT)
    created_at = models.DateTimeField("确认时间", auto_now_add=True)

    class Meta:
        verbose_name = "收入确认记录"
        verbose_name_plural = "收入确认记录"
        constraints = [models.UniqueConstraint(fields=("evidence", "request_key"), name="erp_revenue_recognition_key")]


class RevenueCorrection(AppendOnlyRecord):
    recognition = models.ForeignKey(RevenueRecognition, verbose_name="原收入确认", on_delete=models.PROTECT,
                                    related_name="corrections")
    request_key = models.CharField("幂等编号", max_length=80)
    amount = models.DecimalField("冲销金额", max_digits=16, decimal_places=2)
    corrected_on = models.DateField("冲销日期")
    reason = models.CharField("冲销原因", max_length=255)
    created_by = models.ForeignKey(User, verbose_name="冲销人", on_delete=models.PROTECT)
    created_at = models.DateTimeField("冲销时间", auto_now_add=True)

    class Meta:
        verbose_name = "收入冲销记录"
        verbose_name_plural = "收入冲销记录"
        constraints = [models.UniqueConstraint(fields=("recognition", "request_key"), name="erp_revenue_correction_key")]


class Budget(models.Model):
    project = models.ForeignKey(Project, on_delete=models.PROTECT, related_name="budgets")
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    note = models.CharField(max_length=255)
    frozen = models.BooleanField(default=False)
    frozen_at = models.DateTimeField("冻结时间", null=True, blank=True)
    adjusts = models.ForeignKey("self", verbose_name="调整基线", on_delete=models.PROTECT, null=True, blank=True)
    revises = models.ForeignKey("self", verbose_name="修订版本", on_delete=models.PROTECT, null=True, blank=True,
                                related_name="revisions")
    returned_reason = models.CharField("预算退回原因", max_length=255, blank=True)
    withdrawn = models.BooleanField("已撤回", default=False)
    withdrawn_at = models.DateTimeField("撤回时间", null=True, blank=True)
    withdrawn_by = models.ForeignKey(User, verbose_name="撤回人", null=True, blank=True,
                                     on_delete=models.PROTECT, related_name="withdrawn_budgets")
    withdraw_reason = models.CharField("撤回原因", max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "预算版本"


class BudgetLine(models.Model):
    budget = models.ForeignKey(Budget, verbose_name="预算版本", on_delete=models.CASCADE, related_name="lines")
    month = models.DateField("预算月份")
    software_revenue = models.DecimalField("软件收入", max_digits=14, decimal_places=2, default=0)
    hardware_revenue = models.DecimalField("硬件收入", max_digits=14, decimal_places=2, default=0)
    labor_cost = models.DecimalField("人力成本", max_digits=14, decimal_places=2, default=0)
    procurement_cost = models.DecimalField("采购成本", max_digits=14, decimal_places=2, default=0)
    note = models.CharField("说明", max_length=255, blank=True)
    other_cost = models.DecimalField("其他成本", max_digits=14, decimal_places=2, default=0)
    unclassified_cost = models.DecimalField("待分类/未分摊预算", max_digits=14, decimal_places=2, default=0)
    updated_by = models.ForeignKey(User, verbose_name="最后保存人", on_delete=models.PROTECT,
                                   null=True, blank=True, related_name="updated_budget_lines")
    updated_at = models.DateTimeField("更新时间", auto_now=True)

    class Meta:
        verbose_name = "月度预算明细"
        verbose_name_plural = "月度预算明细"
        ordering = ("month", "pk")
        constraints = [models.UniqueConstraint(fields=("budget", "month"), name="erp_budget_line_month")]

    def __str__(self):
        return f"{self.budget_id} {self.month:%Y-%m}"


class Review(models.TextChoices):
    PENDING = "pending", "待审核"
    APPROVED = "approved", "通过"
    RETURNED = "returned", "退回"


class Entry(models.Model):
    project = models.ForeignKey(Project, on_delete=models.PROTECT, related_name="entries")
    author = models.ForeignKey(User, on_delete=models.PROTECT, related_name="erp_entries")
    department_at_occurrence = models.ForeignKey(Department, verbose_name="发生日主部门", on_delete=models.PROTECT,
                                                 null=True, blank=True, related_name="entries")
    department_snapshot = models.CharField("发生日部门快照", max_length=120, blank=True)
    ownership_confirmed = models.BooleanField("发生日归属已确认", default=True)
    day = models.DateField()
    stage = models.CharField(max_length=80)
    task = models.CharField(max_length=120)
    description = models.CharField(max_length=300)
    minutes = models.PositiveIntegerField(default=0)
    imported_hours = models.DecimalField("历史原始小时", max_digits=5, decimal_places=2, null=True, blank=True)
    expense = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    expense_category = models.CharField("费用类别", max_length=80, blank=True)
    resource_note = models.CharField(max_length=255, blank=True)
    project_review = models.CharField(max_length=12, choices=Review.choices, default=Review.PENDING)
    resource_review = models.CharField(max_length=12, choices=Review.choices, default=Review.PENDING)
    posted = models.BooleanField(default=False)
    withdrawn = models.BooleanField("已撤回", default=False)
    withdrawn_at = models.DateTimeField("撤回时间", null=True, blank=True)
    withdrawn_by = models.ForeignKey(User, verbose_name="撤回人", null=True, blank=True,
                                     on_delete=models.PROTECT, related_name="withdrawn_entries")
    withdraw_reason = models.CharField("撤回原因", max_length=255, blank=True)

    class Meta:
        verbose_name = "工时及费用填报"


class Allocation(models.Model):
    HOURS = "hours"
    HEADCOUNT = "headcount"
    BUDGET = "budget"
    CUSTOM = "custom"
    DEPARTMENT = "department"
    METHODS = ((HOURS, "已入账工时"), (HEADCOUNT, "项目人数"), (BUDGET, "冻结预算"),
               (CUSTOM, "自定义比例"), (DEPARTMENT, "部门成本"))
    reference = models.CharField(max_length=64, unique=True)
    department = models.CharField(max_length=80)
    department_ref = models.ForeignKey(Department, verbose_name="受益部门", on_delete=models.PROTECT,
                                       null=True, blank=True, related_name="allocations")
    start = models.DateField()
    end = models.DateField()
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    status = models.CharField(max_length=12, default="pending")
    method = models.CharField("分摊规则", max_length=16, choices=METHODS, default=HOURS)
    weights = models.JSONField("自定义权重", default=dict, blank=True)
    beneficiary_ids = models.JSONField("指定受益项目", default=list, blank=True)
    rule_version = models.ForeignKey("FinancialVersion", verbose_name="配置规则版本", null=True, blank=True,
                                     on_delete=models.PROTECT, related_name="allocation_batches")
    company = models.ForeignKey(Company, verbose_name="所属公司", on_delete=models.PROTECT,
                                null=True, blank=True, related_name="allocations")
    created_by = models.ForeignKey(User, verbose_name="创建人", on_delete=models.PROTECT,
                                   null=True, blank=True, related_name="created_allocations")

    class Meta:
        verbose_name = "间接成本分摊"


class AllocationRule(models.Model):
    department = models.ForeignKey(Department, verbose_name="成本池部门", on_delete=models.PROTECT)
    code = models.CharField("规则编号", max_length=32)
    name = models.CharField("规则名称", max_length=120)
    method = models.CharField("分摊方法", max_length=16, choices=Allocation.METHODS)
    weights = models.JSONField("自定义权重", default=dict, blank=True)
    beneficiary_ids = models.JSONField("指定受益项目", default=list, blank=True)
    starts_on = models.DateField("生效日期", null=True, blank=True)
    ends_on = models.DateField("失效日期", null=True, blank=True)
    active = models.BooleanField("启用", default=True)

    class Meta:
        verbose_name = "成本分摊规则"
        verbose_name_plural = "成本分摊规则"
        constraints = [models.UniqueConstraint(fields=("department", "code"), name="erp_allocation_rule_code")]


class Cost(models.Model):
    project = models.ForeignKey(Project, on_delete=models.PROTECT, related_name="costs")
    kind = models.CharField(max_length=12, choices=[
        ("labor", "直接人工"), ("expense", "直接费用"), ("allocated", "间接分摊"),
    ])
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    entry = models.ForeignKey(Entry, on_delete=models.PROTECT, null=True, blank=True)
    allocation = models.ForeignKey(Allocation, on_delete=models.PROTECT, null=True, blank=True)
    person = models.ForeignKey(User, verbose_name="成本员工", on_delete=models.PROTECT,
                               null=True, blank=True, related_name="erp_costs")
    department = models.ForeignKey(Department, verbose_name="发生日部门", on_delete=models.PROTECT,
                                   null=True, blank=True, related_name="costs")
    company = models.ForeignKey(Company, verbose_name="入账公司", on_delete=models.PROTECT, null=True, blank=True)
    posted_at = models.DateTimeField("入账时间", auto_now_add=True, null=True, blank=True)
    occurred_on = models.DateField("发生日期", null=True, blank=True)
    source_version = models.ForeignKey("FinancialVersion", verbose_name="来源版本", on_delete=models.PROTECT,
                                       null=True, blank=True, related_name="costs")

    class Meta:
        verbose_name = "成本明细"


class FinalAccount(models.Model):
    project = models.OneToOneField(Project, on_delete=models.PROTECT, related_name="final_account")
    budget = models.ForeignKey(Budget, on_delete=models.PROTECT)
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    confirmed_at = models.DateTimeField(auto_now_add=True)
    locked = models.BooleanField("已锁定", default=True)

    class Meta:
        verbose_name = "项目决算"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError("已最终确认的决算不可修改。")
        if not self.locked:
            raise ValueError("最终决算必须在创建时锁定。")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("已最终确认的决算不可删除。")


class FinalAccountDraft(models.Model):
    project = models.OneToOneField(Project, verbose_name="项目", on_delete=models.PROTECT,
                                   related_name="final_account_draft")
    budget = models.ForeignKey(Budget, verbose_name="决算预算版本", on_delete=models.PROTECT)
    amount = models.DecimalField("预填写决算成本", max_digits=18, decimal_places=2)
    note = models.CharField("预填写说明", max_length=255, blank=True)
    created_by = models.ForeignKey(User, verbose_name="创建人", on_delete=models.PROTECT,
                                   related_name="created_final_drafts")
    updated_by = models.ForeignKey(User, verbose_name="最后保存人", on_delete=models.PROTECT,
                                   related_name="updated_final_drafts")
    created_at = models.DateTimeField("创建时间", auto_now_add=True)
    updated_at = models.DateTimeField("更新时间", auto_now=True)
    withdrawn = models.BooleanField("已撤回", default=False)
    withdrawn_at = models.DateTimeField("撤回时间", null=True, blank=True)
    withdrawn_by = models.ForeignKey(User, verbose_name="撤回人", null=True, blank=True,
                                     on_delete=models.PROTECT, related_name="withdrawn_final_drafts")
    withdraw_reason = models.CharField("撤回原因", max_length=255, blank=True)

    class Meta:
        verbose_name = "项目决算预填写"
        verbose_name_plural = "项目决算预填写"


class ActionLog(AppendOnlyRecord):
    actor = models.ForeignKey(User, on_delete=models.PROTECT)
    action = models.CharField(max_length=40)
    target = models.CharField(max_length=80)
    details = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "操作日志"


class CompletionForecast(AppendOnlyRecord):
    REVIEW_DRAFT = "draft"
    REVIEW_APPROVED = "approved"
    REVIEW_RETURNED = "returned"
    REVIEW_CHOICES = (
        (REVIEW_DRAFT, "待财务复核"),
        (REVIEW_APPROVED, "已复核"),
        (REVIEW_RETURNED, "已退回"),
    )
    project = models.ForeignKey(Project, on_delete=models.PROTECT, related_name="completion_forecasts")
    company = models.ForeignKey(Company, on_delete=models.PROTECT)
    department = models.ForeignKey(Department, on_delete=models.PROTECT)
    cutoff = models.DateField("预测截止日")
    version = models.PositiveIntegerField("项目预测版本")
    actual_amount = models.DecimalField("累计已入账实际成本", max_digits=18, decimal_places=2)
    remaining_amount = models.DecimalField("剩余工作估算", max_digits=18, decimal_places=2)
    estimates = models.JSONField("剩余工作估算明细", encoder=DjangoJSONEncoder)
    actual_sources = models.JSONField("已入账成本依据", encoder=DjangoJSONEncoder)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="completion_forecasts")
    actor_name = models.CharField("录入人快照", max_length=150)
    created_at = models.DateTimeField("记录时间", auto_now_add=True)
    request_id = models.UUIDField()
    request_digest = models.CharField(max_length=64)
    review_status = models.CharField("复核状态", max_length=12, choices=REVIEW_CHOICES, default=REVIEW_APPROVED)

    class Meta:
        verbose_name = "预计完工成本快照"
        constraints = [
            models.UniqueConstraint(fields=("project", "version"), name="erp_forecast_project_version"),
            models.UniqueConstraint(fields=("project", "request_id"), name="erp_forecast_project_request"),
        ]
        indexes = [models.Index(fields=("project", "-cutoff", "-version"), name="erp_forecast_project_cutoff")]


class ForecastReview(AppendOnlyRecord):
    DECISIONS = (("approved", "复核通过并锁定"), ("returned", "退回修改"))
    snapshot = models.OneToOneField(CompletionForecast, verbose_name="预测版本", on_delete=models.PROTECT,
                                    related_name="review")
    decision = models.CharField("复核结果", max_length=12, choices=DECISIONS)
    note = models.CharField("复核说明", max_length=300, blank=True)
    reviewer = models.ForeignKey(User, verbose_name="复核人", on_delete=models.PROTECT,
                                 related_name="erp_forecast_reviews")
    actor_name = models.CharField("复核人快照", max_length=150)
    created_at = models.DateTimeField("复核时间", auto_now_add=True)

    class Meta:
        verbose_name = "预计完工成本复核"
        verbose_name_plural = "预计完工成本复核"


class ForecastVarianceNote(models.Model):
    snapshot = models.ForeignKey(CompletionForecast, verbose_name="预测版本", on_delete=models.PROTECT,
                                 related_name="variance_notes")
    month = models.DateField("预计月份")
    kind = models.CharField("成本类别", max_length=12)
    reason = models.CharField("偏差原因", max_length=500)
    updated_by = models.ForeignKey(User, verbose_name="更新人", on_delete=models.PROTECT,
                                   related_name="updated_forecast_variance_notes")
    updated_at = models.DateTimeField("更新时间", auto_now=True)

    class Meta:
        verbose_name = "预测偏差原因"
        verbose_name_plural = "预测偏差原因"
        constraints = [models.UniqueConstraint(fields=("snapshot", "month", "kind"),
                                               name="erp_forecast_variance_note")]


class FinancialVersion(AppendOnlyRecord):
    kind = models.CharField("来源类型", max_length=16)
    source_id = models.PositiveBigIntegerField("来源记录编号")
    number = models.PositiveIntegerField("版本序号")
    project_id = models.PositiveBigIntegerField("项目编号", null=True, db_index=True)
    action = models.CharField("变更类型", max_length=20)
    actor = models.JSONField("操作人快照", null=True)
    payload = models.JSONField("版本快照", encoder=DjangoJSONEncoder)
    created_at = models.DateTimeField("记录时间", auto_now_add=True)

    class Meta:
        verbose_name = "财务归集版本"
        verbose_name_plural = "财务归集版本"
        constraints = [models.UniqueConstraint(fields=("kind", "source_id", "number"),
                                               name="erp_unique_financial_version")]


class BusinessNumberSequence(models.Model):
    prefix = models.CharField(max_length=8, primary_key=True)
    next_value = models.PositiveBigIntegerField()
    started = models.BooleanField(default=False)


class BusinessNumberReservation(models.Model):
    prefix = models.CharField(max_length=8)
    value = models.PositiveBigIntegerField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=('prefix', 'value'), name='erp_business_number_reserved')]


class BusinessSubmission(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    scope = models.CharField(max_length=96)
    key = models.UUIDField()
    fingerprint = models.CharField(max_length=64)
    response = models.JSONField(default=dict)
    status = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=('user', 'scope', 'key'), name='erp_business_submission_key')]


class BusinessDeletion(AppendOnlyRecord):
    """Audit trail for a draft withdrawal, not a physical row removal."""

    ENTITY = (
        ('company', '公司'), ('department', '部门'), ('position', '岗位'),
        ('cost-center', '成本中心'), ('expense-category', '费用类别'),
        ('project', '项目'), ('assignment', '项目任职'), ('stage', '项目阶段'),
        ('task', '项目任务'), ('allocation-rule', '分摊规则'), ('rate', '员工费率'),
        ('budget', '预算版本'), ('entry', '工时费用'), ('allocation', '分摊批次'),
        ('evidence', '收入凭据'), ('final-draft', '决算预填写'), ('milestone', '里程碑'),
        ('monthly-plan', '月度成本计划'), ('staff', '人员档案'), ('appointment', '员工任职'),
        ('department-scope', '部门授权'), ('management-scope', '管理范围'),
    )
    entity = models.CharField("对象类型", max_length=24, choices=ENTITY)
    object_id = models.PositiveBigIntegerField("对象编号")
    label = models.CharField("对象标识", max_length=120)
    reason = models.CharField("撤回原因", max_length=255)
    snapshot = models.JSONField("删除前快照", default=dict)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField("记录时间", auto_now_add=True)

    class Meta:
        verbose_name = "草稿撤回审计"
        verbose_name_plural = "草稿撤回审计"
        indexes = [models.Index(fields=("entity", "object_id"), name="erp_deletion_target")]


class RevenueEvidenceWithdrawal(AppendOnlyRecord):
    """Soft-withdraw an immutable revenue evidence row without deleting it."""

    evidence = models.OneToOneField(
        RevenueEvidence, verbose_name="收入凭据", on_delete=models.PROTECT,
        related_name="withdrawal",
    )
    reason = models.CharField("撤回原因", max_length=255)
    actor = models.ForeignKey(User, verbose_name="撤回人", on_delete=models.PROTECT)
    created_at = models.DateTimeField("撤回时间", auto_now_add=True)

    class Meta:
        verbose_name = "收入凭据撤回"
        verbose_name_plural = "收入凭据撤回"


class UsageGuideResult(models.Model):
    class Outcome(models.TextChoices):
        COMPLETED = "completed", "已完成"
        SKIPPED = "skipped", "已跳过"

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="usage_guide_result")
    outcome = models.CharField(max_length=9, choices=Outcome.choices)
    recorded_at = models.DateTimeField(auto_now_add=True)


class MarginAlertReview(AppendOnlyRecord):
    FEEDBACK = "feedback"
    CONFIRMED = "confirmed"
    KINDS = ((FEEDBACK, "项目负责人反馈"), (CONFIRMED, "管理层确认已沟通"))
    project = models.ForeignKey(Project, verbose_name="项目", on_delete=models.PROTECT,
                                related_name="margin_alert_reviews")
    month = models.DateField("异常月份")
    kind = models.CharField("记录类型", max_length=12, choices=KINDS)
    threshold_percent = models.PositiveSmallIntegerField("预警比例（%）")
    budget_margin_percent = models.DecimalField("预算毛利率（%）", max_digits=7, decimal_places=2,
                                                null=True, blank=True)
    actual_margin_percent = models.DecimalField("实际毛利率（%）", max_digits=7, decimal_places=2,
                                                null=True, blank=True)
    basis = models.JSONField("判定依据快照", encoder=DjangoJSONEncoder)
    note = models.CharField("说明", max_length=500, blank=True)
    actor = models.ForeignKey(User, verbose_name="操作人", on_delete=models.PROTECT,
                              related_name="margin_alert_reviews")
    actor_name = models.CharField("操作人快照", max_length=150)
    created_at = models.DateTimeField("记录时间", auto_now_add=True)

    class Meta:
        verbose_name = "毛利异常反馈与确认"
        verbose_name_plural = "毛利异常反馈与确认"
        ordering = ("-created_at", "-pk")
        indexes = [models.Index(fields=("project", "month", "kind"), name="erp_margin_review_lookup")]
