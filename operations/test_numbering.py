from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.test import Client, RequestFactory, TestCase

from .models import (
    Allocation, AllocationRule, Company, CostCenter, Department, ExpenseCategory, NumberSequence,
    Position, Project, Role, StaffProfile,
)


class AutomaticNumberTests(TestCase):
    def test_new_records_get_zero_padded_codes_and_are_sorted(self):
        first_company = Company.objects.create(name="甲公司")
        second_company = Company.objects.create(name="乙公司")
        self.assertEqual((first_company.code, second_company.code), ("CO-0001", "CO-0002"))

        department = Department.objects.create(company=first_company, name="交付部")
        second_department = Department.objects.create(company=first_company, name="研发部")
        position = Position.objects.create(name="项目经理")
        center = CostCenter.objects.create(company=first_company, department=department, name="交付成本中心")
        category = ExpenseCategory.objects.create(company=first_company, name="差旅费")
        staff_user = get_user_model().objects.create_user("number-staff", password="unused")
        staff = StaffProfile.objects.create(user=staff_user, role=Role.LEAD, company=first_company)
        project = Project.objects.create(name="一号项目", company=first_company, owner_department=department,
                                         department=department.name, lead=staff_user)
        second_project = Project.objects.create(name="二号项目", company=first_company, owner_department=department,
                                                department=department.name, lead=staff_user)
        rule = AllocationRule.objects.create(department=department, name="工时比例", method=Allocation.HOURS)
        batch = Allocation.objects.create(department=department.name, department_ref=department,
                                          start=date(2026, 1, 1), end=date(2026, 1, 31),
                                          amount=Decimal("10.00"))

        self.assertEqual(department.code, "DP-0001")
        self.assertEqual(second_department.code, "DP-0002")
        self.assertEqual(position.code, "PS-0001")
        self.assertEqual(center.code, "CC-0001")
        self.assertEqual(category.code, "EC-0001")
        self.assertEqual(staff.employee_code, "EMP-0001")
        self.assertEqual(project.code, "PRJ-0001")
        self.assertEqual(second_project.code, "PRJ-0002")
        self.assertEqual(rule.code, "AR-0001")
        self.assertEqual(batch.reference, "AL-000001")

        self.assertEqual(list(Company.objects.values_list("code", flat=True)), ["CO-0001", "CO-0002"])
        self.assertEqual(list(Department.objects.values_list("code", flat=True)), ["DP-0001", "DP-0002"])
        self.assertEqual(list(Project.objects.values_list("code", flat=True)), ["PRJ-0001", "PRJ-0002"])
        self.assertEqual(list(StaffProfile.objects.values_list("employee_code", flat=True)), ["EMP-0001"])
        self.assertEqual(NumberSequence.objects.get(key="project").value, 2)

    def test_order_uses_code_and_explicit_legacy_codes_advance_the_sequence(self):
        later = Company.objects.create(code="CO-0010", name="后编号公司")
        earlier = Company.objects.create(code="CO-0002", name="前编号公司")
        self.assertEqual(list(Company.objects.values_list("code", flat=True)), ["CO-0002", "CO-0010"])
        generated = Company.objects.create(name="自动公司")
        self.assertEqual(generated.code, "CO-0011")
        self.assertEqual((later.name, earlier.name), ("后编号公司", "前编号公司"))

    def test_existing_legacy_code_is_kept_and_blank_legacy_row_is_filled_on_save(self):
        company = Company.objects.create(code="WD-DEMO", name="原公司")
        original_code = company.code
        company.name = "改名公司"
        company.save()
        company.refresh_from_db()
        self.assertEqual(company.code, original_code)
        self.assertEqual(company.code, "WD-DEMO")

        legacy = get_user_model().objects.create_user("legacy-number", password="unused")
        StaffProfile.objects.bulk_create([StaffProfile(user=legacy, role=Role.MEMBER, employee_code="")])
        profile = StaffProfile.objects.get(user=legacy)
        self.assertEqual(profile.employee_code, "")
        profile.save()
        self.assertEqual(profile.employee_code, "EMP-0001")


