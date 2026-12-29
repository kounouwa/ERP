from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import JsonResponse
from django.utils import timezone
from django.utils.dateparse import parse_date

from .allocation import rule_payload, rule_settings
from .models import (
    ActionLog, AllocationRule, Company, CostCenter, Department, DepartmentAuthorization,
    EmployeeAppointment, ExpenseCategory, FinalAccount, ManagementScope, Position, Project,
    ProjectAssignment, ProjectStage, ProjectTask, Role, StaffProfile, StaffRate, SystemParameter,
)
from .services import (
    ADMIN_ROLE, allows_rates, authorized_departments, covers, employee_appointment, employee_company,
    projects_for, review_departments, scope_company, visible_rates,
)
from .versions import project_data, record


def failure(message, status=400):
    return JsonResponse({"error": message}, status=status)


def iso_date(value, field):
    result = parse_date(value) if isinstance(value, str) else None
    if result is None:
        raise ValueError(f"{field}格式无效。")
    return result


def get_id(data, key, required=False):
    value = data.get(key)
    if value in (None, "") and not required:
        return None
    if type(value) is not int or value <= 0:
        raise ValueError(f"{key}编号无效。")
    return value


def get_user(user_id):
    if not user_id:
        return None
    return get_user_model().objects.select_related("erp_profile").filter(pk=user_id).first()


def serializer_person(user):
    profile = getattr(user, "erp_profile", None)
    appointment = employee_appointment(user, timezone.localdate())
    current = appointment if appointment and not appointment.legacy else None
    return {
        "id": user.pk, "profileId": profile.pk if profile else None,
        "username": user.get_username(), "name": user.first_name or user.get_username(),
        "role": profile.role if profile else "", "company": current.company_id if current else scope_company(profile),
        "department": current.department_id if current else getattr(profile, "home_department_id", None),
        "position": current.position_id if current else getattr(profile, "position_id", None),
        "costCenter": current.cost_center_id if current else getattr(profile, "cost_center_id", None),
        "employeeCode": profile.employee_code if profile else "",
        "active": bool(user.is_active and (profile.active if profile else False)),
        "canViewRates": profile.can_view_rates if profile else False,
        "canViewPersonAmounts": profile.can_view_person_amounts if profile else False,
    }


