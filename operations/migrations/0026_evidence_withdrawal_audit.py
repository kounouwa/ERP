from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ('operations', '0025_withdrawable_drafts'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AlterField(
            model_name='businessdeletion',
            name='entity',
            field=models.CharField(
                choices=[
                    ('company', '公司'), ('department', '部门'), ('position', '岗位'),
                    ('cost-center', '成本中心'), ('expense-category', '费用类别'),
                    ('project', '项目'), ('assignment', '项目任职'), ('stage', '项目阶段'),
                    ('task', '项目任务'), ('allocation-rule', '分摊规则'), ('rate', '员工费率'),
                    ('budget', '预算版本'), ('entry', '工时费用'), ('allocation', '分摊批次'),
                    ('evidence', '收入凭据'), ('final-draft', '决算预填写'), ('milestone', '里程碑'),
                    ('monthly-plan', '月度成本计划'), ('staff', '人员档案'),
                    ('appointment', '员工任职'), ('department-scope', '部门授权'),
                    ('management-scope', '管理范围'),
                ],
                max_length=24,
                verbose_name='对象类型',
            ),
        ),
        migrations.CreateModel(
            name='RevenueEvidenceWithdrawal',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('reason', models.CharField(max_length=255, verbose_name='撤回原因')),
                ('created_at', models.DateTimeField(auto_now_add=True, verbose_name='撤回时间')),
                ('actor', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to=settings.AUTH_USER_MODEL, verbose_name='撤回人')),
                ('evidence', models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name='withdrawal', to='operations.revenueevidence', verbose_name='收入凭据')),
            ],
            options={
                'verbose_name': '收入凭据撤回',
                'verbose_name_plural': '收入凭据撤回',
            },
        ),
    ]
