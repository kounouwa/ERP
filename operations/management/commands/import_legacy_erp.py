import sqlite3
from contextlib import closing
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from operations.models import (
    ActionLog, Budget, Cost, Department, EmployeeAppointment, Entry, FinancialVersion,
    Project, ProjectAssignment, ProjectStage, ProjectTask, Role, StaffProfile,
)
from operations.versions import project_data, record, track_cost


SOURCE = "flask_mvp"
LEGACY_DEPARTMENT = "待确认归属"


class DryRunComplete(Exception):
    pass


class Command(BaseCommand):
    help = "Incrementally import an existing Flask ERP SQLite database into the Django finance app."

    def add_arguments(self, parser):
        parser.add_argument("--source", required=True, help="Path to the existing Flask SQLite database")
        parser.add_argument("--dry-run", action="store_true", help="Validate the import and roll it back")

    def handle(self, *args, **options):
        source = Path(options["source"]).expanduser().resolve()
        if not source.is_file():
            raise CommandError(f"Source database does not exist: {source}")
        imported = {"users": 0, "projects": 0, "tasks": 0, "entries": 0, "costs": 0, "logs": 0}
        try:
            with closing(self.source_connection(source)) as connection:
                connection.execute("BEGIN")
                tables = {row[0] for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'")}
                required = {"user", "project", "task", "rate", "week", "time_entry", "approval_event"}
                if not required.issubset(tables):
                    missing = ", ".join(sorted(required - tables))
                    raise CommandError(f"The source is not a supported Flask ERP database. Missing tables: {missing}")
                with transaction.atomic():
                    self.import_rows(connection, imported)
                    if options["dry_run"]:
                        raise DryRunComplete
        except DryRunComplete:
            self.stdout.write(self.style.WARNING("Dry run validated and rolled back all Django changes."))
        self.stdout.write("Imported or matched " + ", ".join(f"{count} {name}" for name, count in imported.items()))
        self.stdout.write("Legacy company, department, role dates, and unmatched rate ownership remain marked for review.")

    @staticmethod
    def source_connection(path):
        uri = f"{path.as_uri()}?mode=ro"
        connection = sqlite3.connect(uri, uri=True)
        connection.row_factory = sqlite3.Row
        return connection

    def import_rows(self, connection, imported):
        legacy_department = self.legacy_department()
        source_users = list(connection.execute("SELECT id, name FROM user ORDER BY id"))
        project_rows = list(connection.execute("SELECT id, code, name, manager_id, backup_id, budget FROM project ORDER BY id"))
        manager_ids = {row["manager_id"] for row in project_rows} | {row["backup_id"] for row in project_rows}
        users = self.import_users(source_users, manager_ids, legacy_department, imported)
        projects = self.import_projects(project_rows, users, legacy_department, imported)
        tasks = self.import_tasks(connection, projects, imported)
        self.import_appointments(users, legacy_department)
        self.import_budgets(project_rows, projects, imported)
        self.import_rate_reference(connection, users, imported)
        self.import_weeks(connection, users, projects, tasks, imported)
        self.import_approval_events(connection, users, imported)

    def legacy_department(self):
        department = Department.objects.filter(company__isnull=True, code="LEGACY-FLASK").first()
        if department:
            return department
        return Department.objects.create(company=None, parent=None, code="LEGACY-FLASK", name=LEGACY_DEPARTMENT,
                                         legacy=True, active=False)

    def import_users(self, source_users, manager_ids, department, imported):
        user_model = get_user_model()
        result = {}
        for source in source_users:
            external_id = str(source["id"])
            role = (Role.LEAD if external_id in manager_ids else Role.FINANCE if external_id == "finance"
                    else Role.RESOURCE if external_id == "department" else Role.MEMBER)
            profile = StaffProfile.objects.filter(external_source=SOURCE, external_id=external_id).select_related("user").first()
            if profile:
                account = profile.user
            else:
                account = user_model.objects.filter(username=external_id).first()
                if account:
                    raise CommandError(f"Account {external_id} already exists without a matching legacy import marker.")
                account = user_model(username=external_id, first_name=str(source["name"] or external_id)[:150])
                account.set_unusable_password()
                account.save()
                StaffProfile.objects.create(
                    user=account, role=role, department=LEGACY_DEPARTMENT, home_department=department,
                    company=None, active=True, external_source=SOURCE, external_id=external_id,
                )
                imported["users"] += 1
            result[external_id] = account
        return result

    def import_projects(self, rows, users, department, imported):
        result = {}
        for source in rows:
            project_id = source["id"]
            lead = users.get(str(source["manager_id"]))
            alternate = users.get(str(source["backup_id"]))
            if not lead or not alternate:
                raise CommandError(f"Project {source['code']} references an unknown manager or alternate.")
            project = Project.objects.filter(pk=project_id).first()
            if project is None:
                code_match = Project.objects.filter(code=source["code"]).first()
                if code_match:
                    raise CommandError(f"Project code {source['code']} already has a different ID.")
                project = Project(
                    pk=project_id, code=source["code"], name=source["name"],
                    department=LEGACY_DEPARTMENT, company=None, owner_department=department,
                    ownership_confirmed=False, lead=lead, alternate=alternate,
                    phase="", archived=False,
                )
                project.save(force_insert=True)
                imported["projects"] += 1
            elif not FinancialVersion.objects.filter(kind="project", source_id=project.pk,
                    action="legacy_baseline", payload__source=SOURCE).exists():
                raise CommandError(f"Project ID {project_id} already belongs to another project.")
            result[project_id] = project
            self.ensure_assignment(project, lead, ProjectAssignment.LEAD)
            self.ensure_assignment(project, alternate, ProjectAssignment.DELEGATE)
            if not FinancialVersion.objects.filter(kind="project", source_id=project.pk,
                                                   action="legacy_baseline").exists():
                snapshot = project_data(project)
                snapshot.update(legacy=True, source=SOURCE, project_id=project.pk,
                                owner_department_confirmed=False)
                record("project", project, "legacy_baseline", None, snapshot, project.pk)
        return result

    @staticmethod
    def ensure_assignment(project, user, role):
        ProjectAssignment.objects.get_or_create(
            project=project, user=user, role=role, starts_on=date(1970, 1, 1),
            defaults={"legacy": True},
        )

    def import_tasks(self, connection, projects, imported):
        result = {}
        rows = connection.execute("SELECT id, project_id, phase, name FROM task ORDER BY id")
        for source in rows:
            project = projects.get(source["project_id"])
            if not project:
                raise CommandError(f"Task {source['id']} references a missing project.")
            stage, _ = ProjectStage.objects.get_or_create(
                project=project, name=source["phase"], defaults={"company": None, "active": True},
            )
            task = ProjectTask.objects.filter(pk=source["id"]).first()
            if task:
                if task.project_id != project.pk or task.stage_id != stage.pk or task.name != source["name"]:
                    raise CommandError(f"Task ID {source['id']} already belongs to another task.")
            else:
                task = ProjectTask(pk=source["id"], project=project, stage=stage, name=source["name"], active=True)
                task.save(force_insert=True)
                imported["tasks"] += 1
            result[task.pk] = task
        return result

    def import_appointments(self, users, department):
        for account in users.values():
            if not EmployeeAppointment.objects.filter(user=account).exists():
                EmployeeAppointment.objects.create(user=account, company=None, department=department,
                    starts_on=date(1970, 1, 1), is_primary=True, legacy=True)

    def import_budgets(self, rows, projects, imported):
        for source in rows:
            project = projects[source["id"]]
            note = f"Legacy baseline from {SOURCE} project {project.pk}"
            budget = Budget.objects.filter(project=project, note=note).first()
            if budget:
                continue
            try:
                amount = Decimal(str(source["budget"]))
            except (InvalidOperation, TypeError, ValueError):
                raise CommandError(f"Project {project.code} has an invalid legacy budget.") from None
            if not amount.is_finite() or amount < 0:
                raise CommandError(f"Project {project.code} has an invalid legacy budget.")
            budget = Budget.objects.create(project=project, amount=amount, note=note, frozen=False)
            FinancialVersion.objects.create(kind="budget", source_id=budget.pk, number=1,
                project_id=project.pk, action="legacy_baseline", actor=None,
                payload={"project": project_data(project), "amount": str(amount), "note": note,
                         "frozen": False, "legacy": True, "source_project_id": project.pk})

    def import_rate_reference(self, connection, users, imported):
        rows = connection.execute("SELECT version, starts, ends, hourly FROM rate ORDER BY starts, version")
        actor = users.get("finance") or next(iter(users.values()), None)
        if not actor and connection.execute("SELECT COUNT(*) FROM rate").fetchone()[0]:
            raise CommandError("Legacy rates exist but no account can own their migration audit records.")
        for row in rows:
            target = f"legacy-rate:{row['version']}"
            if ActionLog.objects.filter(action="legacy_import", target=target).exists():
                continue
            details = {"reference": row["version"], "starts": row["starts"], "ends": row["ends"],
                       "hourly": str(row["hourly"]), "reason": "Source rate is global and has no employee owner."}
            ActionLog.objects.create(actor=actor, action="legacy_import", target=target, details=details)
            imported["logs"] += 1

    def import_weeks(self, connection, users, projects, tasks, imported):
        weeks = {row["id"]: row for row in connection.execute("SELECT * FROM week ORDER BY id")}
        for week in weeks.values():
            owner = users.get(str(week["owner_id"]))
            administrator = users.get(str(week["admin_id"]))
            if not owner or not administrator:
                raise CommandError(f"Week {week['id']} references an unknown user.")
            self.import_log_once(owner, "legacy-week", week["id"], {
                "owner": owner.username, "monday": week["monday"], "admin": administrator.username,
                "overtime_reason": week["overtime_reason"], "overtime_status": week["overtime_status"],
                "admin_status": week["admin_status"], "revision": week["revision"], "legacy": True,
            }, imported)

        entries = connection.execute("SELECT * FROM time_entry ORDER BY id")
        for source in entries:
            week = weeks.get(source["week_id"])
            owner = users.get(str(week["owner_id"])) if week else None
            task = tasks.get(source["task_id"]) if source["task_id"] is not None else None
            if not week or not owner:
                raise CommandError(f"Entry {source['id']} references a missing week or owner.")
            if task is None:
                self.import_log_once(owner, "legacy-entry", source["id"], {
                    "week_id": week["id"], "day": source["work_date"], "hours": str(source["hours"]),
                    "note": source["note"], "project_status": source["project_status"], "posted_cost": source["cost"],
                    "resource_status": week["admin_status"], "legacy": True,
                    "reason": "The source entry has no project task.",
                }, imported)
                continue
            project = projects[task.project_id]
            try:
                day = date.fromisoformat(source["work_date"])
                hours = Decimal(str(source["hours"]))
                minutes = int((hours * 60).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
            except (InvalidOperation, TypeError, ValueError):
                raise CommandError(f"Entry {source['id']} has an invalid date or hour value.") from None
            project_review = source["project_status"] if source["project_status"] in ("pending", "approved", "returned") else "pending"
            resource_review = week["admin_status"] if week["admin_status"] in ("pending", "approved", "returned") else "pending"
            entry = Entry.objects.filter(pk=source["id"]).first()
            if entry:
                imported_version = FinancialVersion.objects.filter(kind="entry", source_id=entry.pk,
                    action="legacy_baseline", payload__source=SOURCE).exists()
                if not imported_version or entry.project_id != project.pk or entry.author_id != owner.pk:
                    raise CommandError(f"Entry ID {source['id']} already belongs to another record.")
                entry_version = FinancialVersion.objects.filter(kind="entry", source_id=entry.pk,
                    action="legacy_baseline").order_by("pk").first()
            else:
                entry = Entry(pk=source["id"], project=project, author=owner, day=day, stage=task.stage.name,
                    task=task.name, description=source["note"], minutes=minutes, imported_hours=hours, expense=0,
                    department_snapshot=LEGACY_DEPARTMENT, department_at_occurrence=None,
                    ownership_confirmed=False,
                    project_review=project_review, resource_review=resource_review,
                    resource_note="", posted=source["cost"] is not None)
                entry.save(force_insert=True)
                imported["entries"] += 1
                project.members.add(owner)
                self.ensure_assignment(project, owner, ProjectAssignment.MEMBER)
                payload = {"project": project_data(project), "author": {"id": owner.pk,
                    "account": owner.username, "name": owner.first_name, "department": LEGACY_DEPARTMENT},
                    "day": day.isoformat(), "stage": task.stage.name, "task": task.name,
                    "description": source["note"], "minutes": minutes, "imported_hours": str(hours), "expense": "0.00",
                    "resource_note": "", "project_review": project_review,
                    "resource_review": resource_review, "posted": entry.posted, "legacy": True,
                    "source": SOURCE, "source_entry_id": source["id"], "source_week_id": week["id"],
                    "rate_version": source["rate_version"], "overtime_status": week["overtime_status"]}
                entry_version = FinancialVersion.objects.create(kind="entry", source_id=entry.pk, number=1,
                    project_id=project.pk, action="legacy_baseline", actor=None, payload=payload)
            if source["cost"] is not None:
                amount = Decimal(str(source["cost"]))
                cost = Cost.objects.filter(entry=entry, kind="labor").first()
                if cost and cost.amount != amount:
                    raise CommandError(f"Entry {source['id']} has a different imported cost amount.")
                if not cost:
                    cost = Cost.objects.create(project=project, entry=entry, kind="labor", amount=amount,
                        person=owner, department=None, occurred_on=day, source_version=entry_version)
                    track_cost(cost, None, entry_version, legacy=True, rate_reference=source["rate_version"])
                    imported["costs"] += 1
            self.import_log_once(owner, "legacy-entry-state", source["id"], {
                "week_id": week["id"], "project_review": project_review,
                "resource_review": resource_review, "return_reason": source["return_reason"],
                "legacy": True,
            }, imported)

    def import_approval_events(self, connection, users, imported):
        for source in connection.execute("SELECT * FROM approval_event ORDER BY id"):
            actor = users.get(str(source["actor_id"]))
            if not actor:
                raise CommandError(f"Approval event {source['id']} references an unknown actor.")
            self.import_log_once(actor, "legacy-approval", source["id"], {
                "week_id": source["week_id"], "entry_id": source["entry_id"],
                "action": source["action"], "details": source["details"], "at": source["at"], "legacy": True,
            }, imported)

    @staticmethod
    def import_log_once(actor, prefix, source_id, details, imported):
        target = f"{prefix}:{source_id}"
        if ActionLog.objects.filter(action="legacy_import", target=target).exists():
            return
        ActionLog.objects.create(actor=actor, action="legacy_import", target=target, details=details)
        imported["logs"] += 1
