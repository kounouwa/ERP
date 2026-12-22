import json
import os
from pathlib import Path

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "finance_site.settings")
django.setup()

from django.contrib.auth import get_user_model
from operations.models import Budget, Company, Project
from operations.test_monthly import case_fixture

path = Path("D:/ERP/output/item18-integration")
password = json.loads(path.joinpath("candidate.local.json").read_text(encoding="utf-8"))["password"]
accounts, project, other, month = case_fixture(password)
path.joinpath("candidate-fixture.json").write_text(
    json.dumps({"project": project.pk, "external": other.pk, "month": month.isoformat()[:7]}), encoding="utf-8"
)
print("Candidate fixture ready:", project.pk, other.pk, month.isoformat()[:7])