def organization_data(user, profile):
    admin = profile.role == ADMIN_ROLE
    company_id = scope_company(profile)
    if admin:
        department_ids = None
    elif profile.role == Role.FINANCE:
        department_ids = Department.objects.filter(company_id=company_id).values_list("pk", flat=True) if company_id else []
    else:
        department_ids = authorized_departments(profile)
    companies = Company.objects.all() if admin else Company.objects.filter(pk=company_id)
    departments = (Department.objects.select_related("company", "parent") if admin else
                   Department.objects.select_related("company", "parent").filter(pk__in=department_ids or []))
    staff = StaffProfile.objects.select_related("user", "company", "home_department", "position")
    appointments = EmployeeAppointment.objects.select_related("user", "department", "position").order_by(
        "user_id", "-starts_on", "-pk")
    projects = Project.objects.select_related("company", "owner_department", "lead", "alternate")
    assignments = ProjectAssignment.objects.select_related("project", "user").order_by(
        "project_id", "role", "starts_on")
    if not admin:
        if profile.role == Role.FINANCE:
            current = EmployeeAppointment.objects.filter(company_id=company_id, is_primary=True, legacy=False).filter(
                covers(timezone.localdate())).values("user_id")
            staff = staff.filter(Q(user_id__in=current) | Q(company_id=company_id,
                user__appointments__isnull=True)).distinct() if company_id else staff.none()
            appointments = appointments.filter(company_id=company_id) if company_id else appointments.none()
        else:
            staff = staff.filter(Q(home_department_id__in=department_ids or []) |
                                 Q(user__appointments__department_id__in=department_ids or [])).distinct()
            appointments = appointments.filter(department_id__in=department_ids or [])
        projects = projects.filter(pk__in=projects_for(user, profile).values("pk"))
        assignments = (assignments.filter(project_id__in=projects.values("pk")) if profile.role == Role.FINANCE else
                       assignments.filter(project_id__in=projects.values("pk"), user_id__in=staff.values("user_id")))
    department_scopes = DepartmentAuthorization.objects.select_related("profile__user", "department")
    management_scopes = ManagementScope.objects.select_related("profile__user", "company", "department")
    if not admin:
        department_scopes = department_scopes.filter(profile=profile)
        management_scopes = management_scopes.filter(profile=profile)
    parameters = SystemParameter.objects.all() if admin else SystemParameter.objects.none()
    centers = CostCenter.objects.all()
    expense_categories = ExpenseCategory.objects.all()
    if not admin:
        centers = centers.filter(company_id=company_id) if company_id else centers.none()
        expense_categories = expense_categories.filter(company_id=company_id) if company_id else expense_categories.none()
    department_items = list(departments)
    department_by_id = {item.pk: item for item in department_items}
    children = {}
    for item in department_items:
        children.setdefault(item.parent_id if item.parent_id in department_by_id else None, []).append(item)
    stack = [(item, 0) for item in reversed(children.get(None, []))]
    department_rows, seen = [], set()
    while stack or len(seen) < len(department_items):
        item, level = stack.pop() if stack else (next(item for item in department_items if item.pk not in seen), 0)
        if item.pk in seen:
            continue
        seen.add(item.pk)
        department_rows.append({"id": item.pk, "company": item.company_id,
            "companyName": item.company.name if item.company_id else "待确认公司",
            "parent": item.parent_id if item.parent_id in department_by_id else None,
            "parentName": item.parent.name if item.parent_id in department_by_id else "—",
            "code": item.code, "treeName": f"{'　' * level}{'↳ ' if level else ''}{item.name}",
            "name": item.name, "level": level, "legacy": item.legacy, "active": item.active})
        stack.extend((child, level + 1) for child in reversed(children.get(item.pk, [])))
    rates = visible_rates(user, profile)
    stages = ProjectStage.objects.all()
    tasks = ProjectTask.objects.all()
    rules = AllocationRule.objects.select_related("department")
    if not admin:
        stages = stages.filter(Q(project_id__in=projects.values("pk")) |
                               Q(project__isnull=True, company_id=company_id) |
                               Q(project__isnull=True, company__isnull=True))
        tasks = tasks.filter(stage_id__in=stages.values("pk")).filter(Q(project__isnull=True) |
                                                                   Q(project_id__in=projects.values("pk")))
        rules = rules.filter(department__company_id=company_id) if profile.role == Role.FINANCE and company_id else rules.none()
    return JsonResponse({
        "companies": list(companies.values("id", "code", "name", "active")),
        "defaultCompanyId": default_organization_company(companies),
        "departments": department_rows,
        "positions": list(Position.objects.values("id", "code", "name", "active")),
        "costCenters": list(centers.values("id", "company_id", "department_id", "code", "name", "active")),
        "expenseCategories": list(expense_categories.values("id", "company_id", "code", "name", "active")),
        "staff": [serializer_person(item.user) for item in staff],
        "accounts": [{"id": account.pk, "name": account.first_name or account.get_username(),
                      "username": account.get_username(), "profileId": getattr(getattr(account, "erp_profile", None), "pk", None)}
                     for account in get_user_model().objects.filter(is_active=True).select_related("erp_profile")]
        if admin else [],
        "appointments": [{"id": item.pk, "user": item.user_id, "userName": item.user.first_name or item.user.get_username(),
                          "company": item.company_id, "department": item.department_id,
                          "departmentName": item.department.name, "position": item.position_id,
                          "positionName": item.position.name if item.position_id else "",
                          "costCenter": item.cost_center_id, "startsOn": item.starts_on,
                          "endsOn": item.ends_on, "primary": item.is_primary, "legacy": item.legacy}
                         for item in appointments],
        "departmentScopes": [{"id": item.pk, "profileId": item.profile_id,
                              "profileName": item.profile.user.first_name or item.profile.user.get_username(),
                              "department": item.department_id, "departmentName": item.department.name,
                              "canReview": item.can_review, "canViewPeople": item.can_view_people,
                              "canDelete": admin}
                             for item in department_scopes],
        "managementScopes": [{"id": item.pk, "profileId": item.profile_id,
                              "profileName": item.profile.user.first_name or item.profile.user.get_username(),
                              "company": item.company_id, "companyName": item.company.name,
                              "department": item.department_id,
                              "departmentName": item.department.name if item.department_id else "全公司",
                              "canDelete": admin}
                             for item in management_scopes],
        "projects": [{"id": item.pk, "code": item.code, "name": item.name, "company": item.company_id,
                      "department": item.owner_department_id, "departmentName": item.owner_department.name
                      if item.owner_department_id else item.department,
                      "ownershipConfirmed": item.ownership_confirmed, "phase": item.phase,
                      "closed": hasattr(item, "final_account"),
                      "lead": item.lead_id, "leadName": item.lead.first_name or item.lead.get_username(),
                      "alternate": item.alternate_id, "description": item.description, "archived": item.archived,
                      "costCenter": item.cost_center_id,
                      "members": [member.pk for member in item.members.all()] if admin else []}
                     for item in (projects.select_related("final_account").prefetch_related("members") if admin else
                                  projects.select_related("final_account"))],
        "assignments": [{"id": item.pk, "project": item.project_id, "projectName": item.project.name,
                         "user": item.user_id, "userName": item.user.first_name or item.user.get_username(),
                         "role": item.role, "startsOn": item.starts_on, "endsOn": item.ends_on,
                         "legacy": item.legacy}
                        for item in assignments],
        "stages": list(stages.values("id", "project_id", "company_id", "name", "sort_order", "active")),
        "tasks": list(tasks.values("id", "project_id", "stage_id", "name", "active")),
        "rates": [{"id": rate.pk, "userName": rate.user.first_name or rate.user.get_username(),
                   "companyName": rate.company.name if rate.company_id else "待确认公司",
                   "startsOn": rate.starts_on, "endsOn": rate.ends_on,
                   "hourly_rate": rate.hourly_rate, "currency": rate.currency}
                  for rate in rates.select_related("user", "company")],
        "allocationRules": [rule_payload(item) for item in rules.order_by("department_id", "code")],
        "roles": list(Role.choices),
        "parameters": list(parameters.values("id", "key", "label", "value", "updated_at")),
    })


def log(user, action, target, details=None):
    ActionLog.objects.create(actor=user, action=action, target=target, details=details or {})


DEFAULT_ORGANIZATION_COMPANY = 'WDERP 本机演示公司'


def default_organization_company(companies):
    return companies.filter(name=DEFAULT_ORGANIZATION_COMPANY, active=True).values_list('pk', flat=True).first()


def preserve_number(item, data, field='code', key='code'):
    existing = getattr(item, field)
    number = str(data.get(key, existing) or '').strip()
    if item.pk and existing and number != existing:
        raise ValueError('已有编号不能更改。')
    setattr(item, field, number)


