from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase
from django.urls import reverse
from rest_framework.test import APITestCase

from ..models import CustomUser


class RoleTests(APITestCase):
    def setUp(self):
        self.user = CustomUser.objects.create_user(
            username="test", employee_number="012345"
        )
        self.teacher = Group.objects.get(name="teacher")
        self.manager = Group.objects.get(name="manager")

    def test_multiple_roles_in_profile_and_list(self):
        self.user.groups.add(
            self.teacher, self.manager, Group.objects.create(name="other")
        )
        self.client.force_authenticate(self.user)
        for data in (
            self.client.get("/auth/users/me/").json(),
            self.client.get("/main/users/").json()["results"][0],
        ):
            self.assertEqual(data["roles"], ["manager", "teacher"])
            self.assertNotIn("role", data)

    def test_cannot_remove_number_for_teacher(self):
        self.user.groups.add(self.manager, self.teacher)
        self.client.force_authenticate(self.user)
        response = self.client.patch(
            "/auth/users/me/", {"employee_number": None}, format="json"
        )
        self.assertEqual(response.status_code, 400)
        self.user.employee_number = None
        with self.assertRaises(ValidationError):
            self.user.save()

    def test_missing_number_prevents_teacher_assignment(self):
        user = CustomUser.objects.create_user(username="manager")
        user.groups.add(self.manager)
        with self.assertRaises(ValidationError):
            self.teacher.user_set.add(user)

    def test_self_registration_requires_isu_and_assigns_student(self):
        for i, url in enumerate(("/main/users/", "/auth/users/")):
            data = {
                "username": f"learner{i}",
                "email": f"test{i}@example.org",
                "password": "Secret-pass-3748!",
                "re_password": "Secret-pass-3748!",
            }
            response = self.client.post(url, data, format="json")
            self.assertIn("employee_number", response.data)
            data["employee_number"] = str(200000 + i)
            response = self.client.post(url, data | {"roles": ["admin"]}, format="json")
            self.assertEqual(response.status_code, 400)
            response = self.client.post(url, data, format="json")
            self.assertEqual(response.status_code, 201, response.data)
            self.assertEqual(
                CustomUser.objects.get(username=data["username"]).roles, ["student"]
            )

    def test_profile_cannot_grant_privileges(self):
        self.client.force_authenticate(self.user)
        for field in ("role", "roles"):
            response = self.client.patch(
                f"/main/users/{self.user.pk}/", {field: "admin"}, format="json"
            )
            self.assertEqual(response.status_code, 400)
        self.assertEqual(self.user.roles, [])

    def test_cannot_change_another_users_isu(self):
        self.client.force_authenticate(CustomUser.objects.create_user(username="other"))
        response = self.client.patch(
            f"/main/users/{self.user.pk}/", {"employee_number": "654321"}
        )
        self.assertEqual(response.status_code, 403)

    def test_admin_can_assign_multiple_roles(self):
        admin = CustomUser.objects.create_superuser(username="admin")
        self.client.force_login(admin)
        url = reverse("admin:main_customuser_change", args=[self.user.pk])
        response = self.client.post(
            url,
            {
                "username": self.user.username,
                "employee_number": self.user.employee_number,
                "groups": [self.manager.pk, self.teacher.pk],
                "date_joined_0": "2026-01-01",
                "date_joined_1": "12:00:00",
                "is_active": "on",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.user.roles, ["manager", "teacher"])


class RoleMigrationTests(TransactionTestCase):
    def test_existing_users_keep_their_roles(self):
        executor = MigrationExecutor(connection)
        target = executor.loader.graph.leaf_nodes()
        state = executor.migrate([("main", "0003_isu_six_digits")])
        try:
            old_user = state.apps.get_model("main", "CustomUser")
            for i, role in enumerate(("student", "teacher", "admin", "manager")):
                old_user.objects.create(
                    username=role, role=role, employee_number=str(100000 + i)
                )
        finally:
            MigrationExecutor(connection).migrate(target)
        self.assertEqual(CustomUser.objects.count(), 4)
        for user in CustomUser.objects.all():
            self.assertEqual(user.roles, [user.username])
