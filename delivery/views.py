import json
from datetime import timedelta
from functools import wraps

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from operations.models import ActionLog, Project, ProjectMilestone
from operations.services import access_profile

from . import services
from .models import (
    ActivityLog, Comment, DeliveryTask, FlowNode, FlowStatus, Iteration, Notification, Priority,
    ProjectProfile, Requirement, Story, SystemVersion, Topic, WorkSystem, WorkflowStageTemplate,
    WorkflowTemplate,
)


def error(message, status=400, **extra):
    return JsonResponse({"error": message, **extra}, status=status)


def parse(request):
    if request.content_type != "application/json":
        raise ValidationError("请提交 JSON 格式的数据。")
    try:
        data = json.loads(request.body)
    except (ValueError, UnicodeError):
        raise ValidationError("请求数据格式不正确。")
    if not isinstance(data, dict):
        raise ValidationError("请提交 JSON 对象。")
    return data


def endpoint(*methods):
    def decorate(view):
        @never_cache
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            if request.method not in methods:
                return error("不支持的请求方式。", 405)
            if not request.user.is_authenticated:
                return error("请先登录。", 401)
            if not request.user.is_superuser:
                return error("研发管理仅超级管理员可用。", 403)
            profile = access_profile(request.user)
            if profile is None:
                return error("该账号未分配业务角色。", 403)
            try:
                return view(request, profile, *args, **kwargs)
            except ValidationError as exc:
                return error("；".join(exc.messages), 422)
            except PermissionError as exc:
                return error(str(exc) or "没有权限执行此操作。", 403)
            except IntegrityError:
                return error("数据与现有记录冲突，请核对后重试。", 409)
        return wrapped
    return decorate


def _required(data, key, label, limit=200):
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValidationError(f"请填写{label}。")
    return value.strip()[:limit]


def _optional(data, key, limit):
    value = data.get(key, "")
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValidationError("文本字段格式不正确。")
    return value.strip()[:limit]


def _choice(value, choices, label):
    allowed = {key for key, _ in choices}
    if value not in allowed:
        raise ValidationError(f"请选择有效的{label}。")
    return value


def _user(value, label="负责人", required=False):
    if value in (None, ""):
        if required:
            raise ValidationError(f"请选择{label}。")
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValidationError(f"{label}格式不正确。")
    user = get_user_model().objects.filter(pk=value, is_active=True).first()
    if user is None:
        raise ValidationError(f"{label}不存在或已停用。")
    return user


def _int(value, label):
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValidationError(f"{label}格式不正确。")
    return value


def _accessible_projects(user, profile):
    return list(services.accessible_projects(user, profile))


def _accessible_project(user, profile, project_id):
    project = Project.objects.filter(pk=project_id).first()
    if project is None or not services.accessible_projects(user, profile).filter(pk=project_id).exists():
        raise PermissionError("没有权限访问该项目。")
    return project


def _project_from_data(user, profile, data, key="projectId"):
    value = data.get(key)
    if value in (None, ""):
        return None
    return _accessible_project(user, profile, _int(value, "关联项目"))


def _system_from_data(data, key="systemId"):
    value = data.get(key)
    if value in (None, ""):
        return None
    system = WorkSystem.objects.filter(pk=_int(value, "所属系统")).first()
    if system is None:
        raise ValidationError("所选业务系统不存在。")
    return system


def _related(model, value, label):
    if value in (None, ""):
        return None
    obj = model.objects.filter(pk=_int(value, label)).first()
    if obj is None:
        raise ValidationError(f"所选{label}不存在。")
    return obj


def _item_filters(queryset, request):
    status = request.GET.get("status")
    priority = request.GET.get("priority")
    project = request.GET.get("project")
    system = request.GET.get("system")
    owner = request.GET.get("owner")
    keyword = request.GET.get("q", "").strip()
    if status:
        queryset = queryset.filter(status=status)
    if priority:
        queryset = queryset.filter(priority=priority)
    if project and project.isdigit():
        queryset = queryset.filter(project_id=int(project))
    if system and system.isdigit():
        queryset = queryset.filter(system_id=int(system))
    if owner == "me":
        queryset = queryset.filter(owner=request.user)
    elif owner and owner.isdigit():
        queryset = queryset.filter(owner_id=int(owner))
    if keyword:
        queryset = queryset.filter(Q(title__icontains=keyword) | Q(description__icontains=keyword))
    return queryset


def _create_item(request, profile, kind):
    data = parse(request)
    model = services.ITEM_MODELS[kind]
    title = _required(data, "title", "标题")
    description = _optional(data, "description", 4000)
    priority = _choice(data.get("priority", Priority.MEDIUM), Priority.choices, "优先级")
    template_id = data.get("templateId")
    template = (WorkflowTemplate.objects.filter(pk=template_id, kind=kind,
                                                status=WorkflowTemplate.Status.PUBLISHED).first()
                if template_id else services.get_default_template(kind))
    if template is None:
        raise ValidationError("该类型没有可用的已发布流程模板。")
    owner = _user(data.get("ownerId"), "负责人") or request.user
    creator = request.user
    common = dict(title=title, description=description, priority=priority, owner=owner, template=template,
                  created_by=creator)
    fields = {}
    if kind == "requirement":
        fields = dict(background=_optional(data, "background", 4000),
                      acceptance=_optional(data, "acceptance", 4000),
                      system=_system_from_data(data), project=_project_from_data(request.user, profile, data))
    elif kind == "topic":
        fields = dict(research_goal=_optional(data, "researchGoal", 4000),
                      findings=_optional(data, "findings", 4000), decision=_optional(data, "decision", 4000),
                      system=_system_from_data(data), project=_project_from_data(request.user, profile, data))
    elif kind == "story":
        requirement = _related(Requirement, data.get("requirementId"), "来源需求")
        topic = _related(Topic, data.get("topicId"), "所属专题")
        iteration = _related(Iteration, data.get("iterationId"), "所属迭代")
        system = _system_from_data(data) or (iteration.system if iteration else None) or (
            requirement.system if requirement else None)
        fields = dict(acceptance=_optional(data, "acceptance", 4000), requirement=requirement, topic=topic,
                      iteration=iteration, system=system,
                      project=_project_from_data(request.user, profile, data))
    with transaction.atomic():
        obj = model.objects.create(**common, **fields)
        services.start_flow(kind, obj, template, request.user)
    return obj