def save_company(data, user):
    company_id = get_id(data, "id")
    company = Company.objects.filter(pk=company_id).first() if company_id else Company()
    if company_id and not company:
        raise ValueError("公司不存在。")
    preserve_number(company, data)
    company.name = str(data.get("name", "")).strip()
    company.active = bool(data.get("active", True))
    if not company.code or not company.name:
        raise ValueError("公司编号和名称不能为空。")
    company.full_clean()
    company.save()
    log(user, "organization", f"company:{company.pk}", {"code": company.code, "name": company.name})
    return {"id": company.pk, "code": company.code}


def save_department(data, user):
    department_id = get_id(data, "id")
    department = Department.objects.filter(pk=department_id).first() if department_id else Department()
    if department_id and not department:
        raise ValueError("部门不存在。")
    company = Company.objects.select_for_update().filter(pk=get_id(data, "company", True), active=True).first()
    if not company:
        raise ValueError("请选择启用的公司。")
    if department.legacy:
        raise ValueError("请建立正式部门，并在相应项目或任职中确认归属。")
    if department.company_id and department.company_id != company.pk:
        raise ValueError("既有部门所属公司不能变更。")
    parent_id = get_id(data, "parent")
    parent = Department.objects.filter(pk=parent_id, company=company).first() if parent_id else None
    if parent_id and not parent:
        raise ValueError("上级部门必须属于同一公司。")
    visited = {department.pk}
    ancestor = parent
    while ancestor:
        if ancestor.pk in visited:
            raise ValueError("上级部门不能是本部门或其下级部门。")
        visited.add(ancestor.pk)
        ancestor = ancestor.parent
    department.company = company
    department.parent = parent
    preserve_number(department, data)
    department.name = str(data.get("name", "")).strip()
    department.legacy = False
    department.active = bool(data.get("active", True))
    if not department.code or not department.name:
        raise ValueError("部门编号和名称不能为空。")
    department.full_clean()
    department.save()
    log(user, "organization", f"department:{department.pk}", {"code": department.code, "name": department.name})
    return {"id": department.pk, "code": department.code}


def save_position(data, user):
    position_id = get_id(data, "id")
    position = Position.objects.filter(pk=position_id).first() if position_id else Position()
    if position_id and not position:
        raise ValueError("岗位不存在。")
    preserve_number(position, data)
    position.name = str(data.get("name", "")).strip()
    position.active = bool(data.get("active", True))
    if not position.code or not position.name:
        raise ValueError("岗位编号和名称不能为空。")
    position.full_clean()
    position.save()
    log(user, "organization", f"position:{position.pk}", {"code": position.code, "name": position.name})
    return {"id": position.pk, "code": position.code}


def save_cost_center(data, user):
    center_id = get_id(data, "id")
    center = CostCenter.objects.filter(pk=center_id).first() if center_id else CostCenter()
    if center_id and not center:
        raise ValueError("成本中心不存在。")
    company = Company.objects.filter(pk=get_id(data, "company", True)).first()
    department_id = get_id(data, "department")
    department = Department.objects.filter(pk=department_id, company=company).first() if department_id else None
    if not company or (department_id and not department) or (center.company_id and center.company_id != company.pk):
        raise ValueError("成本中心的公司或部门无效。")
    center.company = company
    center.department = department
    preserve_number(center, data)
    center.name = str(data.get("name", "")).strip()
    center.active = bool(data.get("active", True))
    if not center.code or not center.name:
        raise ValueError("成本中心编号和名称不能为空。")
    center.full_clean()
    center.save()
    log(user, "organization", f"cost-center:{center.pk}", {"code": center.code})
    return {"id": center.pk, "code": center.code}


def save_expense_category(data, user):
    category_id = get_id(data, "id")
    category = ExpenseCategory.objects.filter(pk=category_id).first() if category_id else ExpenseCategory()
    if category_id and not category:
        raise ValueError("费用类别不存在。")
    category.company = Company.objects.filter(pk=get_id(data, "company", True)).first()
    preserve_number(category, data)
    category.name = str(data.get("name", "")).strip()
    category.active = bool(data.get("active", True))
    if not category.company or not category.code or not category.name:
        raise ValueError("费用类别的公司、编号和名称不能为空。")
    if category_id and ExpenseCategory.objects.filter(pk=category_id).exclude(company=category.company).exists():
        raise ValueError("既有费用类别的所属公司不能变更。")
    category.full_clean()
    category.save()
    log(user, "configuration", f"expense-category:{category.pk}", {"code": category.code})
    return {"id": category.pk, "code": category.code}


def save_parameter(data, user):
    key = data.get("key")
    value = data.get("value")
    if key == "project_delegate_review_enabled" and type(value) is bool:
        label = "项目代理人可独立承担项目线审批"
    elif key == "budget_warning_percent" and type(value) is int and 1 <= value <= 100:
        label = "预算预警执行比例（%）"
    elif key == "monthly_margin_warning_percent" and (value is None or type(value) is int and 0 <= value <= 100):
        label = "月度预算毛利率警戒线（%）"
    elif key == "entry_daily_minutes_limit" and type(value) is int and 60 <= value <= 1440:
        label = "单人单日工时上限（分钟）"
    elif key in ("monthly_plan_min_total", "monthly_plan_max_total") and (
            value is None or type(value) in (int, float) and 0 <= value < 10**12):
        label = "月成本计划建议下限（元）" if key == "monthly_plan_min_total" else "月成本计划建议上限（元）"
    else:
        raise ValueError("当前系统参数无效。")
    parameter, _ = SystemParameter.objects.update_or_create(key=key, defaults={
        "label": label, "value": value, "updated_by": user,
    })
    log(user, "configuration", f"parameter:{key}", {"value": value})
    return {"id": parameter.pk}


