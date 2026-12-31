from django.conf import settings
from django.db import models


class Priority(models.TextChoices):
    LOW = "low", "低"
    MEDIUM = "medium", "中"
    HIGH = "high", "高"
    URGENT = "urgent", "紧急"


class FlowStatus(models.TextChoices):
    DRAFT = "draft", "草稿"
    IN_PROGRESS = "in_progress", "进行中"
    BLOCKED = "blocked", "受阻"
    COMPLETED = "completed", "已完成"
    CLOSED = "closed", "已关闭"


class TargetType(models.TextChoices):
    REQUIREMENT = "requirement", "需求"
    TOPIC = "topic", "专题"
    STORY = "story", "故事"
    PROJECT = "project", "项目"


class WorkflowTemplate(models.Model):
    """A versioned delivery process used by requirements, topics, stories and projects."""

    class Kind(models.TextChoices):
        REQUIREMENT = "requirement", "需求"
        PROJECT = "project", "项目"
        TOPIC = "topic", "专题"
        STORY = "story", "故事"

    class Status(models.TextChoices):
        DRAFT = "draft", "草稿"
        PUBLISHED = "published", "已发布"
        ARCHIVED = "archived", "已归档"

    kind = models.CharField("适用类型", max_length=16, choices=Kind.choices)
    name = models.CharField("模板名称", max_length=80)
    description = models.TextField("说明", blank=True, max_length=1000)
    version = models.PositiveIntegerField("版本", default=1)
    status = models.CharField("状态", max_length=16, choices=Status.choices, default=Status.DRAFT)
    is_default = models.BooleanField("默认模板", default=False)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="delivery_templates", verbose_name="创建人")
    created_at = models.DateTimeField("创建时间", auto_now_add=True)
    updated_at = models.DateTimeField("更新时间", auto_now=True)

    class Meta:
        verbose_name = "流程模板"
        verbose_name_plural = "流程模板"
        ordering = ("kind", "-is_default", "-version", "id")
        constraints = [
            models.UniqueConstraint(fields=("kind", "name", "version"), name="delivery_workflow_template_version"),
        ]

    def save(self, *args, **kwargs):
        if self.is_default:
            WorkflowTemplate.objects.filter(kind=self.kind, is_default=True).exclude(pk=self.pk).update(is_default=False)
        return super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.name} v{self.version}"


class WorkflowStageTemplate(models.Model):
    template = models.ForeignKey(WorkflowTemplate, verbose_name="流程模板", on_delete=models.CASCADE, related_name="stages")
    position = models.PositiveSmallIntegerField("顺序", default=1)
    name = models.CharField("节点名称", max_length=80)
    description = models.CharField("节点说明", max_length=300, blank=True)
    require_output = models.BooleanField("需填写节点说明/成果", default=False)

    class Meta:
        verbose_name = "流程节点模板"
        verbose_name_plural = "流程节点模板"
        ordering = ("position", "pk")
        constraints = [
            models.UniqueConstraint(fields=("template", "position"), name="delivery_stage_template_position"),
        ]

    def __str__(self):
        return f"{self.template.name} / {self.name}"


class WorkSystem(models.Model):
    name = models.CharField("系统名称", max_length=120, unique=True)
    description = models.TextField("系统说明", blank=True, max_length=1000)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                              related_name="delivery_systems", verbose_name="系统负责人")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="delivery_systems_created", verbose_name="创建人")
    created_at = models.DateTimeField("创建时间", auto_now_add=True)
    updated_at = models.DateTimeField("更新时间", auto_now=True)

    class Meta:
        verbose_name = "业务系统"
        verbose_name_plural = "业务系统"
        ordering = ("name", "id")

    def __str__(self):
        return self.name


class SystemVersion(models.Model):
    class Status(models.TextChoices):
        PLANNED = "planned", "计划中"
        DEVELOPING = "developing", "开发中"
        RELEASED = "released", "已发布"
        ARCHIVED = "archived", "已归档"

    system = models.ForeignKey(WorkSystem, verbose_name="所属系统", on_delete=models.CASCADE, related_name="versions")
    name = models.CharField("版本号", max_length=64)
    status = models.CharField("状态", max_length=16, choices=Status.choices, default=Status.PLANNED)
    release_date = models.DateField("发布日期", null=True, blank=True)
    change_log = models.TextField("版本变更说明", blank=True, max_length=4000)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="delivery_versions_created", verbose_name="创建人")
    created_at = models.DateTimeField("创建时间", auto_now_add=True)
    updated_at = models.DateTimeField("更新时间", auto_now=True)

    class Meta:
        verbose_name = "系统版本"
        verbose_name_plural = "系统版本"
        ordering = ("system_id", "-release_date", "-id")
        constraints = [
            models.UniqueConstraint(fields=("system", "name"), name="delivery_system_version_name"),
        ]

    def __str__(self):
        return f"{self.system.name} {self.name}"


