from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.db.models import Q
from django.http import JsonResponse
from django.utils import timezone
from django.utils.crypto import salted_hmac

from . import monthly
from .locking import lock_project, serialize_sqlite_write
from .models import Budget, FinalAccount, FinancialVersion, MarginAlertReview, ProjectAssignment, Role
from .services import ADMIN_ROLE, project_roles
from .versions import latest, track_budget
from .views import business_view, error, event, parse


def version_token(basis):
    return salted_hmac('erp-monthly-close', DjangoJSONEncoder(sort_keys=True).encode(basis)).hexdigest()


def scope(user, profile):
    return monthly.project_scope(user, profile).select_related('lead')


def budget_allowed(project):
    return (monthly.project_ready(project) and not project.archived and
            not FinalAccount.objects.filter(project=project).exists())


def relevant_month(project, month):
    return ((not project.starts_on or project.starts_on.replace(day=1) <= month) and
            (not project.ends_on or month <= project.ends_on.replace(day=1)))


def parse_month(value, default):
    return monthly.month_value(value) if value is not None else default


def append_task(tasks, project, month, section, label, reason):
    tasks.append({'project': project.pk, 'code': project.code, 'name': project.name,
                  'month': monthly.month_key(month), 'section': section, 'label': label, 'reason': reason})


@business_view('GET')
def tasks(request, profile):
    if profile.role not in monthly.ROLES:
        return error('当前角色没有月度项目工作权限。', 403)
    current = timezone.localdate().replace(day=1)
    try:
        selected = parse_month(request.GET.get('month'), current)
    except ValueError:
        return error('月份格式无效。', 422)
    close_month = selected if selected < current else monthly.previous_month(current)
    projects = scope(request.user, profile).filter(ownership_confirmed=True, company__isnull=False,
                                                    owner_department__isnull=False).order_by('code')
    if profile.role != Role.MANAGEMENT:
        projects = projects.filter(Q(starts_on__isnull=True) | Q(starts_on__year__lte=selected.year))
    queue, options = [], []
    rule = monthly.margin_rule()
    for project in projects:
        frozen, draft, returned = monthly.budget_state(project)
        alert_basis, selected_plan = monthly.month_baseline(project, selected) if frozen else (None, None)
        alert = monthly.alert_for(project, selected, alert_basis, selected_plan, rule)
        if profile.role == Role.MANAGEMENT:
            if alert is None:
                continue
            options.append({'id': project.pk, 'code': project.code, 'name': project.name})
            if not alert['confirmed']:
                reason = '负责人已反馈，待确认沟通' if alert['feedback'] else '等待负责人反馈，随后确认沟通'
                append_task(queue, project, selected, 'alert', '跟进预算毛利预警', reason)
            continue
        options.append({'id': project.pk, 'code': project.code, 'name': project.name})
        if budget_allowed(project):
            if profile.role == Role.LEAD and relevant_month(project, selected) and (not selected_plan or draft or returned):
                if draft and monthly.submitted(draft):
                    pass
                else:
                    label = '修改退回预算' if returned and not draft else '继续编制月度预算' if draft else '编制月度预算'
                    append_task(queue, project, selected, 'budget', label, '填写月度收支并提交财务审核')
            if profile.role in monthly.FINANCE and draft and monthly.submitted(draft):
                append_task(queue, project, selected, 'budget', '审核月度预算', '核对收支和变更原因后冻结或退回')
        if profile.role == Role.LEAD and alert and not alert['feedback']:
            append_task(queue, project, selected, 'alert', '反馈毛利预警', '说明原因、应对措施及沟通安排')
        close_basis, close_plan = monthly.month_baseline(project, close_month) if frozen else (None, None)
        if close_plan is not None:
            _, counts, _, review, blocked = monthly.account_state(project, profile, close_month, close_basis, close_plan)
            status = review['status']
            if profile.role == Role.LEAD and status not in ('submitted', 'confirmed'):
                reason = '请先协调待审记录或核对发生日期' if blocked else '核对当月实际并提交差额原因'
                append_task(queue, project, close_month, 'final', '准备月度决算', reason)
            if profile.role in monthly.FINANCE and status != 'confirmed':
                if status == 'submitted' and not blocked:
                    append_task(queue, project, close_month, 'final', '审核月度决算', '核对差额说明与已入账依据')
                elif blocked:
                    append_task(queue, project, close_month, 'final', '核对月末待处理记录',
                                f"可入账投入 {counts['readyToPost']} 项，待确认收入凭据 {counts['pendingRevenue']} 项")
    return JsonResponse({'month': monthly.month_key(selected), 'closeMonth': monthly.month_key(close_month),
                         'tasks': queue, 'projects': options, 'threshold': rule.value if rule else None})


