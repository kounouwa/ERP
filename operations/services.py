from decimal import Decimal, ROUND_HALF_UP
from types import SimpleNamespace

from django.db.models import Q, Sum

from .models import ActionLog, Cost, Project, Review, Role

CENT = Decimal("0.01")
ADMIN_ROLE = "admin"


def profile_for(user):
    return getattr(user, "erp_profile", None) if user.is_authenticated else None


def access_profile(user):
    if user.is_authenticated and user.is_superuser:
        return SimpleNamespace(role=ADMIN_ROLE)
    return profile_for(user)


def resource_scope(department):
    return Q(author__erp_profile__department=department) | Q(
        author__is_superuser=True, author__erp_profile__isnull=True, project__department=department,
    )


def projects_for(user, profile):
    if profile.role == Role.LEAD:
        return Project.objects.filter(Q(lead=user) | Q(alternate=user))
    if profile.role == Role.MEMBER:
        return Project.objects.filter(members=user)
    if profile.role == Role.RESOURCE:
        if not profile.department:
            return Project.objects.none()
        return Project.objects.filter(Q(department=profile.department) |
                                      Q(entries__author__erp_profile__department=profile.department)).distinct()
    return Project.objects.all()


def review_lines(entry, user, profile, prior_reviews):
    if entry.author_id == user.pk or entry.posted:
        return []
    if any(log.actor_id == user.pk and log.details.get("decision") == Review.APPROVED for log in prior_reviews):
        return []
    if profile.role == ADMIN_ROLE:
        return [line for line in ("project_review", "resource_review") if getattr(entry, line) == Review.PENDING]
    if profile.role == Role.LEAD and user.pk == (
        entry.project.alternate_id if entry.project.lead_id == entry.author_id else entry.project.lead_id
    ):
        return ["project_review"] if entry.project_review == Review.PENDING else []
    if (profile.role == Role.RESOURCE and profile.department
            and profile.department == entry_department(entry)):
        return ["resource_review"] if entry.resource_review == Review.PENDING else []
    return []


def entry_department(entry):
    profile = profile_for(entry.author)
    if profile:
        return profile.department
    return entry.project.department if entry.author.is_superuser else None


def entry_review_logs(entries):
    logs = {}
    for action in ActionLog.objects.filter(action__in=("review", "revise"),
            target__in=[f"entry:{entry.pk}" for entry in entries]).order_by("pk"):
        events = logs.setdefault(action.target, ([], []))
        if action.action == "revise":
            events[1].clear()
        else:
            events[0].append(action.details)
            events[1].append(action)
    return logs


def approved(entry):
    return entry.project_review == entry.resource_review == Review.APPROVED


def money(value):
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def split_amount(amount, weights):
    # Largest remainder in integer cents; project id breaks ties deterministically.
    cents = int(amount / CENT)
    total = sum(weights.values())
    shares = {key: divmod(cents * weight, total) for key, weight in weights.items()}
    remaining = cents - sum(base for base, _ in shares.values())
    ranked = sorted(shares, key=lambda key: (-shares[key][1], key))
    extras = set(ranked[:remaining])
    return {key: (base + (key in extras)) * CENT for key, (base, _) in shares.items()}


def totals(project_ids):
    by_project = {pk: dict(labor=Decimal(0), expense=Decimal(0), allocated=Decimal(0)) for pk in project_ids}
    records = Cost.objects.filter(project_id__in=project_ids).values("project_id", "kind").annotate(total=Sum("amount"))
    for row in records:
        by_project[row["project_id"]][row["kind"]] = row["total"]
    return by_project