def save_staff(data, user):
    user_id = get_id(data, "user", True)
    staff_user = get_user(user_id)
    if not staff_user:
        raise ValueError("登录账号不存在。")
    get_user_model().objects.select_for_update().get(pk=staff_user.pk)
    profile, _ = StaffProfile.objects.get_or_create(user=staff_user, defaults={"role": Role.MEMBER})
    role = data.get("role")
    if not isinstance(role, str) or role not in Role.values:
        raise ValueError("员工角色无效。")
    company_id = get_id(data, "company")
    company = Company.objects.filter(pk=company_id, active=True).first() if company_id else None
    if company_id and not company:
        raise ValueError("请选择启用的公司。")
    department_id = get_id(data, "department")
    department = Department.objects.filter(pk=department_id, company=company, legacy=False).first() if department_id else None
    position_id = get_id(data, "position")
    position = Position.objects.filter(pk=position_id, active=True).first() if position_id else None
    center_id = get_id(data, "costCenter")
    center = CostCenter.objects.filter(pk=center_id, company=company, active=True).first() if center_id else None
    if department_id and not department:
        raise ValueError("员工主部门必须属于所属公司且已确认。")
    current = employee_appointment(staff_user, timezone.localdate())
    if current and not current.legacy:
        if (current.company_id, current.department_id) != (company_id, department_id):
            raise ValueError("员工调动请新增有效期任职记录。")
        if (current.position_id, current.cost_center_id) != (position_id, center_id):
            raise ValueError("请通过任职记录维护当前岗位和成本中心。")
    if position_id and not position or center_id and not center:
        raise ValueError("岗位或成本中心无效。")
    profile.role = role
    profile.company = company
    profile.home_department = department
    profile.position = position
    profile.cost_center = center
    profile.department = department.name[:80] if department else profile.department
    preserve_number(profile, data, 'employee_code', 'employeeCode')
    if profile.employee_code and 'employeeCode' in data and StaffProfile.objects.filter(
            employee_code__iexact=profile.employee_code).exclude(pk=profile.pk).exists():
        raise ValueError('员工编号已存在。')
    profile.active = bool(data.get("active", True))
    profile.can_view_rates = bool(data.get("canViewRates", False))
    profile.can_view_person_amounts = bool(data.get("canViewPersonAmounts", False))
    if staff_user.is_superuser and not profile.active:
        raise ValueError("请在账号管理维护超级管理员的状态。")
    profile.full_clean()
    profile.save()
    staff_user.is_active = profile.active
    staff_user.save(update_fields=("is_active",))
    if department and not EmployeeAppointment.objects.filter(user=staff_user, is_primary=True).exists():
        EmployeeAppointment.objects.create(user=staff_user, company=company, department=department,
            position=position, cost_center=center, starts_on=timezone.localdate(), is_primary=True)
    log(user, "organization", f"staff:{profile.pk}", {"role": profile.role, "company": company.pk if company else None})
    return {"id": profile.pk, "code": profile.employee_code}


def save_appointment(data, user):
    appointment_id = get_id(data, "id")
    item = EmployeeAppointment.objects.filter(pk=appointment_id).first() if appointment_id else EmployeeAppointment()
    if appointment_id and not item:
        raise ValueError("任职记录不存在。")
    employee = get_user(get_id(data, "user", True))
    department = Department.objects.filter(pk=get_id(data, "department", True), legacy=False, active=True).select_related("company").first()
    starts_on = iso_date(data.get("startsOn"), "生效日期")
    ends_on = iso_date(data.get("endsOn"), "失效日期") if data.get("endsOn") else None
    if not employee or not getattr(employee, "erp_profile", None) or not department or not department.company_id:
        raise ValueError("员工或已确认部门不存在。")
    if ends_on and starts_on > ends_on:
        raise ValueError("生效日期必须早于或等于失效日期。")
    primary = bool(data.get("primary", True))
    get_user_model().objects.select_for_update().get(pk=employee.pk)
    if appointment_id and (item.user_id != employee.pk or not item.legacy and (
            item.department_id != department.pk or item.starts_on != starts_on or item.is_primary != primary)):
        raise ValueError("员工、部门、生效日期及主任职的变更请新增任职记录。")
    position_id = get_id(data, "position")
    center_id = get_id(data, "costCenter")
    if position_id and not Position.objects.filter(pk=position_id, active=True).exists():
        raise ValueError("请选择启用的岗位。")
    if center_id and not CostCenter.objects.filter(pk=center_id, company=department.company, active=True).filter(
            Q(department__isnull=True) | Q(department=department)).exists():
        raise ValueError("成本中心须属于任职公司及部门。")
    ended_appointments = []
    if primary:
        overlap = EmployeeAppointment.objects.filter(user=employee, is_primary=True).exclude(pk=item.pk or 0)
        overlap = overlap.filter(Q(ends_on__isnull=True) | Q(ends_on__gte=starts_on))
        if ends_on:
            overlap = overlap.filter(starts_on__lte=ends_on)
        for previous in overlap:
            if previous.starts_on >= starts_on:
                raise ValueError("主部门任职有效期不能重叠，请先处理较新的任职记录。")
            previous.ends_on = starts_on - timedelta(days=1)
            previous.save(update_fields=("ends_on",))
            ended_appointments.append(previous.pk)
    item.user = employee
    item.company = department.company
    item.department = department
    item.position_id = position_id
    item.cost_center_id = center_id
    item.starts_on = starts_on
    item.ends_on = ends_on
    item.is_primary = primary
    item.legacy = False
    item.save()
    current = employee_appointment(employee, timezone.localdate())
    if current and not current.legacy:
        profile = employee.erp_profile
        profile.company_id = current.company_id
        profile.home_department_id = current.department_id
        profile.department = current.department.name[:80]
        profile.position_id = current.position_id
        profile.cost_center_id = current.cost_center_id
        profile.save(update_fields=("company", "home_department", "department", "position", "cost_center"))
    log(user, "organization", f"appointment:{item.pk}", {"user": employee.pk, "department": department.pk,
        "company": department.company_id, "starts_on": starts_on.isoformat(),
        "ends_on": ends_on.isoformat() if ends_on else None, "primary": primary})
    if ended_appointments:
        log(user, "organization", f"appointments:{employee.pk}", {"ended": ended_appointments})
    return {"id": item.pk}