@business_view('GET')
def detail(request, profile, project_id):
    if profile.role not in monthly.ROLES:
        return error('当前角色没有月度项目工作权限。', 403)
    project = scope(request.user, profile).filter(pk=project_id).first()
    if project is None or not monthly.project_ready(project):
        return error('项目不在当前授权范围内。', 403)
    try:
        month = parse_month(request.GET.get('month'), timezone.localdate().replace(day=1))
    except ValueError:
        return error('月份格式无效。', 422)
    frozen, draft, returned = monthly.budget_state(project)
    period_budget, plan = monthly.month_baseline(project, month) if frozen else (None, None)
    if profile.role == Role.MANAGEMENT:
        alert = monthly.alert_for(project, month, period_budget, plan, monthly.margin_rule())
        if alert is None:
            return error('当前月份没有可查看的毛利预警。', 403)
        return JsonResponse({'project': {key: getattr(project, 'pk' if key == 'id' else key)
                                         for key in ('id', 'code', 'name')}, 'month': monthly.month_key(month),
                             'alert': alert, 'comparison': {'budget': {'margin': plan['margin'], 'gross': plan['gross']}}})
    actual, counts, basis, review, blocked = monthly.account_state(project, profile, month, period_budget, plan)
    alert = monthly.alert_for(project, month, period_budget, plan, monthly.margin_rule())
    budget_token = monthly.budget_token(frozen, draft, returned)
    is_submitted = bool(draft and monthly.submitted(draft))
    editable = budget_allowed(project)
    original = (draft and draft.lines.order_by('pk').first().updated_by_id)
    can_save = bool(editable and profile.role in (Role.LEAD, ADMIN_ROLE) and not is_submitted
                    and (not draft or original == request.user.pk or profile.role == ADMIN_ROLE))
    can_decide_budget = bool(editable and profile.role in monthly.FINANCE and is_submitted and original != request.user.pk)
    can_decide_final = (not blocked and profile.role in monthly.FINANCE and review['status'] == 'submitted')
    estimates = project.monthly_plans.filter(month=month, active=True, actual=False).first()
    estimate = None
    if estimates and profile.role in monthly.FINANCE:
        estimate = monthly.figures(None, estimates.labor_cost, estimates.direct_cost, estimates.allocated_cost)
    annual_baseline = bool(frozen and not frozen.lines.exists())
    return JsonResponse({'project': monthly.project_data(project), 'month': monthly.month_key(month),
        'suggestedMonths': monthly.month_suggestions(project, month), 'frozen': monthly.budget_info(frozen),
        'draft': monthly.budget_info(draft) if profile.role == Role.LEAD or is_submitted or profile.role == ADMIN_ROLE else None,
        'returned': monthly.budget_info(returned) if profile.role in (Role.LEAD, ADMIN_ROLE) else None,
        'budgetToken': budget_token, 'budgetSubmitted': is_submitted, 'canSaveBudget': can_save,
        'canGenerateBaseline': bool(budget_allowed(project) and annual_baseline and not draft and not returned and
                                    profile.role in (Role.LEAD, Role.FINANCE, ADMIN_ROLE)),
        'canReviewBudget': can_decide_budget, 'alert': alert, 'projectClosed': FinalAccount.objects.filter(project=project).exists(),
        'comparison': {'budget': plan, 'budgetId': period_budget.pk if period_budget else None,
            'actual': actual, 'counts': counts, 'estimate': estimate,
            'blocked': blocked, 'monthEnded': month < timezone.localdate().replace(day=1),
            'token': version_token(basis), 'review': review,
            'canSubmit': not blocked and profile.role == Role.LEAD and review['status'] in ('draft', 'stale', 'returned', 'submitted'),
            'canDecide': can_decide_final}})


