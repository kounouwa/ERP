from django.db import migrations, models


def mark_unresolved_entries(apps, schema_editor):
    entries = apps.get_model('operations', 'Entry').objects.using(schema_editor.connection.alias)
    entries.filter(department_at_occurrence__isnull=True, ownership_confirmed=True).update(ownership_confirmed=False)


class Migration(migrations.Migration):

    dependencies = [
        ('operations', '0011_finance_workflow_integrity'),
    ]

    operations = [
        migrations.AddField(
            model_name='entry',
            name='imported_hours',
            field=models.DecimalField(blank=True, decimal_places=2, max_digits=5, null=True, verbose_name='历史原始小时'),
        ),
        migrations.AlterField(
            model_name='entry',
            name='description',
            field=models.CharField(max_length=300),
        ),
        migrations.RunPython(mark_unresolved_entries, migrations.RunPython.noop),
    ]
