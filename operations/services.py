from decimal import Decimal, ROUND_HALF_UP
from types import SimpleNamespace

from django.db.models import Count, Exists, OuterRef, Q, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone

from .models import (
    ActionLog, Cost, EmployeeAppointment, Entry, ManagementScope, Project,
    ProjectAssignment, Review, Role, StaffRate, SystemParameter,
)

CENT = Decimal("0.01")
ADMIN_ROLE = "admin"
DAILY_LIMIT_RULE = "entry_daily_minutes_limit"
DEFAULT_DAILY_MINUTES = 1440


def profile_for(user):
    return getattr(user, "erp_profile", None) if user.is_authenticated else None


def access_profile(user):
    if user.is_authenticated and user.is_superuser:
        return SimpleNamespace(role=ADMIN_ROLE)
    profile = profile_for(user)
    if profile and profile.active:
        profile.effective_company_id = employee_company(user, timezone.localdate())
        return profile
    return None


def scope_company(profile):
    return getattr(profile, "effective_company_id", getattr(profile, "company_id", None))


def covers(day):
    return Q(starts_on__lte=day) & (Q(ends_on__isnull=True) | Q(ends_on__gte=day))


def applicable_staff_rates(user, day, company_id, department_company_id):
    applicable = StaffRate.objects.filter(user=user).filter(covers(day)).order_by("pk")
    rates = list(applicable.filter(company_id=company_id)[:2])
    if not rates and department_company_id is not None and department_company_id == company_id:
        rates = list(applicable.filter(company__isnull=True)[:2])
    return rates


def employee_appointment(user, day):
    return (EmployeeAppointment.objects.filter(user=user, is_primary=True).filter(covers(day))
            .select_related("department").order_by("-starts_on", "-pk").first())


def employee_company(user, day):
    appointment = employee_appointment(user, day)
    if appointment and not appointment.legacy and not appointment.department.legacy:
        return appointment.company_id
    profile = profile_for(user)
    if profile and not user.appointments.filter(is_primary=True).exists():
        return profile.company_id
    return None


def effective_department(user, day):
    appointment = employee_appointment(user, day)
    if appointment and not appointment.legacy and not appointment.department.legacy:
        return appointment.department
    profile = profile_for(user)
    if (profile and profile.home_department_id and not profile.home_department.legacy
            and not user.appointments.filter(is_primary=True).exists()):
        return profile.home_department
    return None


def allows_rates(profile):
    return profile.role == ADMIN_ROLE or bool(getattr(profile, "can_view_rates", False))


def allows_person_amounts(profile):
    return profile.role == ADMIN_ROLE or bool(getattr(profile, "can_view_person_amounts", False))


def allows_labor_basis(profile):
    return allows_rates(profile) and allows_person_amounts(profile)


def restricts_labor_hours(profile):
    return allows_rates(profile) != allows_person_amounts(profile)


def visible_rates(user, profile):
    rates = StaffRate.objects.all()
    if profile.role == ADMIN_ROLE:
        return rates
    company_id = scope_company(profile)
    if not company_id or not allows_rates(profile):
        return rates.none()
    rates = rates.filter(company_id=company_id)
    if profile.role == Role.FINANCE:
        return rates
    if profile.role == Role.RESOURCE:
        departments = authorized_departments(profile)
        return rates.filter(Q(user=user) | Q(user__appointments__department_id__in=departments) |
                            Q(user__erp_profile__home_department_id__in=departments)).distinct()
    if profile.role == Role.LEAD:
        projects = led_projects(user, profile)
        return rates.filter(Q(user=user) | Q(user__project_assignments__project__in=projects) |
                            Q(user__erp_entries__project__in=projects)).distinct()
    return rates.filter(user=user)


def authorized_departments(profile):
    if profile.role != Role.RESOURCE or not scope_company(profile):
        return []
    return list(profile.department_authorizations.filter(department__legacy=False, can_view_people=True,
                                                           department__company_id=scope_company(profile))
                .values_list("department_id", flat=True))


