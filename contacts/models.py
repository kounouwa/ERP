from django.db import models


class ContactSubmission(models.Model):
    class Status(models.TextChoices):
        NEW = "new", "待处理"
        IN_PROGRESS = "in_progress", "处理中"
        RESOLVED = "resolved", "已处理"

    request_id = models.UUIDField("提交编号", unique=True, null=True, editable=False)
    name = models.CharField("联系人", max_length=80)
    email = models.EmailField("电子邮箱")
    phone = models.CharField("联系电话", max_length=32, blank=True)
    organization = models.CharField("单位或部门", max_length=120, blank=True)
    subject = models.CharField("主题", max_length=120)
    message = models.TextField("详细说明", max_length=3000)
    status = models.CharField("处理状态", max_length=16, choices=Status, default=Status.NEW, db_index=True)
    created_at = models.DateTimeField("提交时间", auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField("更新时间", auto_now=True)

    class Meta:
        db_table = "contact_submissions"
        ordering = ("-created_at", "-pk")
        verbose_name = "联系表单"
        verbose_name_plural = "联系表单"

    def __str__(self):
        return self.subject
