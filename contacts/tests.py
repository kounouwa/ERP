from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import connections
from django.test import Client, TestCase, TransactionTestCase
from operations.models import Role, StaffProfile

from .models import ContactSubmission


def sign_in_member(client):
    member = get_user_model().objects.create_user("contact-member")
    StaffProfile.objects.create(user=member, role=Role.MEMBER)
    client.force_login(member)
    return member


class ContactFlowTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_csrf_submission_and_admin_listing(self):
        client = Client(enforce_csrf_checks=True)
        endpoint = "/api/contact-submissions/"
        data = {
            "name": "项目成员", "email": "test@example.invalid",
            "phone": "010-55550100", "organization": "财务部",
            "subject": "费用归集咨询", "message": "需要核对本月费用。",
        }
        self.assertEqual(client.post(endpoint, data, content_type="application/json").status_code, 403)
        token = client.get("/api/csrf/").json()["csrfToken"]
        headers = {"x-csrftoken": token, "idempotency-key": str(uuid4())}
        self.assertEqual(client.post(endpoint, data, content_type="application/json", headers=headers).status_code, 401)
        sign_in_member(client)
        headers["x-csrftoken"] = client.get("/api/csrf/").json()["csrfToken"]
        for field, value in (("name", {}), ("email", "invalid"), ("message", "x" * 3001)):
            with self.subTest(field=field):
                invalid = client.post(endpoint, {**data, field: value},
                                      content_type="application/json", headers=headers)
                self.assertEqual(invalid.status_code, 422)
                self.assertIn(field, invalid.json()["errors"])
        self.assertFalse(ContactSubmission.objects.exists())

        response = client.post(endpoint, {**data, "status": "resolved"}, content_type="application/json", headers=headers)
        self.assertEqual(response.status_code, 201)
        record = ContactSubmission.objects.get(pk=response.json()["id"])
        self.assertEqual(record.status, "new")
        self.assertEqual({field: getattr(record, field) for field in data}, data)
        repeat = client.post(endpoint, data, content_type="application/json", headers=headers)
        self.assertEqual(repeat.status_code, 200)
        self.assertEqual(repeat.json()["id"], response.json()["id"])
        conflict = client.post(endpoint, {**data, "subject": "变更"}, content_type="application/json", headers=headers)
        self.assertEqual(conflict.status_code, 409)
        self.assertEqual(ContactSubmission.objects.count(), 1)
        admin_url = "/admin/contacts/contactsubmission/"
        client.logout()
        self.assertEqual(client.get(admin_url).status_code, 302)
        staff = get_user_model().objects.create_user("staff", is_staff=True)
        client.force_login(staff)
        self.assertEqual(client.get(admin_url).status_code, 403)
        self.assertEqual(client.get(f"{admin_url}{record.pk}/change/").status_code, 403)
        admin = get_user_model().objects.create_superuser("tester", "admin@example.invalid", "local-test-password")
        client.force_login(admin)
        self.assertContains(client.get(admin_url + "?q=费用归集"), "费用归集咨询")

    def test_form_rejects_excess_new_submissions(self):
        sign_in_member(self.client)
        data = {"name": "测试", "email": "test@example.invalid", "subject": "联调", "message": "数据"}
        for attempt in range(11):
            response = self.client.post(
                "/api/contact-submissions/", data, content_type="application/json",
                headers={"idempotency-key": str(uuid4())},
            )
            self.assertEqual(response.status_code, 201 if attempt < 10 else 429)
        self.assertEqual(ContactSubmission.objects.count(), 10)


class ConcurrentRetryTests(TransactionTestCase):
    def test_two_retries_share_last_available_slot(self):
        cache.clear()
        cache.set("contact-submit:127.0.0.1", 9, timeout=60)
        member = sign_in_member(self.client)
        clients = [self.client, Client()]
        clients[1].force_login(member)
        barrier = Barrier(2)
        request_id = str(uuid4())
        data = {"name": "联系人", "email": "test@example.invalid", "subject": "并发重试", "message": "内容"}

        def submit(client):
            try:
                barrier.wait(timeout=5)
                response = client.post("/api/contact-submissions/", data, content_type="application/json",
                                         headers={"idempotency-key": request_id})
                return response.status_code, response.json()["id"]
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(submit, client) for client in clients]
            first, second = [future.result(timeout=10) for future in futures]
        self.assertCountEqual([first[0], second[0]], [201, 200])
        self.assertEqual(first[1], second[1])
        self.assertEqual(ContactSubmission.objects.count(), 1)
