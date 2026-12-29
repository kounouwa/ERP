from django.db import migrations


def install_guards(apps, schema_editor):
    if schema_editor.connection.vendor != "sqlite":
        return
    for model_name, prefix, message in (
        ("CompletionForecast", "erp_forecast_no_", "Completion forecast is read-only"),
        ("ForecastReview", "erp_forecast_review_no_", "Forecast review is read-only"),
    ):
        table = schema_editor.quote_name(apps.get_model("operations", model_name)._meta.db_table)
        for event in ("update", "delete"):
            trigger = schema_editor.quote_name(f"{prefix}{event}")
            schema_editor.execute(f"DROP TRIGGER IF EXISTS {trigger}")
            schema_editor.execute(
                f"CREATE TRIGGER {trigger} BEFORE {event.upper()} ON {table} "
                f"BEGIN SELECT RAISE(ABORT, '{message}'); END"
            )


def remove_guards(apps, schema_editor):
    if schema_editor.connection.vendor == "sqlite":
        for event in ("update", "delete"):
            for prefix in ("erp_forecast_no_", "erp_forecast_review_no_"):
                schema_editor.execute(f"DROP TRIGGER IF EXISTS {prefix}{event}")


class Migration(migrations.Migration):
    dependencies = [("operations", "0029_completionforecast_review_status_forecastreview")]

    operations = [migrations.RunPython(install_guards, remove_guards, atomic=False)]
