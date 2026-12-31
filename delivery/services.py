"""Domain services for the PMS-aligned delivery workspace.

All precedence is decided here and in views on the server; the Vue pages only
render the resulting state. Financial records stay in the existing operations app.
"""

import re
from datetime import date, timedelta

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone

from operations.models import Project, ProjectMilestone, ProjectAssignment, Role, StaffProfile
from operations.services import ADMIN_ROLE, access_profile, projects_for, scope_company

from .models import (
    ActivityLog, Comment, DeliveryTask, FlowNode, FlowStatus, Iteration, Notification, ProjectProfile,
    Requirement, Story, SystemVersion, Topic, WorkSystem, WorkflowTemplate,
)

ITEM_MODELS = {"requirement": Requirement, "topic": Topic, "story": Story}
ITEM_LABELS = {"requirement": "需求", "topic": "专题", "story": "故事", "project": "项目",
               "iteration": "迭代", "general": "任务", "general_task": "任务"}
PREFIXES = {"requirement": "REQ", "topic": "TOP", "story": "STO", "project": "PRJ", "iteration": "ITR"}
ITEM_TARGETS = ("requirement", "topic", "story", "iteration", "project", "general")


def is_admin(user, profile=None):
    profile = profile if profile is not None else access_profile(user)
    return bool(user.is_superuser or (profile and getattr(profile, "role", None) == ADMIN_ROLE))


def parse_date(value):
    if value in (None, ""):
        return None
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except (ValueError, TypeError):
        raise ValidationError("日期格式应为 YYYY-MM-DD。")


def user_ref(user):
    if not user:
        return None
    profile = getattr(user, "erp_profile", None)
    role = "admin" if user.is_superuser else getattr(profile, "role", "")
    label = "超级管理员" if user.is_superuser else (profile.get_role_display() if profile else "未分配角色")
    return {"id": user.pk, "username": user.get_username(), "name": user.first_name or user.get_username(),
            "role": role, "roleLabel": label}


def person_list():
    people = []
    seen = set()
    for profile in StaffProfile.objects.select_related("user").filter(active=True).order_by("user__username"):
        user = profile.user
        if user.is_active and user_id_ok(user, seen):
            item = user_ref(user)
            item["role"] = profile.role
            item["roleLabel"] = profile.get_role_display()
            people.append(item)
            seen.add(user.pk)
    User = get_user_model()
    for user in User.objects.filter(is_superuser=True, is_active=True).order_by("username"):
        if user.pk not in seen:
            people.append(user_ref(user))
            seen.add(user.pk)
    return people


def user_id_ok(user, seen):
    return user.pk not in seen


def get_profile(user):
    profile = access_profile(user)
    if profile is None:
        raise ValidationError("该账号未分配可用的业务角色。")
    return profile


def accessible_projects(user, profile=None):
    profile = profile if profile is not None else get_profile(user)
    return projects_for(user, profile).filter(archived=False).distinct().order_by("code", "pk")


def project_ref(project):
    return {"id": project.pk, "code": project.code, "name": project.name,
            "lead": user_ref(project.lead_id and project.lead)} if project else None


def system_ref(system):
    return {"id": system.pk, "name": system.name} if system else None


def version_ref(version):
    return {"id": version.pk, "name": version.name, "system": system_ref(version.system)} if version else None


def get_default_template(kind):
    return (WorkflowTemplate.objects.filter(kind=kind, status=WorkflowTemplate.Status.PUBLISHED, is_default=True)
            .prefetch_related("stages").first()
            or WorkflowTemplate.objects.filter(kind=kind, status=WorkflowTemplate.Status.PUBLISHED)
            .prefetch_related("stages").first())


def template_data(template, with_stages=True):
    payload = {"id": template.pk, "kind": template.kind, "kindLabel": template.get_kind_display(),
               "name": template.name, "description": template.description, "version": template.version,
               "status": template.status, "statusLabel": template.get_status_display(),
               "isDefault": template.is_default, "stageCount": getattr(template, "stage_count", None)}
    if with_stages:
        payload["stages"] = [{"id": stage.pk, "position": stage.position, "name": stage.name,
                              "description": stage.description, "requireOutput": stage.require_output}
                             for stage in template.stages.all().order_by("position")]
    return payload