def save_project(data, user):
    project_id = get_id(data, "id")
    project = Project.objects.select_for_update().filter(pk=project_id).first() if project_id else Project()
    if project_id and not project:
        raise ValueError("项目不存在。")
    closed = bool(project_id and FinalAccount.objects.filter(project=project).exists())
    if closed and project.ownership_confirmed:
        raise ValueError("已决算项目锁定，不能修改项目归属。")
    company = Company.objects.filter(pk=get_id(data, "company", True), active=True).first()
    department = Department.objects.filter(pk=get_id(data, "department", True), company=company,
                                           active=True, legacy=False).first()
    lead = get_user(get_id(data, "lead", True))
    alternate = get_user(get_id(data, "alternate"))
    if not company or not department or not lead:
        raise ValueError("公司、主责部门和项目负责人必须有效。")
    today = timezone.localdate()
    previous_lead_id, previous_delegate_id = project.lead_id, project.alternate_id
    if project.company_id and project.company_id != company.pk:
        raise ValueError("已有项目的公司不能变更。")
    lead_profile = getattr(lead, "erp_profile", None)
    if not closed and (not lead_profile or lead_profile.role != Role.LEAD or not lead.is_active or not lead_profile.active
                       or employee_company(lead, today) != company.pk):
        raise ValueError("项目负责人必须是同公司项目负责人账号。")
    if not closed and alternate and (not getattr(alternate, "erp_profile", None) or alternate.erp_profile.role != Role.LEAD
                      or not alternate.is_active or not alternate.erp_profile.active
                      or employee_company(alternate, today) != company.pk or alternate.pk == lead.pk):
        raise ValueError("代理审核人必须是另一名同公司的项目负责人。")
    new_code = str(data.get('code', project.code) or '').strip()
    if project_id and new_code != project.code:
        raise ValueError('已有项目编号不能更改。')
    project.code = new_code
    project.name = str(data.get("name", "")).strip()
    project.company = company
    project.owner_department = department
    project.department = department.name[:80]
    project.ownership_confirmed = True
    project.lead = lead
    project.alternate = alternate
    project.phase = str(data.get("phase", "")).strip()[:80]
    project.description = str(data.get("description") or "").strip()
    cost_center_id = get_id(data, "costCenter")
    cost_center = CostCenter.objects.filter(pk=cost_center_id, company=company, active=True).first() if cost_center_id else None
    if cost_center_id and not cost_center:
        raise ValueError("项目成本中心必须属于同一公司。")
    project.cost_center = cost_center
    project.archived = bool(data.get("archived", False))
    if not project.code or not project.name:
        raise ValueError("项目编号和名称不能为空。")
    if closed:
        previous = Project.objects.get(pk=project.pk)
        if any(getattr(project, field) != getattr(previous, field) for field in (
                "code", "name", "lead_id", "alternate_id", "phase", "description", "cost_center_id", "archived")):
            raise ValueError("已决算的历史项目仅可确认公司与主责部门。")
        project.save(update_fields=("company", "owner_department", "department", "ownership_confirmed"))
        record("project", project, "confirm_ownership", user, project_data(project), project.pk)
        log(user, "project", f"project:{project.pk}", {"ownership_confirmed": True})
        return {"id": project.pk}
    project.full_clean()
    project.save()
    if not project.assignments.filter(role=ProjectAssignment.LEAD, legacy=False).exists() or previous_lead_id != lead.pk:
        assign_current_role(project, lead, ProjectAssignment.LEAD, today)
    if not project.assignments.filter(role=ProjectAssignment.DELEGATE, legacy=False).exists() or previous_delegate_id != project.alternate_id:
        assign_current_role(project, alternate, ProjectAssignment.DELEGATE, today, previous_id=previous_delegate_id)
    if "members" in data:
        update_project_members(project, data["members"], today)
    assignment = project_data(project)
    assignment["member_ids"] = list(project.members.order_by("pk").values_list("pk", flat=True))
    record("project", project, "assignment", user, assignment, project.pk)
    log(user, "project", f"project:{project.pk}", {"code": project.code})
    return {"id": project.pk, "code": project.code}


