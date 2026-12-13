from hmac import compare_digest
from secrets import token_hex

from flask import Blueprint, abort, flash, g, redirect, render_template, request, session, url_for
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload
from sqlalchemy.orm.exc import StaleDataError
from werkzeug.security import check_password_hash

from .. import db
from ..core.workflow import (
    OVERTIME_REVIEWER,
    WorkflowError,
    apply_project_review,
    approve_week,
    parse_line,
    project_summaries,
    resubmit,
    resubmit_week,
    return_week,
    submit_week,
)
from ..models import ApprovalEvent, Project, Task, TimeEntry, User, Week

bp = Blueprint("main", __name__)


@bp.before_request
def load_user():
    g.user = db.session.get(User, session["user_id"]) if "user_id" in session else None
    if request.method == "POST":
        token = session.get("csrf_token")
        supplied = request.form.get("csrf_token", "")
        if not token or not compare_digest(token.encode(), supplied.encode()):
            abort(400)
    if g.user is None and request.endpoint != "main.login":
        return redirect(url_for("main.login"), code=303)


@bp.app_context_processor
def template_context():
    if "csrf_token" not in session:
        session["csrf_token"] = token_hex(32)
    return {"csrf_token": session["csrf_token"]}


@bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        user = db.session.get(User, request.form.get("account", ""))
        if user and check_password_hash(user.password_hash, request.form.get("password", "")):
            session.clear()
            session["user_id"] = user.id
            return redirect(url_for("main.index"), code=303)
        return render_template("login.html", invalid=True), 401
    return render_template("login.html")


@bp.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("main.login"), code=303)


@bp.get("/")
def index():
    return dashboard()


def dashboard(draft=None, draft_reason="", correction=None, correction_week_id=None):
    actor = g.user.id
    finance = actor == "finance"
    visible = Week.owner_id == actor
    if not finance:
        visible |= (Week.admin_id == actor) | Week.entries.any(TimeEntry.reviewer_id == actor)
        if actor == OVERTIME_REVIEWER:
            visible |= Week.overtime_status != "none"
    offset = max(0, min(request.args.get("offset", 0, type=int), 100_000))
    query = (db.select(Week).options(
        selectinload(Week.owner),
        selectinload(Week.entries).selectinload(TimeEntry.task).selectinload(Task.project),
    ))
    if correction_week_id is not None:
        query = query.where(Week.id == correction_week_id, Week.owner_id == actor)
        offset = 0
    else:
        if not finance:
            query = query.where(visible)
        query = query.order_by(Week.monday.desc(), Week.id.desc()).offset(offset).limit(21)
    weeks = list(db.session.scalars(query))
    display = []
    for week in weeks[:20]:
        all_entries = finance or actor in {week.owner_id, week.admin_id} or (
            actor == OVERTIME_REVIEWER and week.overtime_status != "none"
        )
        entries = [entry for entry in week.entries if all_entries or entry.reviewer_id == actor]
        display.append((week, entries))
    tasks = db.session.scalars(db.select(Task).options(selectinload(Task.project)).order_by(Task.id)).all()
    return render_template(
        "index.html", display=display, tasks=tasks, offset=offset, has_next=len(weeks) > 20,
        overtime_reviewer=OVERTIME_REVIEWER, summaries=project_summaries() if finance else None,
        draft=draft, draft_reason=draft_reason, correction=correction,
    )


def finish(change, success, on_error=None):
    try:
        change()
        db.session.commit()
    except WorkflowError as error:
        db.session.rollback()
        flash(str(error), "error")
        if on_error is not None:
            return on_error(), 422
    except (StaleDataError, IntegrityError):
        db.session.rollback()
        flash("记录已变化，请刷新后重试。", "error")
        if on_error is not None:
            return on_error(), 409
    else:
        flash(success, "success")
    return redirect(url_for("main.index"), code=303)


def checked_change(week, change):
    if request.form.get("revision", type=int) != week.revision:
        raise WorkflowError("周报已更新，请核对当前内容后再操作。")
    change()


def get_record(model, record_id):
    if not 0 < record_id < 2**63:
        abort(404)
    return db.get_or_404(model, record_id)


LINE_FIELDS = ("task", "work_date", "hours", "note")


@bp.post("/weeks")
def create_week():
    fields = [request.form.getlist(key) for key in LINE_FIELDS]
    reason = request.form.get("overtime_reason", "")
    draft = list(zip(*fields))[:35]

    def submit():
        if len({len(items) for items in fields}) != 1 or len(fields[0]) > 35:
            raise WorkflowError("请检查周报明细，每张最多 35 行。")
        entries = [parse_line(*row) for row in draft if any(row)]
        submit_week(g.user.id, entries, reason)

    return finish(submit, "周报已提交。", lambda: dashboard(draft, reason))


@bp.post("/entries/<int:entry_id>/review")
def review_entry(entry_id):
    entry = get_record(TimeEntry, entry_id)
    action = request.form.get("action")
    if action not in {"approve", "return"}:
        abort(400)
    reason = request.form.get("reason", "") if action == "return" else None
    return finish(lambda: checked_change(
        entry.week, lambda: apply_project_review(entry, g.user.id, reason)
    ), "项目线已处理。")


@bp.post("/entries/<int:entry_id>/resubmit")
def resubmit_entry(entry_id):
    entry = get_record(TimeEntry, entry_id)
    week_id = entry.week_id
    values = tuple(request.form.get(key, "") for key in LINE_FIELDS)
    reason = request.form.get("overtime_reason", "")
    correction = {"entry": entry_id, "rows": [values], "reason": reason}
    return finish(lambda: checked_change(
        entry.week, lambda: resubmit(entry, g.user.id, values, reason)
    ), "工时已重提。", lambda: dashboard(correction=correction, correction_week_id=week_id))


@bp.post("/weeks/<int:week_id>/approve/<lane>")
def review_week(week_id, lane):
    week = get_record(Week, week_id)
    return finish(lambda: checked_change(
        week, lambda: approve_week(week, g.user.id, lane)
    ), "周报审批已通过。")


@bp.post("/weeks/<int:week_id>/return")
def return_admin_week(week_id):
    week = get_record(Week, week_id)
    reason = request.form.get("reason", "")
    return finish(lambda: checked_change(
        week, lambda: return_week(week, g.user.id, reason)
    ), "行政线已退回周报。")


@bp.post("/weeks/<int:week_id>/resubmit")
def resubmit_admin_week(week_id):
    week = get_record(Week, week_id)
    fields = [request.form.getlist(key) for key in LINE_FIELDS]
    rows = list(zip(*fields))
    reason = request.form.get("overtime_reason", "")
    correction = {"week": week_id, "rows": rows, "reason": reason}

    def revise_week():
        if any(len(column) != len(week.entries) for column in fields):
            raise WorkflowError("周报明细数量不一致。")
        resubmit_week(week, g.user.id, rows, reason)

    return finish(lambda: checked_change(
        week, revise_week
    ), "周报已重提。", lambda: dashboard(correction=correction, correction_week_id=week_id))


@bp.get("/weeks/<int:week_id>/history")
def history(week_id):
    week = get_record(Week, week_id)
    if g.user.id not in {week.owner_id, week.admin_id, "finance"}:
        abort(403)
    events = db.session.execute(
        db.select(ApprovalEvent, User.name).join(User, User.id == ApprovalEvent.actor_id)
        .where(ApprovalEvent.week_id == week.id).order_by(ApprovalEvent.id)
    ).all()
    return render_template("history.html", week=week, events=events)