def _update_item(request, profile, kind, pk):
    obj = services.ITEM_MODELS[kind].objects.filter(pk=pk).first()
    if obj is None:
        return error("记录不存在。", 404)
    data = parse(request)
    if not services.can_manage(request.user, profile, kind, obj):
        raise PermissionError("只有负责人、创建人或管理员可以修改。")
    changed = []
    for key, field, limit in (("title", "title", 200), ("description", "description", 4000)):
        if key in data:
            value = _required(data, key, "标题") if field == "title" else _optional(data, key, limit)
            setattr(obj, field, value)
            changed.append(field)
    if "priority" in data:
        obj.priority = _choice(data["priority"], Priority.choices, "优先级")
        changed.append("priority")
    if "status" in data:
        obj.status = _choice(data["status"], FlowStatus.choices, "状态")
        changed.append("status")
    if "ownerId" in data:
        obj.owner = _user(data.get("ownerId"), "负责人")
        changed.append("owner")
    text_fields = {"requirement": {"background": "background", "acceptance": "acceptance"},
                   "topic": {"researchGoal": "research_goal", "findings": "findings", "decision": "decision"},
                   "story": {"acceptance": "acceptance"}}[kind]
    for key, field in text_fields.items():
        if key in data:
            setattr(obj, field, _optional(data, key, 4000))
            changed.append(field)
    if "projectId" in data:
        obj.project = _project_from_data(request.user, profile, data)
        changed.append("project")
    if "systemId" in data:
        obj.system = _system_from_data(data)
        changed.append("system")
    if kind == "story":
        for key, field, model, label in (("requirementId", "requirement", Requirement, "来源需求"),
                                         ("topicId", "topic", Topic, "所属专题"),
                                         ("iterationId", "iteration", Iteration, "所属迭代")):
            if key in data:
                setattr(obj, field, _related(model, data.get(key), label))
                changed.append(field)
    if changed:
        obj.save()
        services.log_activity(request.user, f"{kind}_updated", kind, obj.pk, f"更新{services.ITEM_LABELS[kind]}《{obj.title}》",
                              {"fields": changed})
    return JsonResponse({"item": services.item_detail(obj, kind)})


def _item_list(request, profile, kind):
    queryset = _item_filters(services.ITEM_MODELS[kind].objects.select_related(
        "owner", "created_by", "template", "project", "system").all(), request)
    items = list(queryset[:300])
    counts = {key: 0 for key, _ in FlowStatus.choices}
    for key in counts:
        counts[key] = services.ITEM_MODELS[kind].objects.filter(status=key).count()
    return JsonResponse({"items": [services.item_data(item, kind) for item in items], "itemsTotal": len(items),
                         "counts": counts})


def _item_get(request, profile, kind, pk):
    obj = services.ITEM_MODELS[kind].objects.select_related(
        "owner", "created_by", "template", "project", "system").filter(pk=pk).first()
    if obj is None:
        return error("记录不存在。", 404)
    return JsonResponse({"item": services.item_detail(obj, kind)})


def _make_item_collection(kind):
    @endpoint("GET", "POST")
    def collection(request, profile):
        if request.method == "POST":
            obj = _create_item(request, profile, kind)
            return JsonResponse({"item": services.item_detail(obj, kind)}, status=201)
        return _item_list(request, profile, kind)
    return collection


def _make_item_detail(kind):
    @endpoint("GET", "POST")
    def detail(request, profile, pk):
        if request.method == "POST":
            return _update_item(request, profile, kind, pk)
        return _item_get(request, profile, kind, pk)
    return detail


requirement_list = _make_item_collection("requirement")
requirement_detail = _make_item_detail("requirement")
topic_list = _make_item_collection("topic")
topic_detail = _make_item_detail("topic")
story_list = _make_item_collection("story")
story_detail = _make_item_detail("story")


@endpoint("GET")
def options(request, profile):
    projects = _accessible_projects(request.user, profile)
    return JsonResponse({
        "persons": services.person_list(),
        "projects": [{"id": p.pk, "code": p.code, "name": p.name} for p in projects],
        "systems": [{"id": s.pk, "name": s.name, "owner": services.user_ref(s.owner)}
                    for s in WorkSystem.objects.select_related("owner").order_by("name")],
        "iterations": [{"id": i.pk, "name": i.name, "statusLabel": i.get_status_display()}
                       for i in Iteration.objects.order_by("-id")[:200]],
        "requirements": [{"id": r.pk, "key": services.item_key("requirement", r.pk), "title": r.title}
                         for r in Requirement.objects.order_by("-id")[:300]],
        "topics": [{"id": r.pk, "key": services.item_key("topic", r.pk), "title": r.title}
                   for r in Topic.objects.order_by("-id")[:300]],
        "templates": [{"id": t.pk, "kind": t.kind, "kindLabel": t.get_kind_display(), "name": t.name,
                       "version": t.version, "status": t.status, "statusLabel": t.get_status_display(),
                       "isDefault": t.is_default} for t in WorkflowTemplate.objects.all()],
        "priorities": [{"value": k, "label": v} for k, v in Priority.choices],
        "flowStatuses": [{"value": k, "label": v} for k, v in FlowStatus.choices],
        "me": services.user_ref(request.user),
        "isAdmin": services.is_admin(request.user, profile),
    })


