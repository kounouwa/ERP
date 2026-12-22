from .models import FinancialVersion
from .services import effective_department


def person(user, day=None):
    if user is None:
        return None
    profile = getattr(user, "erp_profile", None)
    department = effective_department(user, day) if day else None
    if not department and profile and profile.home_department_id and not profile.home_department.legacy:
        department = profile.home_department
    return {"id": user.pk, "account": user.get_username(), "name": user.first_name or user.get_username(),
            "department": department.name if department else (profile.department if profile else ""),
            "department_id": department.pk if department else None,
            "role": profile.role if profile else ""}


def project_data(project):
    department = project.owner_department.name if project.owner_department_id else project.department
    return {"id": project.pk, "code": project.code, "name": project.name, "department": department,
            "department_id": project.owner_department_id, "company_id": project.company_id,
            "ownership_confirmed": project.ownership_confirmed, "phase": project.phase,
            "lead": person(project.lead), "alternate": person(project.alternate)}


def record(kind, item, action, actor, payload, project_id=None):
    previous = latest(kind, item.pk)
    return FinancialVersion.objects.create(
        kind=kind, source_id=item.pk, number=previous.number + 1 if previous else 1,
        action=action, actor=person(actor), project_id=project_id, payload=payload,
    )


def latest(kind, pk):
    return FinancialVersion.objects.filter(kind=kind, source_id=pk).order_by("-number").first()


def latest_refs(kind, ids):
    # Keep the newest version id for each source in a single query.
    from django.db.models import Max

    return dict(FinancialVersion.objects.filter(kind=kind, source_id__in=ids).order_by()
                .values_list("source_id").annotate(ref=Max("id")))


def track_budget(budget, action, actor):
    from .monthly import lines_snapshot

    lines = lines_snapshot(budget)
    return record("budget", budget, action, actor, {
        "project": project_data(budget.project), "amount": budget.amount, "note": budget.note,
        "frozen": budget.frozen, "frozen_at": budget.frozen_at, "created_at": budget.created_at,
        "adjusts_id": budget.adjusts_id, "revises_id": budget.revises_id,
        "returned_reason": budget.returned_reason,
        **({"monthly_lines": lines} if lines else {}),
    }, budget.project_id)


def track_entry(entry, action, actor, **context):
    author = person(entry.author, entry.day)
    author.update(department=entry.department_snapshot, department_id=entry.department_at_occurrence_id)
    return record("entry", entry, action, actor, {
        "project": project_data(entry.project), "author": author,
        "day": entry.day, "stage": entry.stage, "task": entry.task, "description": entry.description,
        "department_id": entry.department_at_occurrence_id, "department": entry.department_snapshot,
        "ownership_confirmed": entry.ownership_confirmed,
        "minutes": entry.minutes, "expense": entry.expense, "expense_category": entry.expense_category,
        "imported_hours": entry.imported_hours,
        "resource_note": entry.resource_note,
        "project_review": entry.project_review, "resource_review": entry.resource_review, "posted": entry.posted,
        **context,
    }, entry.project_id)


def track_cost(cost, actor, source_version, **basis):
    return record("cost", cost, "recognized", actor, {
        "project": project_data(cost.project), "category": cost.kind, "amount": cost.amount,
        "entry_id": cost.entry_id, "allocation_id": cost.allocation_id,
        "source_version_id": source_version.pk, "person_id": cost.person_id,
        "department_id": cost.department_id, "company_id": cost.company_id, "occurred_on": cost.occurred_on,
        "basis": basis,
    }, cost.project_id)
