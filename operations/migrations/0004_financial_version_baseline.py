from django.db import migrations


def baseline(apps, schema_editor):
    db = schema_editor.connection.alias
    versions = apps.get_model("operations", "FinancialVersion").objects.using(db)
    for kind, model, fields in (
        ("project", "Project", ("code", "name", "department", "lead_id", "alternate_id")),
        ("budget", "Budget", ("project_id", "amount", "note", "frozen", "created_at")),
        ("entry", "Entry", ("project_id", "day", "stage", "task", "description", "minutes", "expense",
                           "resource_note", "project_review", "resource_review", "posted")),
        ("allocation", "Allocation", ("reference", "department", "start", "end", "amount", "status")),
        ("cost", "Cost", ("project_id", "kind", "amount", "entry_id", "allocation_id")),
        ("final", "FinalAccount", ("project_id", "budget_id", "amount", "confirmed_at")),
    ):
        sources = apps.get_model("operations", model).objects.using(db)
        if kind == "entry":
            sources = sources.select_related("author__erp_profile")
        for item in sources.iterator(chunk_size=200):
            data = {key: getattr(item, key) for key in fields}
            if kind == "entry":
                profile = getattr(item.author, "erp_profile", None)
                data["author"] = {"id": item.author_id, "department": profile.department if profile else ""}
            if kind == "project":
                data["member_ids"] = list(item.members.using(db).values_list("pk", flat=True))
            data["legacy"] = True
            versions.get_or_create(kind=kind, source_id=item.pk, number=1, defaults={
                "project_id": item.pk if kind == "project" else data.get("project_id"),
                "action": "legacy_baseline", "payload": data,
            })


def protect(apps, schema_editor):
    vendor = schema_editor.connection.vendor
    if vendor != "sqlite":
        return
    table = schema_editor.quote_name(apps.get_model("operations", "FinancialVersion")._meta.db_table)
    for event in ("UPDATE", "DELETE"):
        name = schema_editor.quote_name(f"erp_financial_version_no_{event.lower()}")
        schema_editor.execute(f"CREATE TRIGGER {name} BEFORE {event} ON {table} "
                                  "BEGIN SELECT RAISE(ABORT, 'Financial version is read-only'); END")


class Migration(migrations.Migration):
    dependencies = [("operations", "0003_financial_version")]
    operations = [migrations.RunPython(baseline), migrations.RunPython(protect)]
