from datetime import date
from decimal import Decimal

from werkzeug.security import generate_password_hash

from . import db
from .models import Project, Rate, Task, User


def seed_demo():
    if db.session.get(User, "member"):
        return
    accounts = {
        "member": "项目成员", "manager-a": "A 项目负责人", "manager-b": "B 项目负责人",
        "department": "部门负责人", "delegate": "备用审批人", "finance": "财务",
    }
    db.session.add_all([
        User(id=account, name=name, password_hash=generate_password_hash(f"{account}-demo"))
        for account, name in accounts.items()
    ])
    db.session.flush()
    first = Project(code="DEMO-A", name="交付项目 A", manager_id="manager-a", backup_id="delegate", budget=Decimal("1300"))
    second = Project(code="DEMO-B", name="交付项目 B", manager_id="manager-b", backup_id="delegate", budget=Decimal("0"))
    db.session.add_all([first, second])
    db.session.flush()
    db.session.add_all([
        Task(project_id=first.id, phase="开发", name="功能开发"),
        Task(project_id=second.id, phase="测试", name="集成测试"),
        Rate(version="DEMO-2026-1", starts=date(2026, 1, 1), ends=date(2026, 6, 30), hourly=Decimal("100")),
        Rate(version="DEMO-2026-2", starts=date(2026, 7, 1), hourly=Decimal("120")),
    ])
    db.session.commit()