class DeliveryItem(models.Model):
    """Shared fields for the three tracked delivery item types."""

    title = models.CharField("标题", max_length=200)
    description = models.TextField("描述", blank=True, max_length=4000)
    status = models.CharField("状态", max_length=16, choices=FlowStatus.choices, default=FlowStatus.IN_PROGRESS)
    priority = models.CharField("优先级", max_length=12, choices=Priority.choices, default=Priority.MEDIUM)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                              related_name="+", verbose_name="负责人")
    template = models.ForeignKey(WorkflowTemplate, verbose_name="流程模板", on_delete=models.PROTECT, related_name="+")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+", verbose_name="创建人")
    created_at = models.DateTimeField("创建时间", auto_now_add=True)
    updated_at = models.DateTimeField("更新时间", auto_now=True)

    class Meta:
        abstract = True
        ordering = ("-updated_at", "-id")


class Iteration(models.Model):
    class Status(models.TextChoices):
        PLANNED = "planned", "计划中"
        ACTIVE = "active", "进行中"
        COMPLETED = "completed", "已完成"
        CANCELLED = "cancelled", "已取消"

    name = models.CharField("迭代名称", max_length=160)
    goal = models.TextField("迭代目标", blank=True, max_length=2000)
    status = models.CharField("状态", max_length=16, choices=Status.choices, default=Status.PLANNED)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                              related_name="delivery_iterations", verbose_name="迭代负责人")
    project = models.ForeignKey("operations.Project", null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="delivery_iterations", verbose_name="所属项目")
    system = models.ForeignKey(WorkSystem, null=True, blank=True, on_delete=models.SET_NULL,
                               related_name="iterations", verbose_name="所属系统")
    version = models.ForeignKey(SystemVersion, null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="iterations", verbose_name="目标版本")
    start_date = models.DateField("开始日期", null=True, blank=True)
    end_date = models.DateField("结束日期", null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="delivery_iterations_created", verbose_name="创建人")
    created_at = models.DateTimeField("创建时间", auto_now_add=True)
    updated_at = models.DateTimeField("更新时间", auto_now=True)

    class Meta:
        verbose_name = "迭代计划"
        verbose_name_plural = "迭代计划"
        ordering = ("-start_date", "-id")

    def __str__(self):
        return self.name


class Requirement(DeliveryItem):
    system = models.ForeignKey(WorkSystem, null=True, blank=True, on_delete=models.SET_NULL,
                               related_name="requirements", verbose_name="所属系统")
    project = models.ForeignKey("operations.Project", null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="delivery_requirements", verbose_name="关联项目")
    background = models.TextField("背景与目标", blank=True, max_length=4000)
    acceptance = models.TextField("验收标准", blank=True, max_length=4000)

    class Meta(DeliveryItem.Meta):
        verbose_name = "需求"
        verbose_name_plural = "需求"

    def __str__(self):
        return self.title


class Topic(DeliveryItem):
    project = models.ForeignKey("operations.Project", null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="delivery_topics", verbose_name="关联项目")
    system = models.ForeignKey(WorkSystem, null=True, blank=True, on_delete=models.SET_NULL,
                               related_name="topics", verbose_name="所属系统")
    research_goal = models.TextField("调研目标", blank=True, max_length=4000)
    findings = models.TextField("调研结论", blank=True, max_length=4000)
    decision = models.TextField("决策或下一步", blank=True, max_length=4000)

    class Meta(DeliveryItem.Meta):
        verbose_name = "专题"
        verbose_name_plural = "专题"

    def __str__(self):
        return self.title


