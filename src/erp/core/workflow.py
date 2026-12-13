from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import or_

from .. import db
from ..models import ApprovalEvent, Project, Rate, Task, TimeEntry, Week
from .costing import budget_variance, labor_cost

DAILY_LIMIT = Decimal("8")
OVERTIME_REVIEWER = "delegate"


class WorkflowError(ValueError):
    pass


def parse_line(task_id, day, hours, note):
    try:
        work_date = date.fromisoformat(day)
        quantity = Decimal(hours)
        task = None if task_id == "training" else db.session.get(Task, int(task_id))
        if task is None and task_id != "training":
            raise ValueError
        if not quantity.is_finite() or not 0 < quantity <= 24 or quantity != quantity.quantize(Decimal(".01")):
            raise ValueError
    except (ArithmeticError, ValueError):
        raise WorkflowError("请选择有效任务和日期，工时须大于 0 且不超过 24，最多两位小数。") from None
    if not note.strip() or len(note) > 300:
        raise WorkflowError("请填写工作说明，最多 300 字。")
    return TimeEntry(task=task, work_date=work_date, hours=quantity, note=note.strip())


def audit(week, actor, action, entry=None, details=""):
    db.session.add(ApprovalEvent(week_id=week.id, entry_id=entry.id if entry else None,
                                 actor_id=actor, action=action, details=details))


def check_overtime(week, actor, reason):
    totals = defaultdict(Decimal)
    for entry in week.entries:
        totals[entry.work_date] += entry.hours
    if any(total > 24 for total in totals.values()):
        raise WorkflowError("同一人同一日累计不能超过 24 小时。")
    if any(total > DAILY_LIMIT for total in totals.values()):
        if actor == OVERTIME_REVIEWER or not reason.strip() or len(reason) > 300:
            raise WorkflowError("超限须填写原因（最多 300 字），并由非本人超限审批人审核。")
        week.overtime_status = "pending"
        week.overtime_reason = reason.strip()
    else:
        week.overtime_status = "none"
        week.overtime_reason = ""


def assign_project_review(entry, actor):
    if entry.task is None:
        entry.reviewer_id = None
        entry.project_status = "exempt"
        return
    project = entry.task.project
    entry.reviewer_id = project.backup_id if actor == project.manager_id else project.manager_id
    if not entry.reviewer_id or entry.reviewer_id == actor:
        raise WorkflowError("该项目缺少独立审批人。")
    entry.project_status = "pending"


def submit_week(actor, entries, reason):
    if not entries:
        raise WorkflowError("请至少填写一行工时。")
    first = min(item.work_date for item in entries)
    monday = first - timedelta(days=first.weekday())
    if any((item.work_date - monday).days >= 7 for item in entries):
        raise WorkflowError("一张周报只能包含同一周的工时。")
    if db.session.scalar(db.select(Week.id).filter_by(owner_id=actor, monday=monday)):
        raise WorkflowError("本周已有周报。退回工时请在工时列表中重提。")
    for work_date in {entry.work_date for entry in entries}:
        rate_for_date(work_date)
    week = Week(owner_id=actor, monday=monday,
                admin_id="delegate" if actor == "department" else "department")
    for entry in entries:
        assign_project_review(entry, actor)
    week.entries = entries
    check_overtime(week, actor, reason)
    db.session.add(week)
    db.session.flush()
    audit(week, actor, "submit", details=week.overtime_reason)


def apply_project_review(entry, actor, reason=None):
    week = entry.week
    if actor != entry.reviewer_id or actor == week.owner_id:
        raise WorkflowError("该记录没有分派给你审批。")
    if entry.project_status != "pending" or week.admin_status == "returned":
        raise WorkflowError("只有待审工时可以审核。")
    if reason is not None:
        if not reason.strip() or len(reason) > 300:
            raise WorkflowError("请填写退回原因，最多 300 字。")
        entry.return_reason = reason.strip()
        entry.project_status = "returned"
        audit(week, actor, "return", entry, entry.return_reason)
    else:
        entry.project_status = "approved"
        audit(week, actor, "project_approve", entry)
    week.revision += 1
    record_costs(week)