@endpoint("GET")
def overview(request, profile):
    today = timezone.localdate()
    horizon = today + timedelta(days=7)
    user = request.user
    tasks = DeliveryTask.objects.filter(Q(owner=user) | Q(created_by=user)).select_related(
        "owner", "created_by", "iteration", "node").distinct()
    open_tasks = tasks.exclude(status=DeliveryTask.Status.DONE)
    cards = [
        {"key": "todo", "label": "待处理任务", "value": open_tasks.filter(status="todo").count(), "hint": "需要我推进",
         "tone": "blue"},
        {"key": "doing", "label": "进行中任务", "value": open_tasks.filter(status="in_progress").count(), "hint": "正在执行",
         "tone": "amber"},
        {"key": "soon", "label": "近 7 天到期", "value": open_tasks.filter(due_date__gte=today, due_date__lte=horizon).count(),
         "hint": "请关注截止时间", "tone": "violet"},
        {"key": "projects", "label": "参与项目", "value": 0, "hint": "我负责或参与", "tone": "green"},
        {"key": "overdue", "label": "已逾期任务", "value": open_tasks.filter(due_date__lt=today).count(),
         "hint": "请尽快处理", "tone": "red"},
    ]
    action_items = []
    for task in open_tasks.order_by("due_date", "id")[:30]:
        if task.due_date and task.due_date < today:
            urgency = "overdue"
        elif task.due_date == today:
            urgency = "today"
        elif task.status == "blocked":
            urgency = "blocked"
        elif task.due_date and task.due_date <= horizon:
            urgency = "soon"
        else:
            continue
        action_items.append({"id": "task-" + str(task.pk), "kindLabel": "任务", "title": task.title,
                             "context": (task.iteration.name if task.iteration_id else task.get_target_type_display() if False else
                                         services.ITEM_LABELS.get(task.target_type, "任务")),
                             "href": (task_target_href(task) or "/"), "dueDate": task.due_date,
                             "urgency": urgency, "taskId": task.pk})
    nodes = (FlowNode.objects.filter(status__in=["in_progress", "returned"]).filter(owner=user)
             .select_related("owner", "template_stage").order_by("end_date", "id")[:30])
    for node in nodes:
        obj = services.find_target(node.target_type, node.target_id)
        if obj is None:
            continue
        link = services.target_link(node.target_type, node.target_id)
        if node.end_date and node.end_date < today:
            urgency = "overdue"
        elif node.end_date == today:
            urgency = "today"
        else:
            urgency = "soon" if node.end_date and node.end_date <= horizon else None
        if urgency:
            action_items.append({"id": "node-" + str(node.pk), "kindLabel": "流程节点", "title": node.name,
                                 "context": f"{services.target_title(obj)} · {node.get_status_display()}",
                                 "href": link, "dueDate": node.end_date, "urgency": urgency, "nodeId": node.pk})
    action_items.sort(key=lambda row: ({"overdue": 0, "today": 1, "blocked": 2, "soon": 3}.get(row["urgency"], 4),
                                       str(row.get("dueDate") or "9999")))
    projects = _accessible_projects(user, profile)
    project_rows = []
    for project in projects[:80]:
        try:
            project_rows.append(services.project_data(project, user, profile))
        except ValidationError:
            continue
    cards[3]["value"] = len(project_rows)
    recent = [services.activity_data(log) for log in ActivityLog.objects.select_related("actor").order_by("-created_at")[:12]]
    notifications = Notification.objects.filter(recipient=user).select_related("actor")[:8]
    unread = Notification.objects.filter(recipient=user, read_at__isnull=True).count()
    return JsonResponse({"user": services.user_ref(user), "cards": cards, "actionItems": action_items[:16],
                         "myTasks": [services.task_data(t) for t in tasks.order_by(
                             "status", "due_date", "id")[:12]],
                         "projects": project_rows[:6], "recentActivity": recent,
                         "notifications": [services.notification_data(n) for n in notifications], "unread": unread})


def task_target_href(task):
    target = services.task_target_ref(task.target_type, task.target_id)
    if target:
        return target["href"]
    if task.node_id:
        return services.target_link(task.node.target_type, task.node.target_id)
    if task.iteration_id:
        return f"/iterations/?open={task.iteration_id}"
    return "/"