def log_activity(actor, action, target_type, target_id, summary, detail=None):
    ActivityLog.objects.create(actor=actor, action=action, target_type=target_type or "",
                               target_id=target_id, summary=summary[:300], detail=detail or {})


def notify(recipient, actor, kind, message, link=""):
    if recipient is None or (actor is not None and recipient.pk == actor.pk):
        return None
    if not recipient.is_active:
        return None
    return Notification.objects.create(recipient=recipient, actor=actor, kind=kind, message=message[:300],
                                       link=link[:255])


@transaction.atomic
def start_flow(target_type, target, template=None, actor=None):
    """Create the ordered node snapshots for a new requirement/topic/story/project."""
    if FlowNode.objects.filter(target_type=target_type, target_id=target.pk).exists():
        return
    template = template or target.template
    stages = list(template.stages.all().order_by("position", "pk"))
    if not stages:
        raise ValidationError("该流程模板尚未配置节点，无法发起。")
    today = timezone.localdate()
    first_owner = getattr(target, "owner", None) or getattr(getattr(target, "project", None), "lead", None)
    nodes = []
    for index, stage in enumerate(stages):
        nodes.append(FlowNode(target_type=target_type, target_id=target.pk, template_stage=stage,
                              position=stage.position, name=stage.name, description=stage.description,
                              owner=first_owner if index == 0 else None,
                              start_date=today if index == 0 else None,
                              status=FlowNode.Status.IN_PROGRESS if index == 0 else FlowNode.Status.PENDING))
    FlowNode.objects.bulk_create(nodes)
    if getattr(target, "status", None) in (FlowStatus.DRAFT,):
        target.status = FlowStatus.IN_PROGRESS
        target.save(update_fields=("status", "updated_at"))
    log_activity(actor, "flow_started", target_type, target.pk,
                 f"发起{ITEM_LABELS.get(target_type, '事项')}《{target_title(target)}》",
                 {"template": template.name, "version": template.version, "nodes": len(stages)})


def ensure_project_profile(project, actor=None):
    profile = ProjectProfile.objects.filter(project=project).select_related("template").first()
    if profile:
        return profile
    template = get_default_template(WorkflowTemplate.Kind.PROJECT)
    if template is None:
        raise ValidationError("缺少已发布的项目交付流程模板，请先配置流程模板。")
    with transaction.atomic():
        created = ProjectProfile.objects.create(project=project, template=template, created_by=actor,
                                                business_line=project.department or "",
                                                priority="high" if project.project_type == "delivery" else "medium")
        start_flow("project", created, template, actor)
    return created


def nodes_for(target_type, target_id):
    return list(FlowNode.objects.filter(target_type=target_type, target_id=target_id)
                .select_related("owner", "completed_by", "template_stage").order_by("position", "pk"))


def current_node(nodes):
    for node in nodes:
        if node.status != FlowNode.Status.COMPLETED:
            return node
    return nodes[-1] if nodes else None


def progress_of(nodes):
    total = len(nodes)
    done = sum(1 for node in nodes if node.status == FlowNode.Status.COMPLETED)
    current = current_node(nodes)
    return {"completed": done, "total": total, "percent": round(done * 100 / total) if total else 0,
            "currentNode": node_brief(current), "currentNodeId": current.pk if current else None}


def node_brief(node):
    if node is None:
        return None
    return {"id": node.pk, "name": node.name, "status": node.status, "statusLabel": node.get_status_display(),
            "owner": user_ref(node.owner), "endDate": node.end_date, "position": node.position}