def revise_entry(entry, actor, values):
    week = entry.week
    updated = parse_line(*values)
    if not 0 <= (updated.work_date - week.monday).days < 7:
        raise WorkflowError("更正日期必须在原周报所属周内。")
    rate_for_date(updated.work_date)
    before = (entry.task, entry.work_date, entry.hours, entry.note)
    after = (updated.task, updated.work_date, updated.hours, updated.note)
    if before == after and entry.project_status != "returned":
        return
    entry.task, entry.work_date, entry.hours, entry.note = after
    assign_project_review(entry, actor)
    entry.return_reason = ""

    def describe(values):
        task, day, hours, note = values
        name = f"{task.project.code} / #{task.id} {task.name}" if task else "内部培训"
        return f"{name} · {day} · {hours} 小时 · {note}"

    audit(week, actor, "resubmit", entry, f"{describe(before)} → {describe(after)}")


def resubmit(entry, actor, values, reason):
    week = entry.week
    if actor != week.owner_id or entry.project_status != "returned":
        raise WorkflowError("仅填报人可重提已退回的工时。")
    revise_entry(entry, actor, values)
    week.admin_status = "pending"
    check_overtime(week, actor, reason)
    week.revision += 1
    if week.overtime_reason:
        audit(week, actor, "overtime_explain", details=week.overtime_reason)


def return_week(week, actor, reason):
    if (actor == week.owner_id or actor != week.admin_id or week.admin_status == "returned"
            or any(entry.cost is not None for entry in week.entries)):
        raise WorkflowError("当前身份或周报状态不允许退回。")
    if any(entry.project_status == "returned" for entry in week.entries):
        raise WorkflowError("请等待项目线退回工时重提。")
    if not reason.strip() or len(reason) > 300:
        raise WorkflowError("请填写退回原因，最多 300 字。")
    week.admin_status = "returned"
    week.revision += 1
    audit(week, actor, "admin_return", details=reason.strip())


def resubmit_week(week, actor, rows, reason):
    if actor != week.owner_id or week.admin_status != "returned":
        raise WorkflowError("仅填报人可重提行政线已退回的周报。")
    if len(rows) != len(week.entries):
        raise WorkflowError("周报明细数量不一致。")
    for entry, values in zip(week.entries, rows):
        revise_entry(entry, actor, values)
    week.admin_status = "pending"
    check_overtime(week, actor, reason)
    week.revision += 1
    audit(week, actor, "week_resubmit", details=week.overtime_reason)


def approve_week(week, actor, lane):
    if actor == week.owner_id:
        raise WorkflowError("禁止审批本人周报。")
    if week.admin_status == "returned" or any(entry.project_status == "returned" for entry in week.entries):
        raise WorkflowError("请等待退回工时重提后再审批。")
    if lane == "admin" and actor == week.admin_id and week.admin_status == "pending":
        week.admin_status = "approved"
    elif lane == "overtime" and actor == OVERTIME_REVIEWER and week.overtime_status == "pending":
        week.overtime_status = "approved"
    else:
        raise WorkflowError("当前身份或周报状态不允许该操作。")
    week.revision += 1
    audit(week, actor, f"{lane}_approve")
    record_costs(week)


def rate_for_date(work_date):
    rates = db.session.scalars(db.select(Rate).where(
        Rate.starts <= work_date,
        or_(Rate.ends.is_(None), Rate.ends >= work_date),
    ).limit(2)).all()
    if len(rates) != 1:
        raise WorkflowError(f"{work_date} 的演示费率缺失或重叠，记录未保存。")
    return rates[0]


def record_costs(week):
    if (
        week.admin_status != "approved"
        or week.overtime_status == "pending"
        or any(entry.project_status not in {"approved", "exempt"} for entry in week.entries)
    ):
        return
    for entry in week.entries:
        if entry.cost is not None:
            continue
        rate = rate_for_date(entry.work_date)
        entry.rate_version = rate.version
        entry.cost = labor_cost(entry.hours, rate.hourly)


def project_summaries():
    amounts = dict(db.session.execute(
        db.select(Task.project_id, db.func.sum(TimeEntry.cost))
        .join(TimeEntry, TimeEntry.task_id == Task.id).group_by(Task.project_id)
    ).all())
    summaries = []
    for project in db.session.scalars(db.select(Project).order_by(Project.code)):
        total = amounts.get(project.id) or Decimal("0")
        summaries.append((project, total, budget_variance(total, project.budget)))
    return summaries