@endpoint("GET")
def portfolio(request, profile):
    projects = _accessible_projects(request.user, profile)
    rows = []
    for project in projects:
        rows.append(services.project_data(project, request.user, profile))
    today = timezone.localdate()
    horizon = today + timedelta(days=30)
    project_ids = [row["id"] for row in rows]
    overdue_nodes = set(FlowNode.objects.filter(target_type="project", target_id__in=project_ids,
                                                status__in=["in_progress", "returned"], end_date__lt=today)
                        .values_list("target_id", flat=True))
    for row in rows:
        row["hasOverdueNode"] = row["id"] in overdue_nodes
        row["needsAttention"] = row["health"] in ("amber", "red") or row["overdueTasks"] > 0 or row["hasOverdueNode"]
    milestones = list(ProjectMilestone.objects.filter(project_id__in=project_ids, active=True,
                                                       due_on__gte=today, due_on__lte=horizon)
                      .select_related("project").order_by("due_on")[:20])
    summary = {
        "total": len(rows),
        "byHealth": {key: sum(1 for row in rows if row["health"] == key)
                     for key in ("unknown", "green", "amber", "red")},
        "byStatus": {key: sum(1 for row in rows if row["deliveryStatus"] == key)
                     for key in ("not_started", "in_progress", "paused", "completed")},
        "byGrade": {key: sum(1 for row in rows if row["grade"] == key) for key in ("A", "B", "C")},
        "attention": sum(1 for row in rows if row["needsAttention"]),
        "overdueNodes": len(overdue_nodes),
        "averageProgress": round(sum(row["progress"]["percent"] for row in rows) / len(rows)) if rows else 0,
        "upcomingMilestones": [{"id": m.pk, "name": m.name, "projectId": m.project_id,
                                "projectName": m.project.name, "dueOn": m.due_on, "progress": float(m.progress)}
                               for m in milestones],
        "canManage": services.is_admin(request.user, profile),
    }
    return JsonResponse({"projects": rows, "summary": summary})


@endpoint("GET", "POST")
def project_detail(request, profile, pk):
    project = _accessible_project(request.user, profile, pk)
    if request.method == "POST":
        data = parse(request)
        portfolio = services.ensure_project_profile(project, request.user)
        if not (services.is_admin(request.user, profile) or project.lead_id == request.user.pk):
            raise PermissionError("只有项目负责人或管理员可以维护项目交付档案。")
        fields = []
        if "businessLine" in data:
            if not isinstance(data["businessLine"], str):
                raise ValidationError("业务线格式不正确。")
            portfolio.business_line = data["businessLine"].strip()[:120]
            fields.append("business_line")
        for key, field, choices, label in (
            ("grade", "grade", ProjectProfile.Grade.choices, "项目等级"),
            ("priority", "priority", Priority.choices, "优先级"),
            ("health", "health", ProjectProfile.Health.choices, "交付健康"),
            ("deliveryStatus", "delivery_status", ProjectProfile.DeliveryStatus.choices, "交付状态"),
        ):
            if key in data:
                setattr(portfolio, field, _choice(data[key], choices, label))
                fields.append(field)
        if fields:
            fields.append("updated_at")
            portfolio.save(update_fields=fields)
            services.log_activity(request.user, "project_profile_updated", "project", project.pk,
                                  f"更新项目《{project.name}》的交付档案", {"fields": fields})
        return JsonResponse({"project": services.project_detail(project, request.user, profile)})
    return JsonResponse({"project": services.project_detail(project, request.user, profile)})


@endpoint("GET", "POST")
def node_action(request, profile, pk, action):
    node = FlowNode.objects.select_related("template_stage", "owner", "template_stage__template").filter(pk=pk).first()
    if node is None:
        return error("流程节点不存在。", 404)
    if action == "complete":
        if request.content_type == "application/json" and request.body:
            data = parse(request)
            evidence = {key: data[key] for key in ("notes", "deliverable") if key in data}
            if evidence:
                if not services.can_edit_node(request.user, profile, node):
                    raise PermissionError("没有权限维护该流程节点。")
                node = services.update_node(node, evidence, request.user)
        node, next_node = services.complete_node(node, request.user, profile)
    elif action == "return":
        data = parse(request)
        node = services.return_node(node, request.user, profile, data.get("notes"))
    elif action == "update":
        if not services.can_edit_node(request.user, profile, node):
            raise PermissionError("没有权限维护该流程节点。")
        node = services.update_node(node, parse(request), request.user)
    else:
        return error("操作不存在。", 404)
    target = services.find_target(node.target_type, node.target_id)
    if node.target_type == "project":
        detail = services.project_detail(target, request.user, profile)
        return JsonResponse({"project": detail})
    return JsonResponse({"item": services.item_detail(target, node.target_type)})


def _template_list(request, profile):
    templates = WorkflowTemplate.objects.prefetch_related("stages").annotate(stage_count=Count("stages"))
    kind = request.GET.get("kind")
    if kind:
        templates = templates.filter(kind=kind)
    return JsonResponse({"templates": [services.template_data(t) for t in templates]})


@endpoint("GET", "POST")
def templates(request, profile):
    if request.method == "GET":
        return _template_list(request, profile)
    if not services.is_admin(request.user, profile):
        raise PermissionError("只有管理员可以创建或修改流程模板。")
    data = parse(request)
    kind = _choice(data.get("kind"), WorkflowTemplate.Kind.choices, "模板类型")
    name = _required(data, "name", "模板名称", 80)
    stages_data = data.get("stages")
    if not isinstance(stages_data, list) or not stages_data:
        raise ValidationError("请至少配置一个流程节点。")
    version = (WorkflowTemplate.objects.filter(kind=kind, name=name).order_by("-version").values_list(
        "version", flat=True).first() or 0) + 1
    with transaction.atomic():
        template = WorkflowTemplate.objects.create(kind=kind, name=name, version=version, status="draft",
                                                   description=_optional(data, "description", 1000),
                                                   created_by=request.user)
        for index, stage in enumerate(stages_data, 1):
            if isinstance(stage, str):
                stage = {"name": stage}
            if not isinstance(stage, dict) or not str(stage.get("name", "")).strip():
                raise ValidationError("每个节点都需要名称。")
            WorkflowStageTemplate.objects.create(template=template, position=index,
                                                 name=str(stage["name"]).strip()[:80],
                                                 description=str(stage.get("description", "")).strip()[:300],
                                                 require_output=bool(stage.get("requireOutput")))
        services.log_activity(request.user, "template_created", "template", template.pk,
                              f"创建{template.get_kind_display()}流程模板《{template.name}》v{template.version}")
    template = WorkflowTemplate.objects.prefetch_related("stages").annotate(stage_count=Count("stages")).get(pk=template.pk)
    return JsonResponse({"template": services.template_data(template)}, status=201)