def node_data(node):
    return {"id": node.pk, "targetType": node.target_type, "targetId": node.target_id, "position": node.position,
            "name": node.name, "description": node.description, "status": node.status,
            "statusLabel": node.get_status_display(), "owner": user_ref(node.owner),
            "startDate": node.start_date, "endDate": node.end_date, "notes": node.notes,
            "deliverable": node.deliverable, "completedAt": node.completed_at,
            "completedBy": user_ref(node.completed_by),
            "requireOutput": node.template_stage.require_output,
            "taskCount": getattr(node, "task_count", None)}


def item_key(kind, pk):
    return f"{PREFIXES.get(kind, 'ITEM')}-{pk:04d}" if pk else ""


def item_data(item, kind):
    nodes = nodes_for(kind, item.pk)
    progress = progress_of(nodes)
    payload = {
        "id": item.pk, "key": item_key(kind, item.pk), "kind": kind, "kindLabel": ITEM_LABELS[kind],
        "title": item.title, "description": item.description, "status": item.status,
        "statusLabel": item.get_status_display(), "priority": item.priority,
        "priorityLabel": item.get_priority_display(), "owner": user_ref(item.owner),
        "template": {"id": item.template_id, "name": item.template.name, "version": item.template.version},
        "createdBy": user_ref(item.created_by), "createdAt": item.created_at, "updatedAt": item.updated_at,
        "progress": progress,
    }
    if kind == "requirement":
        payload.update(background=item.background, acceptance=item.acceptance, system=system_ref(item.system),
                       project=project_ref(item.project))
    elif kind == "topic":
        payload.update(researchGoal=item.research_goal, findings=item.findings, decision=item.decision,
                       system=system_ref(item.system), project=project_ref(item.project))
    elif kind == "story":
        payload.update(acceptance=item.acceptance, system=system_ref(item.system), project=project_ref(item.project),
                       topic=({"id": item.topic_id, "title": item.topic.title} if item.topic_id else None),
                       requirement=({"id": item.requirement_id, "title": item.requirement.title}
                                    if item.requirement_id else None),
                       iteration=({"id": item.iteration_id, "name": item.iteration.name}
                                  if item.iteration_id else None))
    return payload


def item_detail(item, kind):
    payload = item_data(item, kind)
    nodes = nodes_for(kind, item.pk)
    counts = dict(FlowNode.objects.filter(target_type=kind, target_id=item.pk).annotate(n=Count("tasks"))
                  .values_list("pk", "n"))
    for node in nodes:
        node.task_count = counts.get(node.pk, 0)
    payload["nodes"] = [node_data(node) for node in nodes]
    payload["tasks"] = [task_data(task) for task in DeliveryTask.objects.filter(
        Q(node__target_type=kind, node__target_id=item.pk) | Q(target_type=kind, target_id=item.pk)
    ).select_related("owner", "created_by", "iteration").distinct().order_by("status", "due_date", "id")]
    payload["comments"] = [comment_data(comment) for comment in Comment.objects.filter(
        target_type=kind, target_id=item.pk).select_related("author").order_by("created_at")]
    payload["activity"] = [activity_data(log) for log in ActivityLog.objects.filter(
        target_type=kind, target_id=item.pk).select_related("actor").order_by("-created_at")[:20]]
    return payload


