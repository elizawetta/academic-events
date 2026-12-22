from django.db import IntegrityError, transaction
from rest_framework.test import APITestCase

from ..models import CustomUser


class IsuNumberTests(APITestCase):
    def test_registration_preserves_leading_zero(self):
        response = self.client.post(
            "/auth/users/",
            {
                "username": "student",
                "email": "student@example.com",
                "password": "Example-pass-2027!",
                "re_password": "Example-pass-2027!",
                "employee_number": "012345",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(CustomUser.objects.get().employee_number, "012345")

    def test_invalid_number_rejected_on_both_routes(self):
        for path in ("/main/users/", "/auth/users/"):
            for value in ("", "12345", "1234567", "12a456", " 123456", "１２３４５６"):
                with self.subTest(path=path, value=value):
                    response = self.client.post(
                        path,
                        {"username": "student", "employee_number": value},
                        format="json",
                    )
                    self.assertEqual(response.status_code, 400)
                    self.assertIn("employee_number", response.data)
        self.assertFalse(CustomUser.objects.exists())

    def test_update_rejects_duplicate_and_accepts_unchanged_number(self):
        user = CustomUser.objects.create_user(username="a", employee_number="123456")
        CustomUser.objects.create_user(username="b", employee_number="654321")
        self.client.force_authenticate(user)
        url = f"/main/users/{user.pk}/"
        for value in ("654321", "123"):
            response = self.client.patch(url, {"employee_number": value})
            self.assertEqual(response.status_code, 400)
            self.assertIn("employee_number", response.data)
        user.refresh_from_db()
        self.assertEqual(user.employee_number, "123456")
        self.assertEqual(
            self.client.patch(url, {"employee_number": "123456"}).status_code, 200
        )

    def test_database_enforces_format_and_uniqueness(self):
        CustomUser.objects.create(username="a", employee_number="123456")
        for value in ("123456", "12345", "12A456", ""):
            with (
                self.subTest(value=value),
                self.assertRaises(IntegrityError),
                transaction.atomic(),
            ):
                CustomUser.objects.create(username="b", employee_number=value)
