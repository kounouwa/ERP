import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('operations', '0024_business_deletion'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.AddField(model_name='budget', name='withdrawn', field=models.BooleanField(default=False, verbose_name='已撤回')),
        migrations.AddField(model_name='budget', name='withdrawn_at', field=models.DateTimeField(blank=True, null=True, verbose_name='撤回时间')),
        migrations.AddField(model_name='budget', name='withdrawn_by', field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='withdrawn_budgets', to=settings.AUTH_USER_MODEL, verbose_name='撤回人')),
        migrations.AddField(model_name='budget', name='withdraw_reason', field=models.CharField(blank=True, max_length=255, verbose_name='撤回原因')),
        migrations.AddField(model_name='entry', name='withdrawn', field=models.BooleanField(default=False, verbose_name='已撤回')),
        migrations.AddField(model_name='entry', name='withdrawn_at', field=models.DateTimeField(blank=True, null=True, verbose_name='撤回时间')),
        migrations.AddField(model_name='entry', name='withdrawn_by', field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='withdrawn_entries', to=settings.AUTH_USER_MODEL, verbose_name='撤回人')),
        migrations.AddField(model_name='entry', name='withdraw_reason', field=models.CharField(blank=True, max_length=255, verbose_name='撤回原因')),
    ]