def project_data(project, viewer=None, profile=None):
    portfolio = ensure_project_profile(project, viewer)
    nodes = nodes_for("project", project.pk)
    progress = progress_of(nodes)
    tasks = DeliveryTask.objects.filter(Q(node__target_type="project", node__target_id=project.pk) |
                                       Q(target_type="project", target_id=project.pk))
    overdue_tasks = tasks.exclude(status="done").filter(due_date__lt=timezone.localdate()).count()
    has_schedule = (progress["completed"] > 0 or progress["percent"] > 0 or tasks.exists()
                    or project.milestones.filter(active=True).exists())
    health, health_label = portfolio.health, portfolio.get_health_display()
    if health == ProjectProfile.Health.GREEN and not has_schedule:
        health, health_label = ProjectProfile.Health.UNKNOWN, ProjectProfile.Health.UNKNOWN.label
    closed = project.archived or hasattr(project, "final_account")
    delivery_status = (ProjectProfile.DeliveryStatus.COMPLETED if closed else portfolio.delivery_status)
    delivery_label = (ProjectProfile.DeliveryStatus.COMPLETED.label if closed
                      else portfolio.get_delivery_status_display())
    payload = {
        "id": project.pk, "key": project.code, "kind": "project", "kindLabel": "项目", "title": project.name,
        "name": project.name, "code": project.code, "description": project.description,
        "projectType": project.project_type, "projectTypeLabel": project.get_project_type_display(),
        "department": project.department, "lead": user_ref(project.lead), "owner": user_ref(project.lead),
        "membersCount": project.members.count(), "startsOn": project.starts_on, "endsOn": project.ends_on,
        "phase": project.phase, "archived": project.archived, "businessLine": portfolio.business_line,
        "grade": portfolio.grade, "gradeLabel": portfolio.get_grade_display(), "priority": portfolio.priority,
        "priorityLabel": portfolio.get_priority_display(), "health": health,
        "healthLabel": health_label, "healthAssessed": has_schedule, "deliveryStatus": delivery_status,
        "deliveryStatusLabel": delivery_label, "template": {
            "id": portfolio.template_id, "name": portfolio.template.name, "version": portfolio.template.version},
        "progress": progress, "taskTotal": tasks.count(), "taskOpen": tasks.exclude(status="done").count(),
        "overdueTasks": overdue_tasks,
    }
    return payload


def project_detail(project, viewer=None, profile=None):
    payload = project_data(project, viewer, profile)
    nodes = nodes_for("project", project.pk)
    counts = dict(FlowNode.objects.filter(target_type="project", target_id=project.pk).annotate(n=Count("tasks"))
                  .values_list("pk", "n"))
    for node in nodes:
        node.task_count = counts.get(node.pk, 0)
    payload["nodes"] = [node_data(node) for node in nodes]
    payload["tasks"] = [task_data(task) for task in DeliveryTask.objects.filter(
        Q(node__target_type="project", node__target_id=project.pk) |
        Q(target_type="project", target_id=project.pk)).select_related("owner", "created_by", "iteration")
        .distinct().order_by("status", "due_date", "id")]
    payload["comments"] = [comment_data(comment) for comment in Comment.objects.filter(
        target_type="project", target_id=project.pk).select_related("author").order_by("created_at")]
    payload["activity"] = [activity_data(log) for log in ActivityLog.objects.filter(
        target_type="project", target_id=project.pk).select_related("actor").order_by("-created_at")[:20]]
    payload["milestones"] = [{"id": m.pk, "name": m.name, "dueOn": m.due_on, "progress": float(m.progress),
                              "weight": float(m.weight)} for m in project.milestones.filter(active=True)[:12]]
    return payload


def iteration_data(iteration):
    stories = list(iteration.stories.all().order_by("-updated_at"))
    completed = sum(1 for story in stories if story.status == FlowStatus.COMPLETED)
    return {"id": iteration.pk, "key": item_key("iteration", iteration.pk), "name": iteration.name,
            "goal": iteration.goal, "status": iteration.status, "statusLabel": iteration.get_status_display(),
            "owner": user_ref(iteration.owner), "project": project_ref(iteration.project),
            "system": system_ref(iteration.system), "version": version_ref(iteration.version),
            "startDate": iteration.start_date, "endDate": iteration.end_date,
            "stories": [{"id": story.pk, "key": item_key("story", story.pk), "title": story.title,
                         "status": story.status, "statusLabel": story.get_status_display()} for story in stories],
            "storyTotal": len(stories), "storyCompleted": completed,
            "storyPercent": round(completed * 100 / len(stories)) if stories else 0,
            "taskTotal": iteration.tasks.count(), "taskDone": iteration.tasks.filter(status="done").count(),
            "createdAt": iteration.created_at, "updatedAt": iteration.updated_at,
            "createdBy": user_ref(iteration.created_by)}