class Story(DeliveryItem):
    project = models.ForeignKey("operations.Project", null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="delivery_stories", verbose_name="关联项目")
    topic = models.ForeignKey(Topic, null=True, blank=True, on_delete=models.SET_NULL,
                              related_name="stories", verbose_name="所属专题")
    requirement = models.ForeignKey(Requirement, null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="stories", verbose_name="来源需求")
    iteration = models.ForeignKey(Iteration, null=True, blank=True, on_delete=models.SET_NULL,
                                  related_name="stories", verbose_name="所属迭代")
    system = models.ForeignKey(WorkSystem, null=True, blank=True, on_delete=models.SET_NULL,
                               related_name="stories", verbose_name="所属系统")
    acceptance = models.TextField("验收标准", blank=True, max_length=4000)

    class Meta(DeliveryItem.Meta):
        verbose_name = "故事"
        verbose_name_plural = "故事"

    def __str__(self):
        return self.title


class ProjectProfile(models.Model):
    """Portfolio fields for an existing ERP project; no financial fields are duplicated."""

    class Grade(models.TextChoices):
        A = "A", "A · 关键项目"
        B = "B", "B · 重要项目"
        C = "C", "C · 常规项目"

    class Health(models.TextChoices):
        UNKNOWN = "unknown", "未评估"
        GREEN = "green", "健康"
        AMBER = "amber", "关注"
        RED = "red", "风险"

    class DeliveryStatus(models.TextChoices):
        NOT_STARTED = "not_started", "未开始"
        IN_PROGRESS = "in_progress", "进行中"
        PAUSED = "paused", "已暂停"
        COMPLETED = "completed", "已完成"

    project = models.OneToOneField("operations.Project", verbose_name="ERP 项目", on_delete=models.CASCADE,
                                   primary_key=True, related_name="delivery_profile")
    template = models.ForeignKey(WorkflowTemplate, verbose_name="交付流程模板", on_delete=models.PROTECT,
                                 related_name="project_profiles")
    business_line = models.CharField("业务线", max_length=120, blank=True)
    grade = models.CharField("项目等级", max_length=1, choices=Grade.choices, default=Grade.C)
    priority = models.CharField("优先级", max_length=12, choices=Priority.choices, default=Priority.MEDIUM)
    health = models.CharField("交付健康", max_length=8, choices=Health.choices, default=Health.UNKNOWN)
    delivery_status = models.CharField("交付状态", max_length=16, choices=DeliveryStatus.choices,
                                       default=DeliveryStatus.NOT_STARTED)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="delivery_profiles_created", verbose_name="创建人")
    created_at = models.DateTimeField("创建时间", auto_now_add=True)
    updated_at = models.DateTimeField("更新时间", auto_now=True)

    class Meta:
        verbose_name = "项目交付档案"
        verbose_name_plural = "项目交付档案"

    def __str__(self):
        return str(self.project)


class FlowNode(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "待开始"
        IN_PROGRESS = "in_progress", "进行中"
        COMPLETED = "completed", "已完成"
        RETURNED = "returned", "已退回"

    target_type = models.CharField("对象类型", max_length=16, choices=TargetType.choices)
    target_id = models.PositiveBigIntegerField("对象编号")
    template_stage = models.ForeignKey(WorkflowStageTemplate, verbose_name="节点模板", on_delete=models.PROTECT,
                                       related_name="instances")
    position = models.PositiveSmallIntegerField("顺序")
    name = models.CharField("节点名称", max_length=80)
    description = models.CharField("节点说明", max_length=300, blank=True)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                              related_name="delivery_nodes", verbose_name="节点负责人")
    start_date = models.DateField("开始日期", null=True, blank=True)
    end_date = models.DateField("截止日期", null=True, blank=True)
    status = models.CharField("节点状态", max_length=16, choices=Status.choices, default=Status.PENDING)
    completed_at = models.DateTimeField("完成时间", null=True, blank=True)
    completed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name="delivery_nodes_completed", verbose_name="完成人")
    notes = models.TextField("节点说明/成果", blank=True, max_length=4000)
    deliverable = models.CharField("产出链接", max_length=500, blank=True)
    created_at = models.DateTimeField("创建时间", auto_now_add=True)
    updated_at = models.DateTimeField("更新时间", auto_now=True)

    class Meta:
        verbose_name = "流程节点"
        verbose_name_plural = "流程节点"
        ordering = ("position", "pk")
        constraints = [
            models.UniqueConstraint(fields=("target_type", "target_id", "position"), name="delivery_flow_target_position"),
        ]
        indexes = [models.Index(fields=("target_type", "target_id"), name="delivery_flow_target_idx")]

    def __str__(self):
        return f"{self.target_type}:{self.target_id} / {self.name}"