def update_project_members(project, member_ids, today):
    if not isinstance(member_ids, list) or any(type(member_id) is not int or member_id <= 0 for member_id in member_ids):
        raise ValueError("项目成员列表无效。")
    members = list(get_user_model().objects.filter(pk__in=member_ids, is_active=True,
                                                 erp_profile__active=True).select_related("erp_profile"))
    if len(members) != len(set(member_ids)) or any(employee_company(member, today) != project.company_id for member in members):
        raise ValueError("所有项目成员必须是同公司在职员工。")
    existing = ProjectAssignment.objects.filter(project=project, role=ProjectAssignment.MEMBER)
    for item in existing.filter(covers(today)).exclude(user_id__in=member_ids):
        item.ends_on = max(item.starts_on, today - timedelta(days=1))
        item.save(update_fields=("ends_on",))
    for member in members:
        for item in existing.filter(user=member, legacy=True).filter(covers(today)):
            item.ends_on = max(item.starts_on, today - timedelta(days=1))
            item.save(update_fields=("ends_on",))
        confirmed = existing.filter(user=member, legacy=False)
        if not confirmed.filter(covers(today)).exists():
            future = confirmed.filter(starts_on__gt=today).order_by("starts_on").first()
            confirmed.create(project=project, user=member, role=ProjectAssignment.MEMBER, starts_on=today,
                             ends_on=future.starts_on - timedelta(days=1) if future else None)
    project.members.set(members)


def assign_current_role(project, employee, role, today, previous_id=None):
    assignments = ProjectAssignment.objects.filter(project=project, role=role)
    if role == ProjectAssignment.DELEGATE:
        assignments = assignments.filter(user_id__in=[pk for pk in (previous_id, employee.pk if employee else None) if pk])
    if employee and assignments.filter(user=employee, legacy=False).filter(covers(today)).exists():
        return
    for assignment in assignments.filter(covers(today)):
        if not assignment.legacy and assignment.starts_on == today:
            raise ValueError("今天已存在有效的项目任职。请在项目任职中维护下一任职的日期。")
        assignment.ends_on = max(assignment.starts_on, today - timedelta(days=1))
        assignment.save(update_fields=("ends_on",))
    if employee:
        future_assignments = assignments.filter(starts_on__gt=today, legacy=False)
        if role == ProjectAssignment.DELEGATE:
            future_assignments = future_assignments.filter(user=employee)
        future = future_assignments.order_by("starts_on").first()
        ProjectAssignment.objects.create(project=project, user=employee, role=role, starts_on=today,
                                         ends_on=future.starts_on - timedelta(days=1) if future else None)


def save_assignment(data, user):
    assignment_id = get_id(data, "id")
    project = Project.objects.select_for_update().filter(pk=get_id(data, "project", True)).first()
    item = ProjectAssignment.objects.select_for_update().filter(pk=assignment_id).first() if assignment_id else ProjectAssignment()
    if assignment_id and not item:
        raise ValueError("项目分派不存在。")
    employee = get_user(get_id(data, "user", True))
    role = data.get("role")
    starts_on = iso_date(data.get("startsOn"), "生效日期")
    ends_on = iso_date(data.get("endsOn"), "失效日期") if data.get("endsOn") else None
    if (not project or not employee or not getattr(employee, "erp_profile", None)
            or not isinstance(role, str) or role not in dict(ProjectAssignment.ROLES)):
        raise ValueError("项目、员工或项目角色无效。")
    if not project.ownership_confirmed or not project.company_id or project.company_id != employee_company(employee, starts_on):
        raise ValueError("项目成员必须属于同一公司。")
    if assignment_id and (item.project_id != project.pk or item.user_id != employee.pk or item.role != role or
                          (not item.legacy and item.starts_on != starts_on)):
        raise ValueError("项目、员工、角色或生效日的变更请新增分派。")
    if role in ("lead", "delegate") and employee.erp_profile.role != Role.LEAD:
        raise ValueError("项目负责人和代理审核人必须分配负责人角色。")
    if ends_on and starts_on > ends_on:
        raise ValueError("生效日期必须早于或等于失效日期。")
    existing = ProjectAssignment.objects.filter(project=project).exclude(pk=item.pk or 0)
    conflict_roles = Q(role=role, user=employee)
    if role == ProjectAssignment.LEAD:
        conflict_roles |= Q(role=ProjectAssignment.LEAD) | Q(role=ProjectAssignment.DELEGATE, user=employee)
    elif role == ProjectAssignment.DELEGATE:
        conflict_roles |= Q(role=ProjectAssignment.LEAD, user=employee)
    overlapping = existing.filter(conflict_roles).filter(Q(ends_on__isnull=True) | Q(ends_on__gte=starts_on))
    if ends_on:
        overlapping = overlapping.filter(starts_on__lte=ends_on)
    for previous in overlapping:
        if (previous.legacy or role == ProjectAssignment.LEAD and previous.role == ProjectAssignment.LEAD
                and previous.ends_on is None) and previous.starts_on < starts_on:
            previous.ends_on = starts_on - timedelta(days=1)
            previous.save(update_fields=("ends_on",))
        else:
            raise ValueError("项目任职有效期与现有角色冲突。请先维护已有记录的到期日。")
    item.project = project
    item.user = employee
    item.role = role
    item.starts_on = starts_on
    item.ends_on = ends_on
    item.legacy = False
    item.save()
    if role == "member":
        project.members.add(employee)
    elif item.starts_on <= timezone.localdate() and (item.ends_on is None or item.ends_on >= timezone.localdate()):
        field = "lead" if role == ProjectAssignment.LEAD else "alternate"
        setattr(project, field, employee)
        project.save(update_fields=(field,))
    details = {"id": item.pk, "project": project.pk, "user": employee.pk, "role": role,
               "starts_on": starts_on.isoformat(), "ends_on": ends_on.isoformat() if ends_on else None}
    record("project", project, "assignment", user, {**project_data(project), "change": details}, project.pk)
    log(user, "project", f"assignment:{item.pk}", details)
    return {"id": item.pk}