class AdminNumberingTests(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser("number-admin-site", password="unused")
        self.client = Client()
        self.client.force_login(self.admin)

    def test_number_fields_are_readonly_in_django_admin_and_add_generates_a_code(self):
        response = self.client.get("/admin/operations/company/add/")
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'name="code"')
        saved = self.client.post("/admin/operations/company/add/", {"name": "后台编号公司", "active": "on"})
        self.assertEqual(saved.status_code, 302, saved.content)
        self.assertEqual(Company.objects.get(name="后台编号公司").code, "CO-0001")

        request = RequestFactory().get("/admin/")
        request.user = SimpleNamespace(is_superuser=True, is_staff=True, is_active=True)
        for model, field in ((Company, "code"), (Department, "code"), (Position, "code"),
                             (CostCenter, "code"), (ExpenseCategory, "code"),
                             (StaffProfile, "employee_code"), (Project, "code")):
            self.assertIn(field, admin.site._registry[model].get_readonly_fields(request, None), model.__name__)


class OrganizationNumberingApiTests(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser("number-admin", password="unused")
        self.client = Client()
        self.client.force_login(self.admin)

    def post(self, action, payload):
        return self.client.post(f"/api/erp/organization/actions/{action}/", payload, content_type="application/json")

    def test_organization_and_project_actions_ignore_manual_codes_and_sort_by_code(self):
        company_response = self.post("company", {"name": "自动编号公司", "code": "MANUAL"})
        self.assertEqual(company_response.status_code, 201, company_response.content)
        self.assertEqual(company_response.json()["code"], "CO-0001")
        company_id = company_response.json()["id"]

        department_response = self.post("department", {"company": company_id, "name": "交付部", "code": "D-MANUAL"})
        self.assertEqual(department_response.status_code, 201, department_response.content)
        self.assertEqual(department_response.json()["code"], "DP-0001")
        department_id = department_response.json()["id"]

        position_response = self.post("position", {"name": "负责人", "code": "P-MANUAL"})
        self.assertEqual(position_response.status_code, 201, position_response.content)
        self.assertEqual(position_response.json()["code"], "PS-0001")
        position_id = position_response.json()["id"]

        center_response = self.post("cost-center", {"company": company_id, "department": department_id,
                                                    "name": "交付成本中心", "code": "C-MANUAL"})
        self.assertEqual(center_response.status_code, 201, center_response.content)
        self.assertEqual(center_response.json()["code"], "CC-0001")
        center_id = center_response.json()["id"]

        category_response = self.post("expense-category", {"company": company_id, "name": "差旅费",
                                                           "code": "E-MANUAL"})
        self.assertEqual(category_response.status_code, 201, category_response.content)
        self.assertEqual(category_response.json()["code"], "EC-0001")

        staff_accounts = [get_user_model().objects.create_user(name, password="unused", first_name=label)
                          for name, label in (("auto-member", "新员工"), ("auto-lead", "项目负责人"))]
        member_response = self.post("staff", {
            "user": staff_accounts[0].pk, "role": "member", "company": company_id,
            "department": department_id, "position": position_id, "costCenter": center_id,
            "employeeCode": "MANUAL-EMP",
        })
        self.assertEqual(member_response.status_code, 201, member_response.content)
        self.assertEqual(member_response.json()["code"], "EMP-0001")
        member_id = member_response.json()["id"]
        lead_response = self.post("staff", {
            "user": staff_accounts[1].pk, "role": "lead", "company": company_id,
            "department": department_id, "position": position_id, "costCenter": center_id,
        })
        self.assertEqual(lead_response.status_code, 201, lead_response.content)
        self.assertEqual(lead_response.json()["code"], "EMP-0002")

        update_response = self.post("staff", {
            "id": member_id, "user": staff_accounts[0].pk, "role": "member", "company": company_id,
            "department": department_id, "position": position_id, "costCenter": center_id,
            "employeeCode": "SHOULD-NOT-SAVE",
        })
        self.assertEqual(update_response.status_code, 201, update_response.content)
        self.assertEqual(update_response.json()["code"], "EMP-0001")

        project_ids = []
        for name, submitted_code in (("一号项目", "P-MANUAL"), ("二号项目", None)):
            payload = {"name": name, "company": company_id, "department": department_id,
                       "lead": staff_accounts[1].pk}
            if submitted_code:
                payload["code"] = submitted_code
            response = self.post("project", payload)
            self.assertEqual(response.status_code, 201, response.content)
            project_ids.append(response.json()["id"])
        organization = self.client.get("/api/erp/organization/").json()
        self.assertEqual([item["code"] for item in organization["projects"]], ["PRJ-0001", "PRJ-0002"])
        self.assertEqual([item["employeeCode"] for item in organization["staff"]], ["EMP-0001", "EMP-0002"])
        for key, expected in (("companies", ["CO-0001"]), ("departments", ["DP-0001"]),
                              ("positions", ["PS-0001"]), ("costCenters", ["CC-0001"]),
                              ("expenseCategories", ["EC-0001"])):
            self.assertEqual([item["code"] for item in organization[key]], expected, key)

        rule_payload = {
            "department": department_id, "name": "工时比例", "code": "RULE-MANUAL",
            "method": "custom", "beneficiaries": project_ids,
            "weights": {str(project_ids[0]): "2", str(project_ids[1]): "1"}, "active": True,
        }
        rule_response = self.post("allocation-rule", rule_payload)
        self.assertEqual(rule_response.status_code, 201, rule_response.content)
        self.assertEqual(rule_response.json()["code"], "AR-0001")
        rule_id = rule_response.json()["id"]
        updated = self.post("allocation-rule", {**rule_payload, "id": rule_id, "name": "工时比例（更新）",
                                                "code": "ANOTHER-MANUAL"})
        self.assertEqual(updated.status_code, 201, updated.content)
        self.assertEqual(updated.json()["code"], "AR-0001")
        updated_rule = AllocationRule.objects.get(pk=rule_id)
        self.assertEqual(updated_rule.code, "AR-0001")
        self.assertEqual(updated_rule.name, "工时比例（更新）")

    def test_existing_blank_staff_profile_gets_a_code_when_maintained(self):
        company = Company.objects.create(code="CO-0010", name="已有编号公司")
        department = Department.objects.create(company=company, code="D-OLD", name="已有部门")
        account = get_user_model().objects.create_user("legacy-staff", password="unused")
        StaffProfile.objects.bulk_create([StaffProfile(
            user=account, role=Role.MEMBER, company=company, home_department=department,
            department=department.name, employee_code="",
        )])
        profile = StaffProfile.objects.get(user=account)
        response = self.post("staff", {
            "id": profile.pk, "user": account.pk, "role": "member", "company": company.pk,
            "department": department.pk, "employeeCode": "",
        })
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.json()["code"], "EMP-0001")
        profile.refresh_from_db()
        self.assertEqual(profile.employee_code, "EMP-0001")