@endpoint("GET", "POST")
def template_detail(request, profile, pk):
    template = WorkflowTemplate.objects.prefetch_related("stages").filter(pk=pk).first()
    if template is None:
        return error("流程模板不存在。", 404)
    if request.method == "GET":
        return JsonResponse({"template": services.template_data(template)})
    if not services.is_admin(request.user, profile):
        raise PermissionError("只有管理员可以修改流程模板。")
    action = request.POST.get("action") if request.method == "POST" and request.content_type != "application/json" else None
    data = parse(request) if request.content_type == "application/json" else {}
    action = data.get("action", action)
    if action == "publish":
        template.status = "published"
        template.save(update_fields=("status", "updated_at"))
        if data.get("isDefault"):
            template.is_default = True
            template.save(update_fields=("is_default", "updated_at"))
        services.log_activity(request.user, "template_published", "template", template.pk,
                              f"发布流程模板《{template.name}》v{template.version}")
    elif action == "default":
        template.status = "published"
        template.is_default = True
        template.save(update_fields=("status", "is_default", "updated_at"))
        services.log_activity(request.user, "template_default", "template", template.pk,
                              f"将《{template.name}》v{template.version}设为默认模板")
    elif action == "archive":
        if template.is_default:
            raise ValidationError("默认模板不能归档，请先设置其他默认模板。")
        template.status = "archived"
        template.save(update_fields=("status", "updated_at"))
    elif action == "update":
        if template.status != "draft":
            raise ValidationError("只有草稿模板可以修改节点；请创建新版本。")
        if "name" in data:
            template.name = _required(data, "name", "模板名称", 80)
        if "description" in data:
            template.description = _optional(data, "description", 1000)
        stages_data = data.get("stages")
        if stages_data is not None:
            if not isinstance(stages_data, list) or not stages_data:
                raise ValidationError("请至少配置一个流程节点。")
            template.stages.all().delete()
            for index, stage in enumerate(stages_data, 1):
                if isinstance(stage, str):
                    stage = {"name": stage}
                name = str(stage.get("name", "")).strip() if isinstance(stage, dict) else ""
                if not name:
                    raise ValidationError("每个节点都需要名称。")
                WorkflowStageTemplate.objects.create(template=template, position=index, name=name[:80],
                                                     description=str(stage.get("description", "")).strip()[:300],
                                                     require_output=bool(stage.get("requireOutput")))
        template.save()
        services.log_activity(request.user, "template_updated", "template", template.pk, f"更新流程模板《{template.name}》")
    else:
        raise ValidationError("操作不存在。")
    template = WorkflowTemplate.objects.prefetch_related("stages").annotate(stage_count=Count("stages")).get(pk=template.pk)
    return JsonResponse({"template": services.template_data(template)})


@endpoint("GET", "POST")
def systems(request, profile):
    if request.method == "GET":
        rows = WorkSystem.objects.select_related("owner").prefetch_related("versions").order_by("name")
        return JsonResponse({"systems": [services.system_data(s) for s in rows]})
    data = parse(request)
    name = _required(data, "name", "系统名称", 120)
    if WorkSystem.objects.filter(name__iexact=name).exists():
        raise ValidationError("同名系统已存在。")
    system = WorkSystem.objects.create(name=name, description=_optional(data, "description", 1000),
                                       owner=_user(data.get("ownerId"), "系统负责人") or request.user,
                                       created_by=request.user)
    services.log_activity(request.user, "system_created", "system", system.pk, f"创建业务系统《{system.name}》")
    return JsonResponse({"system": services.system_data(system)}, status=201)


@endpoint("GET", "POST")
def system_detail(request, profile, pk):
    system = WorkSystem.objects.select_related("owner").prefetch_related("versions").filter(pk=pk).first()
    if system is None:
        return error("业务系统不存在。", 404)
    if request.method == "GET":
        return JsonResponse({"system": services.system_data(system)})
    if not (services.is_admin(request.user, profile) or system.created_by_id == request.user.pk or system.owner_id == request.user.pk):
        raise PermissionError("只有系统负责人、创建人或管理员可以修改。")
    data = parse(request)
    if "name" in data:
        name = _required(data, "name", "系统名称", 120)
        if WorkSystem.objects.filter(name__iexact=name).exclude(pk=pk).exists():
            raise ValidationError("同名系统已存在。")
        system.name = name
    if "description" in data:
        system.description = _optional(data, "description", 1000)
    if "ownerId" in data:
        system.owner = _user(data.get("ownerId"), "系统负责人")
    system.save()
    services.log_activity(request.user, "system_updated", "system", system.pk, f"更新业务系统《{system.name}》")
    return JsonResponse({"system": services.system_data(system)})