def review_departments(profile):
    if getattr(profile, "role", None) != Role.RESOURCE or not scope_company(profile):
        return []
    return list(profile.department_authorizations.filter(department__legacy=False, can_review=True,
                                                           department__company_id=scope_company(profile))
                .values_list("department_id", flat=True))


def project_delegate_review_enabled():
    setting = SystemParameter.objects.filter(key="project_delegate_review_enabled").first()
    return setting.value if setting and isinstance(setting.value, bool) else True


def budget_warning_percent():
    value = SystemParameter.objects.filter(key="budget_warning_percent").values_list("value", flat=True).first()
    return value if type(value) is int and 1 <= value <= 100 else 100


def daily_minutes_limit():
    value = SystemParameter.objects.filter(key=DAILY_LIMIT_RULE).values_list("value", flat=True).first()
    return value if type(value) is int and 60 <= value <= 1440 else DEFAULT_DAILY_MINUTES


def entry_day_total(author_id, day, exclude_entry_id=None):
    rows = Entry.objects.filter(author_id=author_id, day=day, withdrawn=False)
    if exclude_entry_id:
        rows = rows.exclude(pk=exclude_entry_id)
    return sum((entry_minutes(minutes, imported) for minutes, imported in
                rows.values_list("minutes", "imported_hours")), Decimal(0))


def entry_day_totals(entries):
    totals = {}
    for entry in entries:
        key = (entry.author_id, entry.day)
        totals[key] = totals.get(key, Decimal(0)) + entry_minutes(entry.minutes, entry.imported_hours)
    return totals


def daily_limit_error(used_minutes, proposed_minutes, limit=None):
    limit = daily_minutes_limit() if limit is None else limit
    total = used_minutes + proposed_minutes
    if total <= limit:
        return None
    return (f"该人员当日累计工时将达到 {total / 60:.2f} 小时，超过每日上限 {limit / 60:.2f} 小时"
            f"（已填 {used_minutes / 60:.2f} 小时，本次 {proposed_minutes / 60:.2f} 小时）。"
            "请调整日期或工时；按人员+日期跨项目统一计算。")


def active_assignments(user, roles, day, include_legacy=False):
    assignments = ProjectAssignment.objects.filter(user=user, role__in=roles).filter(covers(day))
    return assignments if include_legacy else assignments.filter(legacy=False)


def project_roles(user, project, day):
    roles = set(active_assignments(user, dict(ProjectAssignment.ROLES), day)
                .filter(project=project).values_list("role", flat=True))
    if roles or project.assignments.exists():
        return roles
    # Projects created through the original Django interface may still use the legacy columns.
    if project.lead_id == user.pk:
        roles.add(ProjectAssignment.LEAD)
    if project.alternate_id == user.pk:
        roles.add(ProjectAssignment.DELEGATE)
    if project.members.filter(pk=user.pk).exists():
        roles.add(ProjectAssignment.MEMBER)
    return roles


def can_review_project(project, user, day, delegate_enabled=None):
    if (not project.company_id or not project.ownership_confirmed
            or employee_company(user, day) != project.company_id):
        return False
    if delegate_enabled is None:
        delegate_enabled = project_delegate_review_enabled()
    roles = project_roles(user, project, day)
    return ProjectAssignment.LEAD in roles or (ProjectAssignment.DELEGATE in roles and delegate_enabled)


def assigned_projects(user, profile, roles, include_legacy=False):
    ids = active_assignments(user, roles, timezone.localdate(), include_legacy).values("project_id")
    match = Q(pk__in=ids)
    legacy = Q()
    if ProjectAssignment.LEAD in roles:
        legacy |= Q(lead=user)
    if ProjectAssignment.DELEGATE in roles:
        legacy |= Q(alternate=user)
    if ProjectAssignment.MEMBER in roles:
        legacy |= Q(members=user)
    company_id = scope_company(profile)
    return Project.objects.filter(match | (Q(assignments__isnull=True) & legacy)).filter(
        Q(company_id=company_id) | Q(company__isnull=True),
    ).distinct()