def save_project_stage(data, user):
    stage_id = get_id(data, "id")
    item = ProjectStage.objects.filter(pk=stage_id).first() if stage_id else ProjectStage()
    if stage_id and not item:
        raise ValueError("阶段不存在。")
    project_id = get_id(data, "project")
    company_id = get_id(data, "company")
    project = Project.objects.filter(pk=project_id).first() if project_id else None
    company = Company.objects.filter(pk=company_id).first() if company_id else None
    if project_id and not project or company_id and not company or project and company and project.company_id != company.pk:
        raise ValueError("阶段关联项目或公司无效。")
    item.project = project
    item.company = project.company if project else company
    item.name = str(data.get("name", "")).strip()
    item.sort_order = data.get("sortOrder") or 0
    if type(item.sort_order) is not int or not 0 <= item.sort_order <= 32767:
        raise ValueError("排序须为 0 至 32767 之间的整数。")
    item.active = bool(data.get("active", True))
    if not item.name:
        raise ValueError("阶段名称不能为空。")
    item.full_clean()
    item.save()
    log(user, "configuration", f"stage:{item.pk}", {"name": item.name})
    return {"id": item.pk}


def save_project_task(data, user):
    task_id = get_id(data, "id")
    item = ProjectTask.objects.filter(pk=task_id).first() if task_id else ProjectTask()
    if task_id and not item:
        raise ValueError("任务不存在。")
    stage = ProjectStage.objects.filter(pk=get_id(data, "stage", True), active=True).first()
    project_id = get_id(data, "project")
    project = Project.objects.filter(pk=project_id).first() if project_id else None
    if not stage or project_id and not project or stage.project_id and project_id and project_id != stage.project_id:
        raise ValueError("任务阶段或项目无效。")
    if project and stage.company_id and project.company_id != stage.company_id:
        raise ValueError("任务和所属阶段须在同一公司。")
    item.stage = stage
    item.project = stage.project if stage.project_id else project
    item.name = str(data.get("name", "")).strip()
    item.active = bool(data.get("active", True))
    if not item.name:
        raise ValueError("任务名称不能为空。")
    item.full_clean()
    item.save()
    log(user, "configuration", f"task:{item.pk}", {"name": item.name})
    return {"id": item.pk}


def save_department_scope(data, user):
    profile = StaffProfile.objects.filter(pk=get_id(data, "profile", True), role=Role.RESOURCE).first()
    department = Department.objects.filter(pk=get_id(data, "department", True), legacy=False).first()
    if not profile or not department or not department.company_id or employee_company(profile.user, timezone.localdate()) != department.company_id:
        raise ValueError("部门负责人或授权部门无效。")
    DepartmentAuthorization.objects.update_or_create(profile=profile, department=department, defaults={
        "can_review": bool(data.get("canReview", True)), "can_view_people": bool(data.get("canViewPeople", True)),
    })
    log(user, "authorization", f"department:{department.pk}", {"profile": profile.pk})
    return {"id": department.pk, "code": department.code}


def save_management_scope(data, user):
    profile = StaffProfile.objects.filter(pk=get_id(data, "profile", True), role=Role.MANAGEMENT).first()
    company = Company.objects.filter(pk=get_id(data, "company", True)).first()
    department_id = get_id(data, "department")
    department = Department.objects.filter(pk=department_id, company=company, legacy=False).first() if department_id else None
    if not profile or not company or department_id and not department:
        raise ValueError("管理层、公司或部门范围无效。")
    StaffProfile.objects.select_for_update().get(pk=profile.pk)
    grant = ManagementScope.objects.filter(profile=profile, company=company, department=department).first()
    if grant is None:
        grant = ManagementScope.objects.create(profile=profile, company=company, department=department)
    log(user, "authorization", f"management:{grant.pk}", {"profile": profile.pk, "company": company.pk})
    return {"id": grant.pk}


def save_rate(data, user, profile):
    if profile.role not in (Role.FINANCE, ADMIN_ROLE) or not allows_rates(profile):
        raise PermissionError("当前账号没有费率维护权限。")
    employee = get_user(get_id(data, "user", True))
    starts_on = iso_date(data.get("startsOn"), "生效日期")
    ends_on = iso_date(data.get("endsOn"), "失效日期") if data.get("endsOn") else None
    try:
        hourly_rate = Decimal(str(data.get("hourlyRate")))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError("小时费率无效。")
    if not employee or not getattr(employee, "erp_profile", None) or not hourly_rate.is_finite() or hourly_rate < 0 or hourly_rate >= 10**8:
        raise ValueError("员工或小时费率无效。")
    if hourly_rate != hourly_rate.quantize(Decimal("0.0001")):
        raise ValueError("小时费率最多支持四位小数。")
    if ends_on and starts_on > ends_on:
        raise ValueError("生效日期必须早于或等于失效日期。")
    get_user_model().objects.select_for_update().get(pk=employee.pk)
    company_id = employee_company(employee, starts_on)
    if not company_id:
        raise ValueError("请先维护员工在费率生效日的有效任职。")
    if profile.role != ADMIN_ROLE and company_id != scope_company(profile):
        raise PermissionError("只能维护本公司人员费率。")
    overlap = StaffRate.objects.filter(user=employee, company_id=company_id).filter(
        Q(ends_on__isnull=True) | Q(ends_on__gte=starts_on))
    if ends_on:
        overlap = overlap.filter(starts_on__lte=ends_on)
    for previous in overlap:
        if previous.ends_on is not None or previous.starts_on >= starts_on:
            raise ValueError("该人员费率有效期不能重叠。")
        if employee.erp_entries.filter(project__company_id=company_id, posted=True, day__gte=starts_on).exists():
            raise ValueError("新费率不能覆盖已经入账的发生日期。")
        previous.ends_on = starts_on - timedelta(days=1)
        previous.save(update_fields=("ends_on",))
        record_rate(previous, employee, user, "expired")
    item = StaffRate.objects.create(user=employee, company_id=company_id, starts_on=starts_on,
                                    ends_on=ends_on, hourly_rate=hourly_rate, created_by=user)
    record_rate(item, employee, user, "created")
    log(user, "rate", f"rate:{item.pk}", {"user": employee.pk, "starts_on": starts_on.isoformat()})
    return {"id": item.pk}