class DeliveryTask(models.Model):
    class Status(models.TextChoices):
        TODO = "todo", "待办"
        IN_PROGRESS = "in_progress", "进行中"
        DONE = "done", "已完成"
        BLOCKED = "blocked", "受阻"

    class Target(models.TextChoices):
        REQUIREMENT = "requirement", "需求"
        TOPIC = "topic", "专题"
        STORY = "story", "故事"
        ITERATION = "iteration", "迭代"
        PROJECT = "project", "项目"
        GENERAL = "general", "独立任务"

    title = models.CharField("任务名称", max_length=200)
    description = models.TextField("任务说明", blank=True, max_length=3000)
    status = models.CharField("状态", max_length=16, choices=Status.choices, default=Status.TODO)
    priority = models.CharField("优先级", max_length=12, choices=Priority.choices, default=Priority.MEDIUM)
    target_type = models.CharField("关联对象类型", max_length=16, choices=Target.choices, default=Target.GENERAL)
    target_id = models.PositiveBigIntegerField("关联对象编号", null=True, blank=True)
    node = models.ForeignKey(FlowNode, null=True, blank=True, on_delete=models.SET_NULL, related_name="tasks",
                             verbose_name="所属流程节点")
    iteration = models.ForeignKey(Iteration, null=True, blank=True, on_delete=models.SET_NULL, related_name="tasks",
                                  verbose_name="所属迭代")
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                              related_name="delivery_tasks", verbose_name="任务负责人")
    due_date = models.DateField("截止日期", null=True, blank=True)
    completed_at = models.DateTimeField("完成时间", null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="delivery_tasks_created", verbose_name="创建人")
    created_at = models.DateTimeField("创建时间", auto_now_add=True)
    updated_at = models.DateTimeField("更新时间", auto_now=True)

    class Meta:
        verbose_name = "交付任务"
        verbose_name_plural = "交付任务"
        ordering = ("status", "due_date", "-id")

    def __str__(self):
        return self.title


class Comment(models.Model):
    target_type = models.CharField("对象类型", max_length=16, choices=DeliveryTask.Target.choices)
    target_id = models.PositiveBigIntegerField("对象编号")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="delivery_comments",
                               verbose_name="评论人")
    body = models.TextField("评论内容", max_length=3000)
    created_at = models.DateTimeField("评论时间", auto_now_add=True)

    class Meta:
        verbose_name = "协作评论"
        verbose_name_plural = "协作评论"
        ordering = ("created_at", "id")
        indexes = [models.Index(fields=("target_type", "target_id"), name="delivery_comment_target_idx")]

    def __str__(self):
        return f"{self.author} · {self.body[:30]}"


class Notification(models.Model):
    class Kind(models.TextChoices):
        COMMENT = "comment", "评论"
        STAGE = "stage", "流程"
        TASK = "task", "任务"
        ITERATION = "iteration", "迭代"
        SYSTEM = "system", "系统"

    recipient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                  related_name="delivery_notifications", verbose_name="接收人")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                              related_name="delivery_notifications_sent", verbose_name="触发人")
    kind = models.CharField("类型", max_length=16, choices=Kind.choices, default=Kind.SYSTEM)
    message = models.CharField("通知内容", max_length=300)
    link = models.CharField("跳转链接", max_length=255, blank=True)
    read_at = models.DateTimeField("已读时间", null=True, blank=True)
    created_at = models.DateTimeField("创建时间", auto_now_add=True)

    class Meta:
        verbose_name = "通知"
        verbose_name_plural = "通知"
        ordering = ("-created_at", "-id")
        indexes = [models.Index(fields=("recipient", "read_at"), name="delivery_notification_inbox")]

    def __str__(self):
        return self.message


class ActivityLog(models.Model):
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                              related_name="delivery_activities", verbose_name="操作人")
    action = models.CharField("动作", max_length=40)
    target_type = models.CharField("对象类型", max_length=16, blank=True)
    target_id = models.PositiveBigIntegerField("对象编号", null=True, blank=True)
    summary = models.CharField("摘要", max_length=300)
    detail = models.JSONField("详情", default=dict, blank=True)
    created_at = models.DateTimeField("时间", auto_now_add=True)

    class Meta:
        verbose_name = "研发操作日志"
        verbose_name_plural = "研发操作日志"
        ordering = ("-created_at", "-id")
        indexes = [models.Index(fields=("target_type", "target_id"), name="delivery_activity_target_idx")]

    def __str__(self):
        return self.summary
