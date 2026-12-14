from .models import FinancialVersion


def person(user):
    if user is None:
        return None
    profile = getattr(user, "erp_profile", None)
    return {"id": user.pk, "account": user.get_username(), "name": user.first_name or user.get_username(),
            "department": profile.department if profile else "", "role": profile.role if profile else ""}


def project_data(project):
    return {"id": project.pk, "code": project.code, "name": project.name, "department": project.department,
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
    return record("budget", budget, action, actor, {
        "project": project_data(budget.project), "amount": budget.amount, "note": budget.note,
        "frozen": budget.frozen, "created_at": budget.created_at,
    }, budget.project_id)


def track_entry(entry, action, actor, **context):
    return record("entry", entry, action, actor, {
        "project": project_data(entry.project), "author": person(entry.author),
        "day": entry.day, "stage": entry.stage, "task": entry.task, "description": entry.description,
        "minutes": entry.minutes, "expense": entry.expense, "resource_note": entry.resource_note,
        "project_review": entry.project_review, "resource_review": entry.resource_review, "posted": entry.posted,
        **context,
    }, entry.project_id)


def track_cost(cost, actor, source_version, **basis):
    return record("cost", cost, "recognized", actor, {
        "project": project_data(cost.project), "category": cost.kind, "amount": cost.amount,
        "entry_id": cost.entry_id, "allocation_id": cost.allocation_id,
        "source_version_id": source_version.pk, "basis": basis,
    }, cost.project_id)