@endpoint("GET", "POST")
def versions(request, profile, system_id):
    system = WorkSystem.objects.filter(pk=system_id).first()
    if system is None:
        return error("业务系统不存在。", 404)
    if request.method == "GET":
        return JsonResponse({"versions": [services.version_data(v) for v in system.versions.all()]})
    data = parse(request)
    name = _required(data, "name", "版本号", 64)
    if SystemVersion.objects.filter(system=system, name=name).exists():
        raise ValidationError("该系统已存在同名版本。")
    status = _choice(data.get("status", "planned"), SystemVersion.Status.choices, "版本状态")
    version = SystemVersion.objects.create(system=system, name=name, status=status,
                                           release_date=services.parse_date(data.get("releaseDate")),
                                           change_log=_optional(data, "changeLog", 4000), created_by=request.user)
    if status in ("developing", "released"):
        services.notify(system.owner, request.user, "system", f"{system.name} 版本 {name} 状态更新为{version.get_status_display()}",
                        "/system-versions/")
    services.log_activity(request.user, "version_created", "version", version.pk,
                          f"为《{system.name}》新增版本 {version.name}", {"system": system.pk})
    return JsonResponse({"system": services.system_data(system)}, status=201)


@endpoint("GET", "POST")
def version_detail(request, profile, pk):
    version = SystemVersion.objects.select_related("system").filter(pk=pk).first()
    if version is None:
        return error("系统版本不存在。", 404)
    system = version.system
    if request.method == "GET":
        return JsonResponse({"version": services.version_data(version)})
    data = parse(request)
    action = data.get("action", "update")
    if not (services.is_admin(request.user, profile) or version.created_by_id == request.user.pk or system.owner_id == request.user.pk):
        raise PermissionError("只有版本创建人、系统负责人或管理员可以维护版本。")
    if action == "delete":
        affected = version.iterations.count()
        services.log_activity(request.user, "version_deleted", "version", version.pk,
                              f"删除《{system.name}》版本 {version.name}", {"affectedIterations": affected})
        version.delete()
        return JsonResponse({"deleted": pk, "system": services.system_data(system)})
    if "name" in data:
        name = _required(data, "name", "版本号", 64)
        if SystemVersion.objects.filter(system=system, name=name).exclude(pk=pk).exists():
            raise ValidationError("该系统已存在同名版本。")
        version.name = name
    if "status" in data:
        version.status = _choice(data["status"], SystemVersion.Status.choices, "版本状态")
    if "releaseDate" in data:
        version.release_date = services.parse_date(data.get("releaseDate"))
    if "changeLog" in data:
        version.change_log = _optional(data, "changeLog", 4000)
    version.save()
    services.log_activity(request.user, "version_updated", "version", version.pk,
                          f"更新《{system.name}》版本 {version.name}", {"status": version.status})
    return JsonResponse({"version": services.version_data(version), "system": services.system_data(system)})


def _assign_iteration_stories(iteration, story_ids, user, profile):
    if not isinstance(story_ids, list):
        raise ValidationError("storyIds 应为数组。")
    ids = []
    for value in story_ids:
        if isinstance(value, int) and not isinstance(value, bool):
            ids.append(value)
    Iteration.objects.get(pk=iteration.pk).stories.exclude(pk__in=ids).update(iteration=None)
    Story.objects.filter(pk__in=ids).update(iteration=iteration)


@endpoint("GET", "POST")
def iterations(request, profile):
    if request.method == "GET":
        rows = Iteration.objects.select_related(
            "owner", "project", "system", "version", "version__system", "created_by").prefetch_related("stories")
        status = request.GET.get("status")
        project = request.GET.get("project")
        if status:
            rows = rows.filter(status=status)
        if project and project.isdigit():
            rows = rows.filter(project_id=int(project))
        return JsonResponse({"iterations": [services.iteration_data(i) for i in rows[:200]]})
    data = parse(request)
    name = _required(data, "name", "迭代名称", 160)
    project = _project_from_data(request.user, profile, data)
    system = _system_from_data(data)
    version = _related(SystemVersion, data.get("versionId"), "目标版本")
    if version:
        if system and version.system_id != system.pk:
            raise ValidationError("目标版本不属于所选系统。")
        system = version.system
    iteration = Iteration.objects.create(
        name=name, goal=_optional(data, "goal", 2000),
        status=_choice(data.get("status", "planned"), Iteration.Status.choices, "迭代状态"),
        owner=_user(data.get("ownerId"), "迭代负责人") or request.user, project=project, system=system,
        version=version, start_date=services.parse_date(data.get("startDate")),
        end_date=services.parse_date(data.get("endDate")), created_by=request.user)
    if iteration.start_date and iteration.end_date and iteration.end_date < iteration.start_date:
        raise ValidationError("结束日期不能早于开始日期。")
    if "storyIds" in data:
        _assign_iteration_stories(iteration, data.get("storyIds"), request.user, profile)
    services.log_activity(request.user, "iteration_created", "iteration", iteration.pk, f"创建迭代《{iteration.name}》",
                          {"version": version.name if version else ""})
    services.notify(iteration.owner, request.user, "iteration", f"你被设为迭代《{iteration.name}》的负责人",
                    f"/iterations/?open={iteration.pk}")
    return JsonResponse({"iteration": services.iteration_data(iteration)}, status=201)


