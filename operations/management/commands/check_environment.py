import json

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from operations.models import Company, Project


class Command(BaseCommand):
    help = "只读检查当前环境是否仍混有演示数据，以及基础部署安全状态。"

    def add_arguments(self, parser):
        parser.add_argument("--strict", action="store_true", help="把警告也视为失败")

    def handle(self, *args, **options):
        environment = getattr(settings, "ERP_ENVIRONMENT", "production")
        vendor = connection.vendor
        demo_companies = list(Company.objects.filter(code="WD-DEMO").values("id", "code", "name"))
        demo_accounts = list(get_user_model().objects.filter(username__startswith="demo-")
                             .values_list("username", flat=True))
        demo_projects = Project.objects.filter(company__code="WD-DEMO").count() if demo_companies else 0
        issues = []
        warnings = []
        if environment == "production":
            if demo_companies:
                issues.append("生产环境仍包含演示公司 WD-DEMO，必须与真实生产数据隔离。")
            if demo_accounts:
                issues.append(f"生产环境存在 {len(demo_accounts)} 个 demo-* 演示账号，应停用或转入独立演示环境。")
            if settings.DEBUG:
                issues.append("生产环境 DEBUG=True。")
        elif environment == "demo":
            warnings.append("当前为演示环境；请勿录入真实业务、员工或财务数据。")
        else:
            warnings.append(f"当前环境标记为 {environment}，请确认其数据库与对外访问范围。")
        if vendor == "sqlite":
            warnings.append("当前使用 SQLite；生产多 worker 部署应完成 MySQL 切换与并发验收。")
        if not getattr(settings, "SESSION_COOKIE_SECURE", False):
            warnings.append("SESSION_COOKIE_SECURE 未开启；HTTP 阶段保持关闭，HTTPS 就绪后应启用。")
        if not getattr(settings, "CSRF_COOKIE_SECURE", False):
            warnings.append("CSRF_COOKIE_SECURE 未开启；HTTP 阶段保持关闭，HTTPS 就绪后应启用。")
        report = {
            "environment": environment,
            "databaseVendor": vendor,
            "debug": settings.DEBUG,
            "demoCompanies": demo_companies,
            "demoProjectCount": demo_projects,
            "demoAccountCount": len(demo_accounts),
            "issues": issues,
            "warnings": warnings,
        }
        self.stdout.write(json.dumps(report, ensure_ascii=False, indent=2, default=str))
        if issues or (options["strict"] and warnings):
            raise CommandError("环境隔离检查未通过：" + "；".join(issues or warnings))