def system_data(system):
    versions = list(system.versions.all().order_by("-release_date", "-id"))
    return {"id": system.pk, "name": system.name, "description": system.description,
            "owner": user_ref(system.owner), "createdAt": system.created_at, "updatedAt": system.updated_at,
            "requirementCount": system.requirements.count(), "storyCount": system.stories.count(),
            "versions": [version_data(version) for version in versions]}


def version_data(version):
    return {"id": version.pk, "systemId": version.system_id, "name": version.name, "status": version.status,
            "statusLabel": version.get_status_display(), "releaseDate": version.release_date,
            "changeLog": version.change_log,
            "iterationCount": version.iterations.count(),
            "iterations": [{"id": item.pk, "name": item.name, "statusLabel": item.get_status_display()}
                           for item in version.iterations.all().order_by("-id")[:12]],
            "createdAt": version.created_at, "updatedAt": version.updated_at}


def task_data(task):
    target = task_target_ref(task.target_type, task.target_id)
    node_target = None
    if task.node_id:
        node_target = {"type": task.node.target_type, "id": task.node.target_id}
    return {"id": task.pk, "title": task.title, "description": task.description, "status": task.status,
            "statusLabel": task.get_status_display(), "priority": task.priority,
            "priorityLabel": task.get_priority_display(), "targetType": task.target_type,
            "targetId": task.target_id, "targetLabel": ITEM_LABELS.get(task.target_type, "任务"),
            "target": target, "node": ({"id": task.node_id, "name": task.node.name,
                                         "targetType": task.node.target_type, "targetId": task.node.target_id}
                                        if task.node_id else None),
            "nodeTarget": node_target, "iteration": ({"id": task.iteration_id, "name": task.iteration.name}
                                                      if task.iteration_id else None),
            "owner": user_ref(task.owner), "dueDate": task.due_date, "completedAt": task.completed_at,
            "createdBy": user_ref(task.created_by), "createdAt": task.created_at, "updatedAt": task.updated_at,
            "overdue": bool(task.due_date and task.status != "done" and task.due_date < timezone.localdate())}


def task_target_ref(target_type, target_id):
    if not target_id:
        return None
    if target_type in ITEM_MODELS:
        obj = ITEM_MODELS[target_type].objects.filter(pk=target_id).first()
        return {"type": target_type, "id": obj.pk, "title": obj.title, "key": item_key(target_type, obj.pk),
                "href": f"/{target_type}s/?open={obj.pk}"} if obj else None
    if target_type == "project":
        obj = Project.objects.filter(pk=target_id).first()
        return {"type": "project", "id": obj.pk, "title": obj.name, "key": obj.code,
                "href": f"/projects/?view=portfolio&open={obj.pk}"} if obj else None
    if target_type == "iteration":
        obj = Iteration.objects.filter(pk=target_id).first()
        return {"type": "iteration", "id": obj.pk, "title": obj.name, "key": item_key("iteration", obj.pk),
                "href": f"/iterations/?open={obj.pk}"} if obj else None
    return None


def comment_data(comment):
    return {"id": comment.pk, "targetType": comment.target_type, "targetId": comment.target_id,
            "author": user_ref(comment.author), "body": comment.body, "createdAt": comment.created_at}


def notification_data(item):
    return {"id": item.pk, "kind": item.kind, "kindLabel": item.get_kind_display(), "message": item.message,
            "link": item.link, "actor": user_ref(item.actor), "read": bool(item.read_at),
            "createdAt": item.created_at}


def activity_data(log):
    return {"id": log.pk, "source": "delivery", "sourceLabel": "研发交付", "actor": user_ref(log.actor),
            "action": log.action, "targetType": log.target_type, "targetId": log.target_id,
            "summary": log.summary, "detail": log.detail, "createdAt": log.created_at}


