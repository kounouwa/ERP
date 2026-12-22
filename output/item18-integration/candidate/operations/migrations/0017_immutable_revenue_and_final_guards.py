from django.db import migrations


def install_guards(apps, schema_editor):
    connection = schema_editor.connection
    immutable = (
        apps.get_model("operations", "RevenueEvidence"),
        apps.get_model("operations", "RevenueRecognition"),
        apps.get_model("operations", "RevenueCorrection"),
        apps.get_model("operations", "FinalAccount"),
    )
    for model in immutable:
        table = schema_editor.quote_name(model._meta.db_table)
        for operation in ("update", "delete"):
            trigger = schema_editor.quote_name(f"erp_{model._meta.model_name}_no_{operation}")
            if connection.vendor == "sqlite":
                schema_editor.execute(
                    f"CREATE TRIGGER {trigger} BEFORE {operation.upper()} ON {table} "
                    "BEGIN SELECT RAISE(ABORT, 'Financial record is immutable'); END"
                )
            elif connection.vendor == "mysql":
                schema_editor.execute(
                    f"CREATE TRIGGER {trigger} BEFORE {operation.upper()} ON {table} "
                    "FOR EACH ROW SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Financial record is immutable'"
                )

    draft_table = schema_editor.quote_name(apps.get_model("operations", "FinalAccountDraft")._meta.db_table)
    final_table = schema_editor.quote_name(apps.get_model("operations", "FinalAccount")._meta.db_table)
    if connection.vendor == "sqlite":
        for operation in ("INSERT", "UPDATE", "DELETE"):
            trigger = schema_editor.quote_name(f"erp_finaldraft_lock_{operation.lower()}")
            project_column = "NEW.project_id" if operation == "INSERT" else "OLD.project_id"
            schema_editor.execute(
                f"CREATE TRIGGER {trigger} BEFORE {operation} ON {draft_table} "
                f"WHEN EXISTS (SELECT 1 FROM {final_table} WHERE project_id = {project_column}) "
                "BEGIN SELECT RAISE(ABORT, 'Final account draft is locked'); END"
            )
    elif connection.vendor == "mysql":
        for operation in ("INSERT", "UPDATE", "DELETE"):
            trigger = schema_editor.quote_name(f"erp_finaldraft_lock_{operation.lower()}")
            project_column = "NEW.project_id" if operation == "INSERT" else "OLD.project_id"
            schema_editor.execute(
                f"CREATE TRIGGER {trigger} BEFORE {operation} ON {draft_table} FOR EACH ROW "
                f"BEGIN IF EXISTS (SELECT 1 FROM {final_table} WHERE project_id = {project_column}) "
                "THEN SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Final account draft is locked'; END IF; END"
            )


def remove_guards(apps, schema_editor):
    connection = schema_editor.connection
    models = ("revenueevidence", "revenuerecognition", "revenuecorrection", "finalaccount")
    triggers = [f"erp_{model}_no_{operation}" for model in models for operation in ("update", "delete")]
    triggers += [f"erp_finaldraft_lock_{operation}" for operation in ("insert", "update", "delete")]
    for trigger in triggers:
        schema_editor.execute(f"DROP TRIGGER IF EXISTS {schema_editor.quote_name(trigger)}")


class Migration(migrations.Migration):
    dependencies = [("operations", "0016_projectmonthlyplan_active")]

    operations = [migrations.RunPython(install_guards, remove_guards, atomic=False)]
