from django.contrib.auth import get_user_model
from django.test import Client, TestCase

from .models import Role, StaffProfile, UsageGuideResult


class UsageGuideTests(TestCase):
    def test_completion_is_persisted_once_per_account(self):
        endpoint = "/api/erp/usage-guide/"
        session = "/api/erp/session/"
        self.assertEqual(self.client.post(endpoint, {"outcome": "completed"}, content_type="application/json").status_code, 401)
        users = get_user_model().objects
        lead = users.create_user("guide-lead")
        finance = users.create_user("guide-finance")
        StaffProfile.objects.create(user=lead, role=Role.LEAD)
        StaffProfile.objects.create(user=finance, role=Role.FINANCE)
        self.client.force_login(lead)
        self.assertFalse(self.client.get(session).json()["account"]["guideSeen"])
        self.assertEqual(self.client.post(endpoint, {"outcome": "other"}, content_type="application/json").status_code, 400)
        self.assertFalse(UsageGuideResult.objects.exists())

        for outcome in ("completed", "skipped"):
            response = self.client.post(endpoint, {"outcome": outcome, "user": finance.pk}, content_type="application/json")
            self.assertEqual(response.json(), {"outcome": "completed"})

        another_browser = Client()
        another_browser.force_login(lead)
        self.assertTrue(another_browser.get(session).json()["account"]["guideSeen"])
        another_browser.force_login(finance)
        self.assertFalse(another_browser.get(session).json()["account"]["guideSeen"])
        response = another_browser.post(endpoint, {"outcome": "skipped"}, content_type="application/json")
        self.assertEqual(response.json(), {"outcome": "skipped"})
        self.assertEqual(UsageGuideResult.objects.count(), 2)