@endpoint("GET", "POST")
def iteration_detail(request, profile, pk):
    iteration = Iteration.objects.select_related("owner", "project", "system", "version", "created_by").filter(pk=pk).first()
    if iteration is None:
        return error("迭代不存在。", 404)
    if request.method == "GET":
        return JsonResponse({"iteration": services.iteration_data(iteration)})
    if not services.can_manage(request.user, profile, "iteration", iteration):
        raise PermissionError("只有迭代负责人、创建人或管理员可以维护迭代。")
    data = parse(request)
    if data.get("action") == "delete":
        services.log_activity(request.user, "iteration_deleted", "iteration", iteration.pk, f"删除迭代《{iteration.name}》")
        iteration.delete()
        return JsonResponse({"deleted": pk})
    if "name" in data:
        iteration.name = _required(data, "name", "迭代名称", 160)
    if "goal" in data:
        iteration.goal = _optional(data, "goal", 2000)
    if "status" in data:
        iteration.status = _choice(data["status"], Iteration.Status.choices, "迭代状态")
    if "ownerId" in data:
        iteration.owner = _user(data.get("ownerId"), "迭代负责人")
    if "projectId" in data:
        iteration.project = _project_from_data(request.user, profile, data)
    if "versionId" in data:
        version = _related(SystemVersion, data.get("versionId"), "目标版本")
        iteration.version = version
        if version:
            iteration.system = version.system
    if "systemId" in data and "versionId" not in data:
        system = _system_from_data(data)
        if system and iteration.version and iteration.version.system_id != system.pk:
            raise ValidationError("目标版本不属于所选系统，请同时调整目标版本。")
        iteration.system = system
    if "startDate" in data:
        iteration.start_date = services.parse_date(data.get("startDate"))
    if "endDate" in data:
        iteration.end_date = services.parse_date(data.get("endDate"))
    if iteration.start_date and iteration.end_date and iteration.end_date < iteration.start_date:
        raise ValidationError("结束日期不能早于开始日期。")
    iteration.save()
    if "storyIds" in data:
        _assign_iteration_stories(iteration, data.get("storyIds"), request.user, profile)
    services.log_activity(request.user, "iteration_updated", "iteration", iteration.pk, f"更新迭代《{iteration.name}》")
    return JsonResponse({"iteration": services.iteration_data(iteration)})


@endpoint("GET", "POST")
def tasks(request, profile):
    if request.method == "GET":
        rows = DeliveryTask.objects.select_related("owner", "created_by", "iteration", "node").order_by(
            "status", "due_date", "id")
        status = request.GET.get("status")
        target_type = request.GET.get("targetType")
        mine = request.GET.get("mine")
        if status:
            rows = rows.filter(status=status)
        if target_type:
            rows = rows.filter(Q(node__target_type=target_type) | Q(target_type=target_type))
        if mine == "1":
            rows = rows.filter(Q(owner=request.user) | Q(created_by=request.user)).distinct()
        items = list(rows[:300])
        return JsonResponse({"tasks": [services.task_data(t) for t in items], "tasksTotal": len(items)})
    data = parse(request)
    title = _required(data, "title", "任务名称")
    target_type = data.get("targetType", "general")
    _choice(target_type, DeliveryTask.Target.choices, "关联对象类型")
    target_id = data.get("targetId")
    node = None
    iteration = None
    if data.get("nodeId") not in (None, ""):
        node = FlowNode.objects.filter(pk=_int(data["nodeId"], "所属流程节点")).first()
        if node is None:
            raise ValidationError("所属流程节点不存在。")
        target_type, target_id = node.target_type, node.target_id
    if data.get("iterationId") not in (None, ""):
        iteration = _related(Iteration, data.get("iterationId"), "所属迭代")
        if target_type == "general" and target_id in (None, ""):
            target_type, target_id = "iteration", iteration.pk
    if target_id not in (None, ""):
        target_id = _int(target_id, "关联对象编号")
        if target_type != "general" and services.find_target(target_type, target_id) is None:
            raise ValidationError("关联对象不存在。")
    else:
        target_type, target_id = "general", None
    status = _choice(data.get("status", "todo"), DeliveryTask.Status.choices, "任务状态")
    task = DeliveryTask.objects.create(
        title=title, description=_optional(data, "description", 3000), status=status,
        priority=_choice(data.get("priority", "medium"), Priority.choices, "优先级"),
        target_type=target_type, target_id=target_id, node=node, iteration=iteration,
        owner=_user(data.get("ownerId"), "任务负责人") or request.user,
        due_date=services.parse_date(data.get("dueDate")), created_by=request.user,
        completed_at=timezone.now() if status == "done" else None)
    services.log_activity(request.user, "task_created", target_type, target_id, f"创建任务「{task.title}」",
                          {"task": task.pk})
    services.notify(task.owner, request.user, "task", f"你有一项新任务：{task.title}",
                    services.task_target_ref(target_type, target_id)["href"] if services.task_target_ref(target_type, target_id)
                    else "/")
    return JsonResponse({"task": services.task_data(task)}, status=201)


