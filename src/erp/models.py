from datetime import datetime, timezone

from . import db


class User(db.Model):
    id = db.Column(db.String(20), primary_key=True)
    name = db.Column(db.String(80), nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)


class Project(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(30), unique=True, nullable=False)
    name = db.Column(db.String(120), nullable=False)
    manager_id = db.Column(db.ForeignKey("user.id"), nullable=False)
    backup_id = db.Column(db.ForeignKey("user.id"), nullable=False)
    budget = db.Column(db.Numeric(12, 2), nullable=False)
    tasks = db.relationship("Task", backref="project")


class Task(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    project_id = db.Column(db.ForeignKey("project.id"), nullable=False)
    phase = db.Column(db.String(40), nullable=False)
    name = db.Column(db.String(120), nullable=False)


class Rate(db.Model):
    version = db.Column(db.String(20), primary_key=True)
    starts = db.Column(db.Date, nullable=False)
    ends = db.Column(db.Date)
    hourly = db.Column(db.Numeric(10, 4), nullable=False)


class Week(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    owner_id = db.Column(db.ForeignKey("user.id"), nullable=False)
    monday = db.Column(db.Date, nullable=False)
    admin_id = db.Column(db.ForeignKey("user.id"), nullable=False)
    overtime_reason = db.Column(db.String(300), nullable=False, default="")
    overtime_status = db.Column(db.String(12), nullable=False, default="none")
    admin_status = db.Column(db.String(12), nullable=False, default="pending")
    revision = db.Column(db.Integer, nullable=False, default=1)
    __mapper_args__ = {"version_id_col": revision}
    __table_args__ = (db.UniqueConstraint("owner_id", "monday"),)
    owner = db.relationship(User, foreign_keys=[owner_id])
    entries = db.relationship("TimeEntry", backref="week", order_by="TimeEntry.id")


class TimeEntry(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    week_id = db.Column(db.ForeignKey("week.id"), nullable=False)
    task_id = db.Column(db.ForeignKey("task.id"))
    reviewer_id = db.Column(db.ForeignKey("user.id"))
    work_date = db.Column(db.Date, nullable=False)
    hours = db.Column(db.Numeric(5, 2), nullable=False)
    note = db.Column(db.String(300), nullable=False)
    project_status = db.Column(db.String(12), nullable=False)
    return_reason = db.Column(db.String(300), nullable=False, default="")
    rate_version = db.Column(db.ForeignKey("rate.version"))
    cost = db.Column(db.Numeric(12, 2))
    task = db.relationship(Task)


class ApprovalEvent(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    week_id = db.Column(db.ForeignKey("week.id"), nullable=False)
    entry_id = db.Column(db.ForeignKey("time_entry.id"))
    actor_id = db.Column(db.ForeignKey("user.id"), nullable=False)
    action = db.Column(db.String(30), nullable=False)
    details = db.Column(db.Text, nullable=False, default="")
    at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
