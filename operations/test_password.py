from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client, TestCase

from .models import ActionLog, Role, StaffProfile


class PasswordChangeTests(TestCase):
    endpoint = "/api/erp/password/"

    def setUp(self):
        cache.clear()
        self.user = get_user_model().objects.create_user(
            "pw-lead", password="OldPass@2026x", first_name="改密测试")
        StaffProfile.objects.create(user=self.user, role=Role.LEAD)
        self.client = Client()
        self.client.force_login(self.user)

    def post(self, **data):
        return self.client.post(self.endpoint, data, content_type="application/json")

    def test_requires_sign_in(self):
        response = Client().post(self.endpoint, {"currentPassword": "OldPass@2026x", "newPassword": "NewPass@2026x"},
                                 content_type="application/json")
        self.assertEqual(response.status_code, 401)

    def test_rejects_wrong_current_password_and_keeps_old_password(self):
        response = self.post(currentPassword="wrong-password", newPassword="NewPass@2026x")
        self.assertEqual(response.status_code, 422)
        self.assertIn("当前密码不正确", response.json()["error"])
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("OldPass@2026x"))
        self.assertFalse(ActionLog.objects.filter(action="change-password").exists())

    def test_rejects_same_or_weak_new_password(self):
        same = self.post(currentPassword="OldPass@2026x", newPassword="OldPass@2026x")
        self.assertEqual(same.status_code, 422)
        weak = self.post(currentPassword="OldPass@2026x", newPassword="12345678")
        self.assertEqual(weak.status_code, 422)
        self.assertFalse(ActionLog.objects.filter(action="change-password").exists())

    def test_rejects_non_json_and_missing_fields(self):
        self.assertEqual(self.client.post(self.endpoint, "currentPassword=x", content_type="text/plain").status_code, 400)
        self.assertEqual(self.post(currentPassword="OldPass@2026x").status_code, 400)

    def test_changes_password_keeps_current_session_and_signs_out_other_sessions(self):
        other_browser = Client()
        other_browser.force_login(self.user)
        self.assertIsNotNone(other_browser.get("/api/erp/session/").json()["account"])
        response = self.post(currentPassword="OldPass@2026x", newPassword="NewPass@2026x")
        self.assertEqual(response.json(), {"changed": True})
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("NewPass@2026x"))
        account = self.client.get("/api/erp/session/").json()["account"]
        self.assertEqual(account["username"], "pw-lead")
        self.assertIsNone(other_browser.get("/api/erp/session/").json()["account"])
        log = ActionLog.objects.get(action="change-password")
        self.assertEqual((log.actor_id, log.target), (self.user.pk, f"user:{self.user.pk}"))

    def test_attempts_are_throttled(self):
        for _ in range(10):
            self.assertEqual(self.post(currentPassword="wrong", newPassword="NewPass@2026x").status_code, 422)
        self.assertEqual(self.post(currentPassword="wrong", newPassword="NewPass@2026x").status_code, 429)

    def test_superuser_without_staff_profile_can_change_password(self):
        admin = get_user_model().objects.create_superuser("pw-admin", password="AdminPass@2026x")
        client = Client()
        client.force_login(admin)
        response = client.post(self.endpoint, {"currentPassword": "AdminPass@2026x", "newPassword": "AdminNext@2026x"},
                               content_type="application/json")
        self.assertEqual(response.status_code, 200)
        admin.refresh_from_db()
        self.assertTrue(admin.check_password("AdminNext@2026x"))