def led_projects(user, profile):
    return assigned_projects(user, profile, (ProjectAssignment.LEAD, ProjectAssignment.DELEGATE))


def financial_projects(user, profile):
    if profile.role == Role.LEAD:
        return led_projects(user, profile)
    if profile.role in (Role.FINANCE, Role.MANAGEMENT, ADMIN_ROLE):
        return projects_for(user, profile)
    return Project.objects.none()


def projects_for(user, profile):
    if profile.role == ADMIN_ROLE:
        return Project.objects.all()
    if profile.role == Role.FINANCE:
        company_id = scope_company(profile)
        return Project.objects.filter(company_id=company_id) if company_id else Project.objects.none()
    if profile.role == Role.RESOURCE:
        departments = set(authorized_departments(profile)) | set(review_departments(profile))
        assigned = assigned_projects(user, profile, dict(ProjectAssignment.ROLES)).values("pk")
        return Project.objects.filter(Q(pk__in=assigned) | Q(owner_department_id__in=departments) |
                                      Q(entries__department_at_occurrence_id__in=departments)).distinct()
    if profile.role == Role.MANAGEMENT:
        scopes = ManagementScope.objects.filter(profile=profile)
        company_ids = scopes.values("company_id")
        departments = scopes.filter(department__isnull=False).values("department_id")
        company_wide = scopes.filter(department__isnull=True).values("company_id")
        return Project.objects.filter(Q(company_id__in=company_ids) &
            (Q(company_id__in=company_wide) | Q(owner_department_id__in=departments))).distinct()
    return assigned_projects(user, profile, dict(ProjectAssignment.ROLES), include_legacy=True)


def entries_for(user, profile):
    entries = Entry.objects.filter(withdrawn=False)
    if profile.role == ADMIN_ROLE:
        return entries
    if profile.role == Role.MANAGEMENT:
        return entries.none()
    if profile.role == Role.FINANCE and scope_company(profile):
        return entries.filter(Q(project__company_id=scope_company(profile)) | Q(author=user))
    led = financial_projects(user, profile).values("pk")
    review_roles = [ProjectAssignment.LEAD]
    if project_delegate_review_enabled():
        review_roles.append(ProjectAssignment.DELEGATE)
    previous = active_assignments(user, review_roles, OuterRef("day")).filter(project_id=OuterRef("project_id"))
    company_id = scope_company(profile)
    match = Q(author=user) | Q(project_id__in=led)
    if profile.role == Role.LEAD and company_id:
        match |= Q(Exists(previous), project__company_id=company_id, posted=False,
                   project_review=Review.PENDING)
    if profile.role == Role.RESOURCE:
        match |= Q(department_at_occurrence_id__in=authorized_departments(profile))
        match |= Q(department_at_occurrence_id__in=review_departments(profile),
                   ownership_confirmed=True, posted=False, resource_review=Review.PENDING)
    return entries.filter(match).filter(withdrawn=False)


def review_lines(entry, user, profile, prior_reviews, delegate_enabled=None):
    if (entry.author_id == user.pk or entry.posted
            or Review.RETURNED in (entry.project_review, entry.resource_review)):
        return []
    if any(log.actor_id == user.pk and log.details.get("decision") == Review.APPROVED for log in prior_reviews):
        return []
    lines = []
    company_id = employee_company(user, timezone.localdate()) if profile.role == ADMIN_ROLE else scope_company(profile)
    if (entry.project_review == Review.PENDING and profile.role in (Role.LEAD, ADMIN_ROLE)
            and entry.project.company_id == company_id
            and can_review_project(entry.project, user, entry.day, delegate_enabled)):
        lines.append("project_review")
    department_profile = profile_for(user) if profile.role == ADMIN_ROLE else profile
    if (entry.resource_review == Review.PENDING and entry.ownership_confirmed
            and requires_resource_review(entry)
            and entry.department_at_occurrence_id in review_departments(department_profile)):
        lines.append("resource_review")
    return lines