class AllocationNumberingTests(TestCase):
    def setUp(self):
        self.company = Company.objects.create(name="分摊编号公司")
        self.department = Department.objects.create(company=self.company, name="成本部门")
        self.finance = get_user_model().objects.create_user("number-finance", password="unused")
        StaffProfile.objects.create(user=self.finance, role=Role.FINANCE, company=self.company,
                                    home_department=self.department, department=self.department.name)
        self.lead = get_user_model().objects.create_user("number-owner", password="unused")
        StaffProfile.objects.create(user=self.lead, role=Role.LEAD, company=self.company)
        self.project = Project.objects.create(name="受益项目", company=self.company,
                                               owner_department=self.department,
                                               department=self.department.name, lead=self.lead)
        self.client = Client()
        self.client.force_login(self.finance)

    def test_new_allocations_generate_reference_and_retry_by_reference_keeps_batch(self):
        payload = {
            "department_id": self.department.pk, "start": "2026-01-01", "end": "2026-12-31",
            "amount": "10.00", "method": "hours",
        }
        first = self.client.post("/api/erp/actions/allocate/", payload, content_type="application/json")
        self.assertEqual(first.status_code, 200, first.content)
        self.assertEqual(first.json()["reference"], "AL-000001")
        second = self.client.post("/api/erp/actions/allocate/", payload, content_type="application/json")
        self.assertEqual(second.status_code, 200, second.content)
        self.assertEqual(second.json()["reference"], "AL-000002")

        retry = self.client.post("/api/erp/actions/allocate/", {**payload, "reference": "AL-000001"},
                                 content_type="application/json")
        self.assertEqual(retry.status_code, 200, retry.content)
        self.assertEqual(retry.json()["id"], first.json()["id"])
        self.assertEqual(Allocation.objects.count(), 2)
        ledger = self.client.get("/api/erp/ledger/?page=costs").json()
        self.assertEqual([row["reference"] for row in ledger["allocations"]], ["AL-000001", "AL-000002"])