def record_rate(item, employee, user, action):
    record("rate", item, action, user, {
        "user_id": employee.pk, "user": employee.first_name or employee.get_username(),
        "starts_on": item.starts_on, "ends_on": item.ends_on, "hourly_rate": item.hourly_rate,
        "currency": item.currency, "company_id": item.company_id,
    })


def save_allocation_rule(data, user, profile):
    if profile.role not in (Role.FINANCE, ADMIN_ROLE):
        raise PermissionError("只有财务可维护分摊规则。")
    department = Department.objects.select_for_update().filter(pk=get_id(data, "department", True), active=True,
                                                               legacy=False, company__isnull=False).first()
    if department is None:
        raise ValueError("请选择已确认的成本池部门。")
    if profile.role != ADMIN_ROLE and department.company_id != scope_company(profile):
        raise PermissionError("只能维护本公司的分摊规则。")
    rule_id = get_id(data, "id")
    rule = AllocationRule.objects.select_for_update().filter(pk=rule_id, department=department).first() if rule_id else AllocationRule(department=department)
    if rule is None:
        raise ValueError("规则不存在或成本池部门已改变。")
    preserve_number(rule, data)
    rule.name = str(data.get("name") or "").strip()
    rule.method, rule.weights, rule.beneficiary_ids = rule_settings(data.get("method"), data.get("weights"),
                                                                 data.get("beneficiaries") or [], department)
    rule.starts_on = iso_date(data.get("startsOn"), "生效日期") if data.get("startsOn") else None
    rule.ends_on = iso_date(data.get("endsOn"), "失效日期") if data.get("endsOn") else None
    if rule.starts_on and rule.ends_on and rule.ends_on < rule.starts_on:
        raise ValueError("失效日期不得早于生效日期。")
    rule.active = bool(data.get("active", True))
    rule.full_clean()
    rule.save()
    version = record("allocation_rule", rule, "updated" if rule_id else "created", user, rule_payload(rule))
    log(user, "configuration", f"allocation-rule:{rule.pk}", {"version_id": version.pk})
    return {"id": rule.pk, "code": rule.code, "versionId": version.pk}


def revoke_department_scope(data, user):
    scope = DepartmentAuthorization.objects.filter(pk=get_id(data, "id", True)).first()
    if not scope:
        raise ValueError("部门授权不存在。")
    scope_id, profile_id, department_id = scope.pk, scope.profile_id, scope.department_id
    scope.delete()
    log(user, "authorization", f"department:{department_id}", {"revoked_profile": profile_id})
    return {"id": scope_id}


def revoke_management_scope(data, user):
    scope = ManagementScope.objects.filter(pk=get_id(data, "id", True)).first()
    if not scope:
        raise ValueError("管理范围不存在。")
    scope_id, profile_id, company_id, department_id = scope.pk, scope.profile_id, scope.company_id, scope.department_id
    scope.delete()
    log(user, "authorization", f"management:{company_id}:{department_id or 'all'}",
        {"revoked_profile": profile_id})
    return {"id": scope_id}


MUTATIONS = {
    "company": save_company,
    "department": save_department,
    "position": save_position,
    "cost-center": save_cost_center,
    "expense-category": save_expense_category,
    "parameter": save_parameter,
    "staff": save_staff,
    "appointment": save_appointment,
    "project": save_project,
    "assignment": save_assignment,
    "stage": save_project_stage,
    "task": save_project_task,
    "department-scope": save_department_scope,
    "management-scope": save_management_scope,
    "revoke-department-scope": revoke_department_scope,
    "revoke-management-scope": revoke_management_scope,
}


def mutate(action, request_user, profile, data):
    finance_handlers = {"rate": save_rate, "allocation-rule": save_allocation_rule}
    if profile.role != ADMIN_ROLE and action not in finance_handlers:
        return failure("只有系统管理员可以维护组织、项目分派和授权配置。", 403)
    handler = MUTATIONS.get(action) or finance_handlers.get(action)
    if handler is None:
        return failure("配置操作不存在。", 404)
    try:
        with transaction.atomic():
            result = handler(data, request_user, profile) if action in finance_handlers else handler(data, request_user)
    except PermissionError as exc:
        return failure(str(exc), 403)
    except ValidationError as exc:
        return failure(" ".join(exc.messages), 422)
    except ValueError as exc:
        return failure(str(exc), 422)
    except IntegrityError:
        return failure("编号或名称已存在，或该记录仍被业务数据引用。", 409)
    return JsonResponse(result, status=201)
