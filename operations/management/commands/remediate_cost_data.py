import json

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from operations import remediation


class Command(BaseCommand):
    help = ("核验并修复费用类别、分摊规则、阶段任务、测试项目、缺失费率和冻结预算月度基线。"
            "默认只输出报告；传入 --apply 才会写入，并通过 --actor 记录操作人。")

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="实际写入修复结果；不传时只读预览")
        parser.add_argument("--actor", help="操作人登录名；实际写入时用于审计")
        parser.add_argument("--default-rate", help="为当前无有效费率人员补齐的小时费率；不传则只报告缺失")
        parser.add_argument("--no-monthly-baselines", action="store_true",
                            help="不生成冻结年度预算的月度明细（读取时仍会自动按比例对照）")
        parser.add_argument("--archive-projects", help="额外按项目编号（逗号分隔）归档空测试项目；仍会校验无冻结预算和已入账数据")

    def resolve_actor(self, username, apply):
        users = get_user_model().objects
        if username:
            actor = users.filter(username=username, is_active=True).first()
            if actor is None:
                raise CommandError("找不到启用的操作人账号。")
            return actor
        actor = (users.filter(is_active=True, is_superuser=True).order_by("pk").first()
                 or users.filter(is_active=True, erp_profile__role__in=("finance", "admin")).order_by("pk").first())
        if actor is None and apply:
            raise CommandError("实际执行需要 --actor 指定启用的管理员或财务账号。")
        return actor

    def handle(self, *args, **options):
        apply = options["apply"]
        actor = self.resolve_actor(options.get("actor"), apply)
        if options.get("default_rate") and not options.get("default_rate").strip():
            options["default_rate"] = None
        report = {}
        raw_ids = options.get("archive_projects") or ""
        try:
            project_ids = [int(value.strip()) for value in raw_ids.split(",") if value.strip()]
        except ValueError as exc:
            raise CommandError("--archive-projects 须为逗号分隔的正整数项目编号。") from exc
        try:
            with transaction.atomic():
                report["masterData"] = remediation.seed_master_data(actor, apply)
                report["testProjectCandidates"] = remediation.archive_test_projects(actor, apply, project_ids)
                report["missingRates"] = remediation.missing_rates()
                if options.get("default_rate"):
                    report["filledRates"] = remediation.fill_missing_rates(actor, options["default_rate"], apply)
                else:
                    report["filledRates"] = []
                if options["no_monthly_baselines"]:
                    report["monthlyBaselines"] = []
                else:
                    report["monthlyBaselines"] = remediation.materialize_annual_baselines(actor, apply)
        except ValueError as exc:
            raise CommandError(str(exc)) from exc
        report["applied"] = apply
        self.stdout.write(json.dumps(report, ensure_ascii=False, indent=2, default=str))