def find_target(target_type, target_id):
    if target_type in ITEM_MODELS:
        return ITEM_MODELS[target_type].objects.select_related("owner", "created_by", "template").filter(pk=target_id).first()
    if target_type == "project":
        return Project.objects.select_related("lead").filter(pk=target_id).first()
    if target_type == "iteration":
        return Iteration.objects.filter(pk=target_id).first()
    if target_type == "general":
        return None
    return None


def target_title(obj):
    title = getattr(obj, "title", None) or getattr(obj, "name", None)
    if not title and getattr(obj, "project_id", None):
        title = getattr(obj.project, "name", "")
    return title or str(obj)


def can_manage(user, profile, target_type, obj):
    if is_admin(user, profile) or obj is None:
        return is_admin(user, profile)
    if getattr(obj, "owner_id", None) == user.pk or getattr(obj, "created_by_id", None) == user.pk:
        return True
    if target_type == "project":
        return getattr(obj, "lead_id", None) == user.pk
    if target_type == "iteration":
        return getattr(obj, "owner_id", None) == user.pk
    return False


def can_edit_node(user, profile, node):
    if is_admin(user, profile) or node.owner_id == user.pk:
        return True
    obj = find_target(node.target_type, node.target_id)
    return can_manage(user, profile, node.target_type, obj)


def target_link(target_type, target_id):
    if target_type == "project":
        return f"/projects/?view=portfolio&open={target_id}"
    if target_type == "iteration":
        return f"/iterations/?open={target_id}"
    if target_type in ITEM_MODELS:
        return f"/{target_type}s/?open={target_id}"
    return "/"


@transaction.atomic
def update_node(node, data, actor):
    fields = []
    if "ownerId" in data:
        owner_id = data.get("ownerId")
        if owner_id in (None, ""):
            node.owner = None
        else:
            owner = get_user_model().objects.filter(pk=owner_id, is_active=True).first()
            if owner is None:
                raise ValidationError("负责人不存在。")
            node.owner = owner
        fields.append("owner")
    if "startDate" in data:
        node.start_date = parse_date(data.get("startDate"))
        fields.append("start_date")
    if "endDate" in data:
        node.end_date = parse_date(data.get("endDate"))
        fields.append("end_date")
    if node.start_date and node.end_date and node.end_date < node.start_date:
        raise ValidationError("截止日期不能早于开始日期。")
    for key, column, limit in (("notes", "notes", 4000), ("deliverable", "deliverable", 500)):
        if key in data:
            if not isinstance(data.get(key), str):
                raise ValidationError("节点内容格式不正确。")
            setattr(node, column, data[key].strip()[:limit])
            fields.append(column)
    if fields:
        fields.append("updated_at")
        node.save(update_fields=fields)
    log_activity(actor, "node_updated", node.target_type, node.target_id, f"更新节点「{node.name}」的负责人或排期",
                 {"node": node.pk})
    return node


