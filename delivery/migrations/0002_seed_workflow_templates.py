from django.db import migrations


TEMPLATES = [
    {
        "kind": "requirement",
        "name": "需求澄清与迭代交付",
        "description": "从需求录入、接收、澄清、整合到排期、开发、验收和上线的标准需求流程。",
        "stages": [
            ("需求录入", "登记需求来源、背景和目标，形成可追踪的需求条目。", False),
            ("需求接收", "确认需求归属、对接人和处理时限，完成接收登记。", False),
            ("需求澄清", "与提出方澄清目标、范围、价值和优先级，补充背景与验收标准。", True),
            ("需求整合", "整合重复或相关需求，确定所属系统、项目和关联关系。", True),
            ("需求排期", "确认负责人、目标迭代和计划交付时间。", False),
            ("需求开发", "按已确认范围完成设计、开发和内部自测。", True),
            ("需求验收", "由提出方或验收人依据验收标准确认结果。", True),
            ("需求上线", "完成发布、上线验证和结果通知。", False),
        ],
    },
    {
        "kind": "project",
        "name": "研发项目交付流程",
        "description": "面向研发项目的九节点交付流程，覆盖立项、范围、方案、计划、开发测试、交接、上线和复盘。",
        "stages": [
            ("项目立项与启动", "判断项目是否值得投入，确认目标、范围与资源，组建项目团队。", True),
            ("需求澄清与范围基线", "澄清业务需求和范围边界，形成经确认的范围基线。", True),
            ("方案设计、评审与决策", "完成方案设计、评审并记录关键技术与业务决策。", True),
            ("计划、资源与风险基线", "明确里程碑、资源计划、依赖和主要风险应对。", True),
            ("开发与测试", "按迭代推进开发、集成测试并跟踪缺陷闭环。", True),
            ("项目运营交接", "完成运营交接人确认、交付文档与支持安排。", True),
            ("上线发布", "执行上线检查、发布和回退预案，确认上线结果。", True),
            ("验收确认", "组织业务验收，记录验收结论和遗留事项。", True),
            ("项目复盘与归档", "总结目标达成、经验教训并完成资料归档。", True),
        ],
    },
    {
        "kind": "topic",
        "name": "专题调研与方案闭环",
        "description": "针对跨项目或关键技术专题，从调研、方案评审到开发测试的轻量流程。",
        "stages": [
            ("需求调研", "确认是否需要调研，明确调研目标、范围和竞品/技术依据。", True),
            ("方案设计与评审", "形成候选方案、取舍依据、评审意见和推荐结论。", True),
            ("开发与测试", "将确认的方案拆解为可交付故事或任务并完成验证。", True),
        ],
    },
    {
        "kind": "story",
        "name": "故事开发与验收流程",
        "description": "从故事写卡、迭代计划会、开发、测试、验收到发布的七节点故事流程。",
        "stages": [
            ("故事写卡", "补充用户故事、业务价值、验收标准和估算信息。", True),
            ("迭代计划会", "确认所属迭代、研发人员、测试人员、工作量与排期。", True),
            ("开发中", "完成设计、编码、自测并关联提交或产出。", True),
            ("测试中", "执行测试、记录缺陷并完成回归。", True),
            ("验收中", "由需求提出方或业务代表依据验收标准确认。", True),
            ("待发布", "确认目标版本、发布窗口和上线依赖。", True),
            ("已完成", "确认发布结果并关闭故事。", True),
        ],
    },
]


def seed(apps, schema_editor):
    Template = apps.get_model("delivery", "WorkflowTemplate")
    Stage = apps.get_model("delivery", "WorkflowStageTemplate")
    using = schema_editor.connection.alias
    for row in TEMPLATES:
        template, created = Template.objects.using(using).get_or_create(
            kind=row["kind"], name=row["name"], version=1,
            defaults={"description": row["description"], "status": "published", "is_default": True})
        if created:
            for index, (name, description, required) in enumerate(row["stages"], 1):
                Stage.objects.using(using).create(template=template, position=index, name=name,
                                                   description=description, require_output=required)


def unseed(apps, schema_editor):
    Template = apps.get_model("delivery", "WorkflowTemplate")
    using = schema_editor.connection.alias
    for row in TEMPLATES:
        Template.objects.using(using).filter(kind=row["kind"], name=row["name"], version=1).delete()


class Migration(migrations.Migration):
    dependencies = [("delivery", "0001_initial")]
    # Reversing to a historical schema removes the delivery tables; no data
    # cleanup is needed first. Keeping the reverse as a no-op also lets existing
    # pilot-upgrade tests migrate backwards from the latest migration graph.
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
