from django.conf import settings
from django.db import models

User = settings.AUTH_USER_MODEL


class Role(models.TextChoices):
    LEAD = "lead", "项目负责人"
    MEMBER = "member", "项目成员"
    FINANCE = "finance", "财务人员"
    RESOURCE = "resource", "部门/资源负责人"
    MANAGEMENT = "management", "管理层"


class StaffProfile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="erp_profile")
    role = models.CharField(max_length=16, choices=Role.choices)
    department = models.CharField(max_length=80, blank=True)

    def __str__(self):
        return str(self.user)


class Project(models.Model):
    code = models.CharField(max_length=32, unique=True)
    name = models.CharField(max_length=120)
    department = models.CharField(max_length=80)
    lead = models.ForeignKey(User, on_delete=models.PROTECT, related_name="erp_led_projects")
    alternate = models.ForeignKey(User, on_delete=models.PROTECT, null=True, blank=True,
                                  related_name="erp_review_projects")
    members = models.ManyToManyField(User, blank=True, related_name="erp_projects")

    def __str__(self):
        return f"{self.code} {self.name}"


class Budget(models.Model):
    project = models.ForeignKey(Project, on_delete=models.PROTECT, related_name="budgets")
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    note = models.CharField(max_length=255)
    frozen = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)


class Review(models.TextChoices):
    PENDING = "pending", "待审核"
    APPROVED = "approved", "通过"
    RETURNED = "returned", "退回"


class Entry(models.Model):
    project = models.ForeignKey(Project, on_delete=models.PROTECT, related_name="entries")
    author = models.ForeignKey(User, on_delete=models.PROTECT, related_name="erp_entries")
    day = models.DateField()
    stage = models.CharField(max_length=40)
    task = models.CharField(max_length=120)
    description = models.CharField(max_length=255)
    minutes = models.PositiveIntegerField(default=0)
    expense = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    resource_note = models.CharField(max_length=255, blank=True)
    project_review = models.CharField(max_length=12, choices=Review.choices, default=Review.PENDING)
    resource_review = models.CharField(max_length=12, choices=Review.choices, default=Review.PENDING)
    posted = models.BooleanField(default=False)


class Allocation(models.Model):
    reference = models.CharField(max_length=64, unique=True)
    department = models.CharField(max_length=80)
    start = models.DateField()
    end = models.DateField()
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    status = models.CharField(max_length=12, default="pending")


class Cost(models.Model):
    project = models.ForeignKey(Project, on_delete=models.PROTECT, related_name="costs")
    kind = models.CharField(max_length=12, choices=[
        ("labor", "直接人工"), ("expense", "直接费用"), ("allocated", "间接分摊"),
    ])
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    entry = models.ForeignKey(Entry, on_delete=models.PROTECT, null=True, blank=True)
    allocation = models.ForeignKey(Allocation, on_delete=models.PROTECT, null=True, blank=True)


class FinalAccount(models.Model):
    project = models.OneToOneField(Project, on_delete=models.PROTECT, related_name="final_account")
    budget = models.ForeignKey(Budget, on_delete=models.PROTECT)
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    confirmed_at = models.DateTimeField(auto_now_add=True)


class ActionLog(models.Model):
    actor = models.ForeignKey(User, on_delete=models.PROTECT)
    action = models.CharField(max_length=40)
    target = models.CharField(max_length=80)
    details = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
