from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APITestCase

from ..models import CustomUser


class ProfileApprovalTests(APITestCase):
    def setUp(self):
        self.admin = CustomUser.objects.create_superuser(username="reviewer")
        self.user = CustomUser.objects.create_user(username="applicant")

    def approve(self, *users):
        return self.client.post(
            reverse("admin:main_customuser_changelist"),
            {"action": "approve_profiles", "_selected_action": [u.pk for u in users]},
        )

    def test_registration_cannot_set_approval(self):
        for i, url in enumerate(("/auth/users/", "/main/users/")):
            response = self.client.post(
                url,
                {
                    "username": f"student{i}",
                    "email": f"student{i}@example.org",
                    "employee_number": str(300000 + i),
                    "password": "Example-pass-2027!",
                    "re_password": "Example-pass-2027!",
                    "approval_status": "approved",
                    "approved_by": self.admin.pk,
                },
                format="json",
            )
            self.assertEqual(response.status_code, 201, response.data)
            user = CustomUser.objects.get(username=f"student{i}")
            self.assertEqual(user.approval_status, "pending")
            self.assertIsNone(user.approved_by_id)
            self.assertIsNone(user.approved_at)

    def test_profile_update_cannot_approve(self):
        self.client.force_authenticate(self.user)
        for path in ("/auth/users/me/", f"/main/users/{self.user.pk}/"):
            response = self.client.patch(path, {"approval_status": "approved"})
            self.assertEqual(response.status_code, 400)
        self.user.refresh_from_db()
        self.assertEqual(self.user.approval_status, "pending")

    def test_bulk_approval_skips_blocked_and_self_and_keeps_first_author(self):
        second = CustomUser.objects.create_user(username="second")
        blocked = CustomUser.objects.create_user(username="blocked", is_active=False)
        self.client.force_login(self.admin)
        before = timezone.now()
        response = self.approve(self.user, second, blocked, self.admin)
        self.assertEqual(response.status_code, 302)
        for user in (self.user, second):
            user.refresh_from_db()
            self.assertEqual(user.approval_status, "approved")
            self.assertEqual(user.approved_by, self.admin)
            self.assertGreaterEqual(user.approved_at, before)
        for user in (blocked, self.admin):
            user.refresh_from_db()
            self.assertEqual(user.approval_status, "pending")
        timestamp = self.user.approved_at
        self.client.force_login(CustomUser.objects.create_superuser(username="other"))
        self.assertEqual(self.approve(self.user).status_code, 302)
        self.user.refresh_from_db()
        self.assertEqual(self.user.approved_at, timestamp)
        self.assertEqual(self.user.approved_by, self.admin)

    def test_database_rejects_inconsistent_approval(self):
        for fields in (
            {"approval_status": "approved"},
            {"approved_by": self.admin},
            {"approval_status": "invalid"},
            {
                "approval_status": "approved",
                "approved_by": self.user,
                "approved_at": timezone.now(),
            },
        ):
            with (
                self.subTest(fields=fields),
                self.assertRaises(IntegrityError),
                transaction.atomic(),
            ):
                CustomUser.objects.filter(pk=self.user.pk).update(**fields)