def budget_write(request, profile, project, action, data):
    user = request.user
    if profile.role not in (Role.LEAD, ADMIN_ROLE):
        return error('只有项目负责人可编制并提交预算。', 403)
    if profile.role == Role.LEAD and ProjectAssignment.LEAD not in project_roles(user, project, timezone.localdate()):
        return error('项目负责人分派已经变更。', 403)
    if not budget_allowed(project):
        return error('项目预算当前不能变更。', 409)
    frozen, draft, returned = monthly.budget_state(project)
    if data.get('token') != monthly.budget_token(frozen, draft, returned):
        return error('预算已更新，请刷新后重试。', 409)
    if draft:
        if monthly.submitted(draft):
            return error('预算已提交，等待财务审核。', 409)
        if profile.role != ADMIN_ROLE and draft.lines.order_by('pk').first().updated_by_id != user.pk:
            return error('只能编辑本人编制的草稿。', 403)
    if action == 'submit-budget':
        if not draft:
            return error('请先保存预算草稿。', 409)
        version = track_budget(draft, 'monthly_submitted', user)
        event(user, 'monthly_budget_submit', f'budget:{draft.pk}', {'version': version.pk})
        return JsonResponse({'id': draft.pk, 'version': version.pk})
    try:
        lines, total = monthly.prepare_lines(project, data.get('lines'))
    except ValueError as exc:
        return error(str(exc), 422)
    note = data.get('note')
    if not isinstance(note, str) or not note.strip() or len(note) > 255:
        return error('请填写不超过 255 字的预算编制或调整说明。', 422)
    base = returned or frozen
    if base and base.lines.exclude(month__in=lines).exists():
        return error('修订须保留基线或退回版本中的月份。需要取消的金额可改为零并填写说明。', 422)
    prior = draft and latest('budget', draft.pk)
    if not draft:
        draft = Budget.objects.create(project=project, amount=total, note=note.strip(), adjusts=frozen, revises=base)
    else:
        draft.amount, draft.note = total, note.strip()
        draft.save(update_fields=('amount', 'note'))
    monthly.write_lines(draft, lines, user)
    version = track_budget(draft, 'updated' if prior else 'revision_draft' if base else 'budget', user)
    event(user, 'monthly_budget_save', f'budget:{draft.pk}', {'version': version.pk})
    return JsonResponse({'id': draft.pk, 'version': version.pk}, status=200 if prior else 201)


def baseline_write(request, profile, project):
    if profile.role not in (Role.LEAD, Role.FINANCE, ADMIN_ROLE):
        return error('当前角色没有生成月度预算基线的权限。', 403)
    if profile.role == Role.LEAD and ProjectAssignment.LEAD not in project_roles(
            request.user, project, timezone.localdate()):
        return error('项目负责人分派已经变更。', 403)
    if not budget_allowed(project):
        return error('项目预算当前不能变更。', 409)
    frozen, draft, returned = monthly.budget_state(project)
    if draft or returned:
        return error('请先提交、完成或撤回当前月度预算草稿/退回版本，再生成冻结预算的月度基线。', 409)
    try:
        budget, rows = monthly.persist_annual_baseline(project, request.user)
    except ValueError as exc:
        return error(str(exc), 409)
    from .versions import track_budget
    version = track_budget(budget, 'baseline_generated', request.user)
    event(request.user, 'monthly_baseline_generated', f'budget:{budget.pk}',
          {'months': len(rows), 'version': version.pk, 'source': 'annual_frozen'})
    return JsonResponse({'id': budget.pk, 'months': len(rows), 'version': version.pk}, status=201)