@endpoint("GET", "POST")
def task_detail(request, profile, pk):
    task = DeliveryTask.objects.select_related("owner", "created_by", "iteration", "node").filter(pk=pk).first()
    if task is None:
        return error("任务不存在。", 404)
    if request.method == "GET":
        return JsonResponse({"task": services.task_data(task)})
    if not (services.is_admin(request.user, profile) or task.owner_id == request.user.pk or task.created_by_id == request.user.pk):
        raise PermissionError("只有任务负责人、创建人或管理员可以维护任务。")
    data = parse(request)
    if data.get("action") == "delete":
        services.log_activity(request.user, "task_deleted", task.target_type, task.target_id, f"删除任务「{task.title}」")
        task.delete()
        return JsonResponse({"deleted": pk})
    if "title" in data:
        task.title = _required(data, "title", "任务名称")
    if "description" in data:
        task.description = _optional(data, "description", 3000)
    if "priority" in data:
        task.priority = _choice(data["priority"], Priority.choices, "优先级")
    if "ownerId" in data:
        old_owner = task.owner_id
        task.owner = _user(data.get("ownerId"), "任务负责人")
        if task.owner_id != old_owner:
            services.notify(task.owner, request.user, "task", f"你被指派了任务：{task.title}", "/")
    if "dueDate" in data:
        task.due_date = services.parse_date(data.get("dueDate"))
    if "iterationId" in data:
        task.iteration = _related(Iteration, data.get("iterationId"), "所属迭代")
    if "status" in data:
        task.status = _choice(data["status"], DeliveryTask.Status.choices, "任务状态")
        if task.status == "done":
            task.completed_at = task.completed_at or timezone.now()
        else:
            task.completed_at = None
    task.save()
    services.log_activity(request.user, "task_updated", task.target_type, task.target_id,
                          f"更新任务「{task.title}」→ {task.get_status_display()}", {"task": task.pk})
    return JsonResponse({"task": services.task_data(task)})


@endpoint("POST")
def comments(request, profile):
    data = parse(request)
    target_type = _choice(data.get("targetType"), DeliveryTask.Target.choices, "评论对象类型")
    if target_type == "general":
        raise ValidationError("不能对独立任务类型发表对象评论。")
    target_id = _int(data.get("targetId"), "评论对象编号")
    comment = services.add_comment(target_type, target_id, request.user, data.get("body"))
    return JsonResponse({"comment": services.comment_data(comment)}, status=201)


@endpoint("GET")
def comments_list(request, profile):
    target_type = request.GET.get("targetType")
    target_id = request.GET.get("targetId")
    rows = Comment.objects.select_related("author")
    if target_type:
        rows = rows.filter(target_type=target_type)
    if target_id and target_id.isdigit():
        rows = rows.filter(target_id=int(target_id))
    return JsonResponse({"comments": [services.comment_data(c) for c in rows.order_by("created_at")[:300]]})


@endpoint("GET", "POST")
def notifications(request, profile):
    if request.method == "POST":
        data = parse(request)
        rows = Notification.objects.filter(recipient=request.user, read_at__isnull=True)
        if data.get("id") not in (None, "all"):
            rows = rows.filter(pk=_int(data.get("id"), "通知编号"))
        updated = rows.update(read_at=timezone.now())
        return JsonResponse({"updated": updated, "unread": Notification.objects.filter(
            recipient=request.user, read_at__isnull=True).count()})
    rows = Notification.objects.filter(recipient=request.user).select_related("actor").order_by("-created_at")[:200]
    return JsonResponse({"notifications": [services.notification_data(n) for n in rows],
                         "unread": Notification.objects.filter(recipient=request.user, read_at__isnull=True).count()})


@endpoint("GET")
def activity(request, profile):
    target_type = request.GET.get("targetType")
    source = request.GET.get("source") or ""
    keyword = request.GET.get("q", "").strip()
    combined = []
    delivery_total = 0
    finance_total = 0
    if source in ("", "delivery"):
        rows = ActivityLog.objects.select_related("actor").order_by("-created_at", "-id")
        if target_type:
            rows = rows.filter(target_type=target_type)
        if keyword:
            rows = rows.filter(Q(summary__icontains=keyword) | Q(actor__username__icontains=keyword))
        delivery_total = rows.count()
        combined.extend(services.activity_data(log) for log in rows[:300])
    if source in ("", "finance") and services.is_admin(request.user, profile):
        rows = ActionLog.objects.select_related("actor").order_by("-created_at", "-id")
        if target_type:
            rows = rows.filter(target__startswith=target_type + ":")
        if keyword:
            rows = rows.filter(Q(target__icontains=keyword) | Q(action__icontains=keyword) |
                               Q(actor__username__icontains=keyword))
        finance_total = rows.count()
        finance_actions = {"entry": "首次填报投入", "revise": "退回后重提", "review": "审核投入",
                           "post": "核算并入账", "budget": "编制预算", "freeze": "冻结预算",
                           "allocate": "成本分摊", "close": "项目决算确认", "export": "导出报表",
                           "coordinate": "协调人员投入", "final_draft": "保存决算预填写",
                           "confirm_entry": "确认投入归属"}
        for log in rows[:300]:
            target_kind, _, raw_id = str(log.target or "").partition(":")
            try:
                target_id = int(raw_id) if raw_id else None
            except ValueError:
                target_id = None
            combined.append({
                "id": f"finance-{log.pk}", "source": "finance", "sourceLabel": "财务运营",
                "actor": services.user_ref(log.actor), "action": log.action,
                "targetType": target_kind if target_kind in ("entry", "budget", "project", "report", "user", "final_account") else "finance",
                "targetId": target_id, "summary": f"{finance_actions.get(log.action, log.action)} · {log.target}",
                "detail": log.details, "createdAt": log.created_at,
            })
    combined.sort(key=lambda row: row["createdAt"], reverse=True)
    return JsonResponse({"activity": combined, "activityTotal": delivery_total + finance_total,
                         "sources": {"delivery": delivery_total, "finance": finance_total}})
