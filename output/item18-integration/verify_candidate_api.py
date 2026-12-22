import http.cookiejar
import json
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import HTTPCookieProcessor, Request, build_opener

out = Path("D:/ERP/output/item18-integration")
info = json.loads(out.joinpath("candidate.local.json").read_text())
fixture = json.loads(out.joinpath("candidate-fixture.json").read_text())
origin = "http://127.0.0.1:15282"
base = origin + "/api/erp/"


class Session:
    def __init__(self, key):
        self.key = key
        self.opener = build_opener(HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.call(
            "session/",
            {
                "role": "admin" if key == "admin" else "management" if key == "outside" else key,
                "username": "m18-" + key,
                "password": info["password"],
            },
            200,
        )

    def call(self, path, data=None, expect=200):
        headers = {"Origin": origin}
        if data is not None:
            token = json.load(self.opener.open(origin + "/api/csrf/"))["csrfToken"]
            headers.update({"Content-Type": "application/json", "X-CSRFToken": token})
        request = Request(
            base + path,
            json.dumps(data).encode() if data is not None else None,
            headers,
        )
        try:
            response = self.opener.open(request)
        except HTTPError as error:
            response = error
        body = json.load(response)
        assert response.status == expect, (self.key, path, expect, response.status, body)
        return body


admin, lead, finance, management, outside = (
    Session(key) for key in ("admin", "lead", "finance", "management", "outside")
)
project, month = fixture["project"], fixture["month"]
url = f"monthly/projects/{project}/?month={month}"
admin.call(
    "organization/actions/parameter/",
    {"key": "monthly_margin_warning_percent", "value": 75},
    201,
)
detail = lead.call(url)
assert detail["canSaveBudget"]
token = detail["budgetToken"]
lines = [
    {
        "month": month,
        "software_revenue": "100000",
        "hardware_revenue": "0",
        "labor_cost": "20000",
        "procurement_cost": "10000",
        "other_cost": "0",
        "note": "集成候选阶段预算",
    }
]
lead.call(
    f"monthly/projects/{project}/save-budget/",
    {"token": token, "lines": lines, "note": "集成测试草稿"},
    201,
)
lead.call(
    f"monthly/projects/{project}/save-budget/",
    {"token": token, "lines": lines, "note": "过期编辑"},
    409,
)
detail = lead.call(url)
lead.call(f"monthly/projects/{project}/submit-budget/", {"token": detail["budgetToken"]}, 200)
review = finance.call(url)
assert review["canReviewBudget"]
freeze = {"project": project, "id": review["draft"]["id"], "version": review["draft"]["version"]}
finance.call("actions/freeze/", freeze, 200)
finance.call("actions/freeze/", freeze, 409)
assert lead.call(url)["frozen"]["lines"][0]["labor_cost"] == "20000.00"
tasks = management.call("monthly/tasks/?month=" + month)
assert tasks["threshold"] == 75
assert tasks["tasks"][0]["label"] == "跟进预算毛利预警"
assert management.call(url)["alert"]["threshold"] == 75
assert management.call("ledger/?page=costs", expect=403)["error"]
assert outside.call(url, expect=403)["error"]
print(
    "Candidate API: save/submit/freeze, stale token, frozen baseline, "
    "acceptance-only threshold, scoped alert and ledger denial passed."
)