def entry_review_logs(entries):
    logs = {}
    for action in ActionLog.objects.filter(action__in=("review", "revise"),
            target__in=[f"entry:{entry.pk}" for entry in entries]).select_related("actor").order_by("pk"):
        events = logs.setdefault(action.target, ([], []))
        if action.action == "revise":
            events[1].clear()
        else:
            events[0].append({**action.details, "actor": action.actor.first_name or action.actor.get_username(),
                              "at": action.created_at})
            events[1].append(action)
    return logs


def requires_resource_review(entry):
    """The project lead is the single approver when the work stays in the owning department.

    Cross-department work keeps the department cost-pool review as a second, parallel
    approval. Legacy unowned rows and rows explicitly returned by a department reviewer
    remain on the two-line path so a previously raised return cannot be bypassed.
    """
    if entry.resource_review == Review.RETURNED:
        return True
    if not (entry.ownership_confirmed and entry.department_at_occurrence_id
            and entry.project.owner_department_id and entry.project.ownership_confirmed):
        return True
    return entry.department_at_occurrence_id != entry.project.owner_department_id


def approvals_complete(project_review, resource_review, ownership_confirmed, department_id, owner_department_id,
                       project_ownership_confirmed=True):
    if project_review != Review.APPROVED:
        return False
    resource_required = (
        resource_review == Review.RETURNED or not (
            ownership_confirmed and department_id and owner_department_id and project_ownership_confirmed
            and department_id == owner_department_id
        )
    )
    return resource_review == Review.APPROVED if resource_required else True


def approved(entry):
    return approvals_complete(entry.project_review, entry.resource_review, entry.ownership_confirmed,
                              entry.department_at_occurrence_id, entry.project.owner_department_id,
                              entry.project.ownership_confirmed)


def money(value):
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def entry_minutes(minutes, imported_hours):
    return imported_hours * 60 if imported_hours is not None else Decimal(minutes)


def split_amount(amount, weights):
    # Largest remainder in integer cents; project id breaks ties deterministically.
    cents = int(amount / CENT)
    total = sum(weights.values())
    shares = {key: divmod(cents * weight, total) for key, weight in weights.items()}
    remaining = int(cents - sum(base for base, _ in shares.values()))
    ranked = sorted(shares, key=lambda key: (-shares[key][1], key))
    extras = set(ranked[:remaining])
    return {key: (base + (key in extras)) * CENT for key, (base, _) in shares.items()}


def totals(project_ids):
    by_project = {pk: dict(labor=Decimal(0), expense=Decimal(0), allocated=Decimal(0)) for pk in project_ids}
    records = Cost.objects.filter(project_id__in=project_ids).values("project_id", "kind").annotate(total=Sum("amount"))
    for row in records:
        by_project[row["project_id"]][row["kind"]] = row["total"]
    return by_project


def contributor_counts(project_ids):
    return dict(Cost.objects.filter(project_id__in=project_ids, person__isnull=False,
        kind__in=("labor", "expense")).order_by().values_list("project_id")
        .annotate(people=Count("person_id", distinct=True)))


def restricted_labor_projects(project_ids, profile):
    if allows_person_amounts(profile):
        return set()
    # Date and department are independently filterable. Apply the decision to
    # the whole project so subtracting overlapping report scopes cannot expose
    # a labor amount from an individually identifiable slice.
    labor = (Cost.objects.filter(project_id__in=project_ids, kind="labor").order_by()
             .annotate(worker=Coalesce("person_id", "entry__author_id"))
             .values("project_id", "occurred_on", "department_id", "worker")
             .annotate(amount_total=Sum("amount")).exclude(amount_total=0))
    cells = {}
    for row in labor:
        key = row["project_id"], row["occurred_on"], row["department_id"]
        people = cells.setdefault(key, set())
        if row["worker"] is not None:
            people.add(row["worker"])
    return {project_id for (project_id, _, _), people in cells.items() if len(people) < 2}


def can_publish_project_actual(profile, total, contributors):
    if profile.role != Role.LEAD or allows_person_amounts(profile):
        return True
    return total == 0 or contributors > 1