def final_write(request, profile, project, month, action, data, note):
    is_submit = action == 'submit-final'
    if (is_submit and profile.role != Role.LEAD) or (not is_submit and profile.role not in monthly.FINANCE):
        return error('当前角色没有该月度决算操作权限。', 403)
    frozen, plan = monthly.month_baseline(project, month)
    _, _, basis, review, blocked = monthly.account_state(project, profile, month, frozen, plan)
    if data.get('token') != version_token(basis) or blocked:
        return error('月度决算依据已变更或仍有待处理项，请刷新并核对。', 409)
    expected = review['current']['id'] if review['current'] else None
    if data.get('review') != expected:
        return error('月度决算说明已变更，请刷新后处理。', 409)
    if ((is_submit and review['status'] not in ('draft', 'returned', 'stale', 'submitted')) or
            (not is_submit and review['status'] != 'submitted') or
            (is_submit and review['status'] == 'submitted' and note == review['current']['note'])):
        return error('当前状态不可重复处理。', 409)
    if not is_submit:
        submission = FinancialVersion.objects.get(pk=expected)
        if (submission.actor or {}).get('id') == request.user.pk:
            return error('提交人不能审核自己的月度决算。', 403)
    state = {'submit-final': 'submitted', 'confirm-final': 'confirmed', 'return-final': 'returned'}[action]
    item = monthly.make_version(project, request.user, month, state, note, basis)
    event(request.user, 'monthly_final_' + state, f'project:{project.pk}:{monthly.month_key(month)}', {'version': item.pk})
    return JsonResponse({'id': item.pk}, status=201)


def alert_write(request, profile, project, month, action, data, note):
    is_feedback = action == 'feedback'
    if profile.role != (Role.LEAD if is_feedback else Role.MANAGEMENT):
        return error('只有当前负责人可反馈，授权管理层可确认沟通。', 403)
    frozen, plan = monthly.month_baseline(project, month)
    rule = monthly.margin_rule(lock=True)
    alert = monthly.alert_for(project, month, frozen, plan, rule)
    if alert is None or data.get('token') != alert['basis']:
        return error('预警已失效或判定依据已更新，请刷新后处理。', 409)
    if ((is_feedback and alert['feedback']) or
            (not is_feedback and (not alert['feedback'] or alert['confirmed'] or
                                 data.get('feedback') != alert['feedback']['id']))):
        return error('预警已处理，或尚缺少当前版本的负责人反馈。', 409)
    user = request.user
    item = MarginAlertReview.objects.create(project=project, month=month,
        kind=MarginAlertReview.FEEDBACK if is_feedback else MarginAlertReview.CONFIRMED,
        threshold_percent=rule.value, budget_margin_percent=plan['margin'] if plan['margin'] is None or
        abs(plan['margin']) < 100000 else None, basis=alert['basis'], note=note,
        actor=user, actor_name=user.first_name or user.get_username())
    event(user, 'monthly_margin_' + item.kind, f'project:{project.pk}:{monthly.month_key(month)}', {'record': item.pk})
    return JsonResponse({'id': item.pk}, status=201)


@business_view('POST')
@serialize_sqlite_write
@transaction.atomic
def action(request, profile, project_id, action):
    if profile.role not in monthly.ROLES or not scope(request.user, profile).filter(pk=project_id).exists():
        return error('项目不在当前授权范围内。', 403)
    data = parse(request)
    if data is None:
        return error('请提交有效的 JSON。', 422)
    project = lock_project(project_id)
    if not scope(request.user, profile).filter(pk=project_id).exists() or not monthly.project_ready(project):
        return error('项目授权或归属已变更。', 403)
    if action in ('save-budget', 'submit-budget'):
        return budget_write(request, profile, project, action, data)
    if action == 'generate-baseline':
        return baseline_write(request, profile, project)
    if action not in ('feedback', 'confirm-alert', 'submit-final', 'confirm-final', 'return-final'):
        return error('月度项目操作不存在。', 404)
    try:
        month = monthly.month_value(data.get('month'))
    except ValueError:
        return error('月份格式无效。', 422)
    note = data.get('note')
    if not isinstance(note, str) or not note.strip() or len(note) > 500:
        return error('请填写不超过 500 字的说明。', 422)
    if action in ('feedback', 'confirm-alert'):
        return alert_write(request, profile, project, month, action, data, note.strip())
    return final_write(request, profile, project, month, action, data, note.strip())
