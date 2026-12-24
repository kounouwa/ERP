import hashlib
import os
import subprocess
import sys
from contextlib import redirect_stdout
from datetime import date
from decimal import Decimal
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from django.core.management import call_command
from django.contrib.auth import get_user_model
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.db.models import Sum
from django.test import Client, SimpleTestCase


class PilotMigrationTest(SimpleTestCase):
    def test_pilot_upgrade_keeps_costs_versions_and_pending_work(self):
        # The pilot migrations contain SQLite append-only triggers. Run the upgrade
        # in its own database so neither the source nor Django's test DB is reset.
        with TemporaryDirectory(prefix="erp-pilot-migration-") as directory:
            env = {**os.environ, "ERP_DJANGO_DB": "sqlite", "ERP_SQLITE_PATH": str(Path(directory) / "pilot.sqlite3")}
            result = subprocess.run([
                sys.executable, "manage.py", "shell", "-c",
                "from operations.test_migrations import verify_pilot_upgrade; verify_pilot_upgrade()",
            ], cwd=Path(__file__).resolve().parents[1], env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_flask_import_is_read_only_and_repeatable(self):
        from importlib.util import find_spec

        if find_spec("flask_sqlalchemy") is None:
            self.skipTest("Install requirements.txt to verify the optional Flask import.")
        with TemporaryDirectory(prefix="erp-flask-import-") as directory:
            env = {**os.environ, "PYTHONIOENCODING": "utf-8", "ERP_DJANGO_DB": "sqlite",
                   "ERP_SQLITE_PATH": str(Path(directory) / "target.sqlite3"),
                   "ERP_IMPORT_TEST_SOURCE": str(Path(directory) / "旧项目 #1.sqlite3")}
            result = subprocess.run([
                sys.executable, "manage.py", "shell", "-c",
                "from operations.test_migrations import verify_flask_import; verify_flask_import()",
            ], cwd=Path(__file__).resolve().parents[1], env=env, capture_output=True, text=True, timeout=60,
                encoding="utf-8", errors="replace")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


def financial_state(apps):
    return {
        "costs": list(apps.get_model("operations", "Cost").objects.order_by("pk").values_list(
            "id", "project_id", "kind", "amount", "entry_id", "allocation_id")),
        "project_totals": list(apps.get_model("operations", "Cost").objects.order_by().values("project_id")
                               .annotate(amount=Sum("amount")).order_by("project_id")),
        "versions": list(apps.get_model("operations", "FinancialVersion").objects.order_by("pk").values()),
        "budgets": list(apps.get_model("operations", "Budget").objects.order_by("pk").values_list(
            "id", "project_id", "amount", "frozen")),
        "finals": list(apps.get_model("operations", "FinalAccount").objects.order_by("pk").values_list(
            "id", "project_id", "budget_id", "amount")),
        "entries": list(apps.get_model("operations", "Entry").objects.order_by("pk").values_list(
            "id", "author_id", "project_id", "project_review", "resource_review", "posted")),
    }


def verify_pilot_upgrade():
    executor = MigrationExecutor(connection)
    pilot = [("operations", "0004_financial_version_baseline"), ("auth", "0012_alter_user_first_name_max_length")]
    executor.migrate(pilot)
    apps = executor.loader.project_state(pilot).apps
    users = apps.get_model("auth", "User").objects
    lead = users.create(username="pilot-lead")
    member = users.create(username="pilot-member")
    finance = users.create(username="pilot-finance")
    apps.get_model("operations", "StaffProfile").objects.create(user=member, role="member", department="原交付部")
    projects = apps.get_model("operations", "Project").objects
    closed = projects.create(id=41, code="PILOT-C", name="旧决算", department="原项目部", lead=lead)
    open_project = projects.create(id=73, code="PILOT-P", name="旧待审", department="原项目部", lead=lead)
    open_project.members.add(member)
    budgets = apps.get_model("operations", "Budget").objects
    frozen = budgets.create(id=61, project=closed, amount=Decimal("250.00"), note="首版", frozen=True)
    budgets.create(id=62, project=open_project, amount=Decimal("500.00"), note="调整", frozen=False)
    entries = apps.get_model("operations", "Entry").objects
    day = date(2026, 6, 18)
    posted = entries.create(id=81, project=closed, author=member, day=day, stage="开发", task="测试",
                            description="已入账", minutes=60, project_review="approved", resource_review="approved", posted=True)
    pending = entries.create(id=96, project=open_project, author=member, day=day, stage="实施", task="测试",
                             description="待部门审批", minutes=60, project_review="approved", resource_review="pending")
    allocations = apps.get_model("operations", "Allocation").objects
    pool = allocations.create(id=5, reference="PILOT-A", department="原项目部", start=day, end=day,
                              amount=Decimal("7.14"), status="posted")
    costs = apps.get_model("operations", "Cost").objects
    costs.create(id=1, project=closed, entry=posted, kind="labor", amount=Decimal("120.05"))
    costs.create(id=2, project=closed, entry=posted, kind="expense", amount=Decimal("10.00"))
    costs.create(id=3, project=closed, allocation=pool, kind="allocated", amount=Decimal("7.14"))
    apps.get_model("operations", "FinalAccount").objects.create(id=17, project=closed, budget=frozen,
                                                               amount=Decimal("137.19"))
    apps.get_model("operations", "ActionLog").objects.create(actor=finance, action="post", target="entry:81")
    versions = apps.get_model("operations", "FinancialVersion").objects
    versions.create(id=1, kind="entry", source_id=posted.pk, project_id=closed.pk, number=1,
                    action="post", payload={"department": "原交付部", "posted": True})
    versions.create(id=2, kind="entry", source_id=pending.pk, project_id=open_project.pk, number=1,
                    action="review", payload={"author": {"id": member.pk, "department": "原交付部"}})
    versions.create(id=3, kind="final", source_id=17, project_id=closed.pk, number=1, action="close",
                    payload={"amount": "137.19", "budget_id": frozen.pk})
    expected = financial_state(apps)

    executor = MigrationExecutor(connection)
    latest = executor.loader.graph.leaf_nodes()
    executor.migrate(latest)
    migrated = executor.loader.project_state(latest).apps
    assert financial_state(migrated) == expected
    assert migrated.get_model("operations", "FinalAccount").objects.get(pk=17).locked
    assert migrated.get_model("operations", "Project").objects.get(pk=73).owner_department.legacy
    assert migrated.get_model("operations", "ProjectAssignment").objects.get(project_id=73, role="member").legacy
    assert migrated.get_model("operations", "StaffProfile").objects.get(user_id=member.pk).employee_code == "EMP-0001"
    assert migrated.get_model("operations", "Allocation").objects.get(pk=5).reference == "PILOT-A"
    sequences = dict(migrated.get_model("operations", "NumberSequence").objects.values_list("key", "value"))
    assert sequences["staff"] == 1 and sequences["allocation"] == 0
    entry = migrated.get_model("operations", "Entry").objects.get(pk=96)
    assert entry.department_snapshot == "原交付部" and not entry.ownership_confirmed

    # Exercise a real 0012 database with the current endpoint code. The existing
    # import and financial views must remain usable while forecasts return a
    # controlled release prerequisite instead of touching the missing table.
    user = get_user_model().objects.create_superuser(username="forecast-compat-admin", password="unused")
    executor = MigrationExecutor(connection)
    executor.migrate([("operations", "0012_preserve_imported_hours")])
    client = Client(HTTP_HOST="localhost")
    client.force_login(user)
    response = client.get("/api/erp/forecasts/")
    assert response.status_code == 503, response.content
    assert response.json() == {
        "error": "预计完工成本数据库结构尚未就绪，请联系管理员完成已批准的数据库升级。",
        "code": "forecast_storage_unavailable",
    }
    assert client.get("/api/erp/reports/project/").status_code == 200
    executor = MigrationExecutor(connection)
    executor.migrate(executor.loader.graph.leaf_nodes())


def verify_flask_import():
    from operations.models import ActionLog, Cost, Entry, FinancialVersion, Project, StaffProfile
    from src.erp import create_app, db
    from src.erp.models import ApprovalEvent, Task, TimeEntry, Week
    from src.erp.seed import seed_demo

    source = Path(os.environ["ERP_IMPORT_TEST_SOURCE"])
    app = create_app({"SQLALCHEMY_DATABASE_URI": f"sqlite:///{source.as_posix()}"})
    with app.app_context(), redirect_stdout(StringIO()):
        db.create_all()
        seed_demo()
        task = db.session.get(Task, 1)
        week = Week(id=21, owner_id="member", admin_id="department", monday=date(2026, 6, 15), admin_status="approved")
        entry = TimeEntry(id=41, week=week, task=task, work_date=date(2026, 6, 15), hours=Decimal("1.27"),
                          note="旧投" * 150, project_status="approved", reviewer_id="manager-a",
                          cost=Decimal("127.00"), rate_version="DEMO-2026-1")
        pending = TimeEntry(id=42, week=week, task=task, work_date=date(2026, 6, 16), hours=Decimal("0.01"),
                            note="待项目审核", project_status="pending", reviewer_id="manager-a")
        db.session.add_all([entry, pending])
        db.session.flush()
        db.session.add(ApprovalEvent(week_id=week.id, entry_id=entry.id, actor_id="manager-a",
                                     action="approved", details="通过"))
        db.session.commit()
        db.engine.dispose()
    original = hashlib.sha256(source.read_bytes()).digest()

    output = StringIO()
    call_command("migrate", verbosity=0, stdout=output)
    call_command("import_legacy_erp", source=str(source), dry_run=True, stdout=output)
    assert not Project.objects.exists()
    call_command("import_legacy_erp", source=str(source), stdout=output)
    assert not Entry.objects.get(pk=41).ownership_confirmed
    assert Entry.objects.get(pk=42).project_review == "pending" and not Entry.objects.get(pk=42).posted
    assert Entry.objects.get(pk=41).imported_hours == Decimal("1.27")
    assert Cost.objects.get(entry_id=41).amount == Decimal("127.00")
    assert StaffProfile.objects.get(external_id="member").user.has_usable_password() is False
    assert ActionLog.objects.filter(target__startswith="legacy-approval:").exists()
    state = financial_state(MigrationExecutor(connection).loader.project_state().apps)
    call_command("import_legacy_erp", source=str(source), stdout=output)
    assert financial_state(MigrationExecutor(connection).loader.project_state().apps) == state
    assert hashlib.sha256(source.read_bytes()).digest() == original
    assert FinancialVersion.objects.get(kind="entry", source_id=41).payload["imported_hours"] == "1.27"