@transaction.atomic
def complete_node(node, actor, profile):
    if not can_edit_node(actor, profile, node):
        raise PermissionError("没有权限完成该节点。")
    if node.status == FlowNode.Status.COMPLETED:
        raise ValidationError("该节点已经完成。")
    if node.template_stage.require_output and not (node.notes.strip() or node.deliverable.strip()):
        raise ValidationError("请先填写节点说明/成果或产出链接，再完成节点。")
    now = timezone.now()
    node.status = FlowNode.Status.COMPLETED
    node.completed_at = now
    node.completed_by = actor
    node.save(update_fields=("status", "completed_at", "completed_by", "updated_at"))
    next_node = FlowNode.objects.filter(target_type=node.target_type, target_id=node.target_id,
                                        position__gt=node.position).order_by("position").first()
    target = find_target(node.target_type, node.target_id)
    if next_node:
        if next_node.status == FlowNode.Status.PENDING:
            next_node.status = FlowNode.Status.IN_PROGRESS
            next_node.save(update_fields=("status", "updated_at"))
        if target and hasattr(target, "status") and target.status not in (FlowStatus.COMPLETED, FlowStatus.CLOSED):
            target.status = FlowStatus.IN_PROGRESS
            target.save(update_fields=("status", "updated_at"))
        if next_node.owner_id is None and target is not None:
            next_node.owner = (getattr(target, "owner", None)
                               or getattr(getattr(target, "project", None), "lead", None))
            next_node.save(update_fields=("owner", "updated_at"))
    else:
        if target is not None:
            if node.target_type == "project":
                profile_obj = ensure_project_profile(target, actor)
                profile_obj.delivery_status = ProjectProfile.DeliveryStatus.COMPLETED
                profile_obj.save(update_fields=("delivery_status", "updated_at"))
            elif hasattr(target, "status"):
                target.status = FlowStatus.COMPLETED
                target.save(update_fields=("status", "updated_at"))
    log_activity(actor, "node_completed", node.target_type, node.target_id,
                 f"完成节点「{node.name}」", {"node": node.pk})
    if target is not None:
        owner = (getattr(target, "owner", None)
                 or getattr(getattr(target, "project", None), "lead", None))
        notify(owner, actor, "stage", f"{target_title(target)} 已完成节点「{node.name}」",
               target_link(node.target_type, node.target_id))
        if next_node:
            notify(next_node.owner, actor, "stage", f"{target_title(target)} 进入节点「{next_node.name}」",
                   target_link(node.target_type, node.target_id))
    return node, next_node


@transaction.atomic
def return_node(node, actor, profile, notes):
    if not can_edit_node(actor, profile, node):
        raise PermissionError("没有权限退回该节点。")
    if not str(notes or "").strip():
        raise ValidationError("请填写退回原因。")
    if node.status == FlowNode.Status.PENDING:
        raise ValidationError("尚未开始的节点不能退回。")
    node.status = FlowNode.Status.RETURNED
    node.notes = str(notes).strip()[:4000]
    node.completed_at = None
    node.completed_by = None
    node.save(update_fields=("status", "notes", "completed_at", "completed_by", "updated_at"))
    FlowNode.objects.filter(target_type=node.target_type, target_id=node.target_id,
                            position__gt=node.position).update(status=FlowNode.Status.PENDING, completed_at=None,
                                                               completed_by=None)
    target = find_target(node.target_type, node.target_id)
    if target is not None and hasattr(target, "status"):
        target.status = FlowStatus.IN_PROGRESS
        target.save(update_fields=("status", "updated_at"))
        notify(getattr(target, "owner", None) or getattr(getattr(target, "project", None), "lead", None), actor, "stage",
               f"{target_title(target)} 的节点「{node.name}」被退回", target_link(node.target_type, node.target_id))
    log_activity(actor, "node_returned", node.target_type, node.target_id, f"退回节点「{node.name}」：{node.notes[:160]}",
                 {"node": node.pk})
    return node


@transaction.atomic
def add_comment(target_type, target_id, author, body):
    body = str(body or "").strip()
    if not body:
        raise ValidationError("评论内容不能为空。")
    if len(body) > 3000:
        raise ValidationError("评论内容不能超过 3000 个字符。")
    target = find_target(target_type, target_id)
    if target is None:
        raise ValidationError("评论对象不存在。")
    comment = Comment.objects.create(target_type=target_type, target_id=target_id, author=author, body=body)
    title = target_title(target)
    link = target_link(target_type, target_id)
    recipients = set()
    for match in re.findall(r"@([A-Za-z0-9_.-]+)", body):
        user = get_user_model().objects.filter(username__iexact=match, is_active=True).first()
        if user:
            recipients.add(user.pk)
    owner = getattr(target, "owner", None) or getattr(getattr(target, "project", None), "lead", None)
    if owner:
        recipients.add(owner.pk)
    recipients.discard(author.pk)
    for user in get_user_model().objects.filter(pk__in=recipients, is_active=True):
        notify(user, author, "comment", f"{author.first_name or author.get_username()} 在《{title}》评论：{body[:80]}", link)
    log_activity(author, "comment", target_type, target_id, f"评论《{title}》", {"comment": comment.pk})
    return comment
