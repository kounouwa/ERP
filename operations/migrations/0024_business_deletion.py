import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('operations', '0023_ascending_business_numbers'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.CreateModel(
            name='BusinessDeletion',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('entity', models.CharField(choices=[
                    ('company', '公司'), ('department', '部门'), ('position', '岗位'),
                    ('cost-center', '成本中心'), ('expense-category', '费用类别'),
                    ('project', '项目'), ('assignment', '项目任职'), ('stage', '项目阶段'),
                    ('task', '项目任务'), ('allocation-rule', '分摊规则'), ('rate', '员工费率'),
                    ('budget', '预算版本'), ('entry', '工时费用'), ('allocation', '分摊批次'),
                    ('evidence', '收入凭据'), ('final-draft', '决算预填写'), ('milestone', '里程碑'),
                    ('monthly-plan', '月度成本计划'),
                ], max_length=24, verbose_name='对象类型')),
                ('object_id', models.PositiveBigIntegerField(verbose_name='对象编号')),
                ('label', models.CharField(max_length=120, verbose_name='对象标识')),
                ('reason', models.CharField(max_length=255, verbose_name='撤回原因')),
                ('snapshot', models.JSONField(default=dict, verbose_name='删除前快照')),
                ('created_at', models.DateTimeField(auto_now_add=True, verbose_name='记录时间')),
                ('actor', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'verbose_name': '草稿撤回审计',
                'verbose_name_plural': '草稿撤回审计',
                'indexes': [models.Index(fields=['entity', 'object_id'], name='erp_deletion_target')],
            },
        ),
    ]
