import json

from django.core.management.base import BaseCommand, CommandError

from operations import remediation


class Command(BaseCommand):
    help = "只读检查疑似测试项目、无有效费率人员和主数据缺口；发现隔离问题时返回非零退出码。"

    def handle(self, *args, **options):
        projects = remediation.suspicious_test_projects()
        missing = remediation.missing_rates()
        report = {
            "suspiciousProjects": [{"id": item.pk, "code": item.code, "name": item.name} for item in projects],
            "missingRates": missing,
            "masterData": remediation.seed_master_data(None, apply=False),
        }
        self.stdout.write(json.dumps(report, ensure_ascii=False, indent=2, default=str))
        if projects:
            raise CommandError(f"发现 {len(projects)} 个未归档的疑似测试项目；请核对后运行 remediate_cost_data --apply。")
