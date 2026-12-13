from decimal import Decimal, ROUND_HALF_UP

from django.db.models import Q, Sum

from .models import Cost, Project, Review, Role

CENT = Decimal("0.01")


def profile_for(user):
    return getattr(user, "erp_profile", None) if user.is_authenticated else None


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


def can_review(entry, user, profile):
    if entry.author_id == user.pk or entry.posted:
        return None
    if profile.role == Role.LEAD and user.pk == (
        entry.project.alternate_id if entry.project.lead_id == entry.author_id else entry.project.lead_id
    ):
        return "project_review"
    if profile.role == Role.RESOURCE and profile.department and profile.department == getattr(
        profile_for(entry.author), "department", None
    ):
        return "resource_review"
    return None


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
