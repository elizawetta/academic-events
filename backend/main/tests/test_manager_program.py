from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse

from ..models import CustomUser, ManagerProgram, Program


class ManagerProgramTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.role = Group.objects.get(name=CustomUser.Role.MANAGER)
        cls.manager = CustomUser.objects.create_user(username="manager", is_staff=True)
        cls.manager.groups.add(cls.role)
        cls.other = CustomUser.objects.create_user(username="other", is_staff=True)
        cls.first, cls.second = [
            Program.objects.create(
                program_number=number, program_name=name, start_date="2026-09-01"
            )
            for number, name in [("09.03.03", "ПИ"), ("09.03.04", "ИС")]
        ]
        cls.assignment = ManagerProgram.objects.create(
            manager=cls.manager, program=cls.first
        )

    def test_multiple_programs_and_managers(self):
        self.other.groups.add(self.role)
        ManagerProgram.objects.create(manager=self.manager, program=self.second)
        ManagerProgram.objects.create(manager=self.other, program=self.first)
        self.assertQuerySetEqual(
            Program.for_manager(self.manager), [self.first, self.second]
        )
        self.assertQuerySetEqual(Program.for_manager(self.other), [self.first])
        self.assertEqual(self.first.manager_assignments.count(), 2)

    def test_database_rejects_duplicate(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            ManagerProgram.objects.create(manager=self.manager, program=self.first)

    def test_manager_role_required_on_create_and_change(self):
        with self.assertRaises(ValidationError):
            ManagerProgram.objects.create(manager=self.other, program=self.first)
        self.assignment.manager = self.other
        with self.assertRaises(ValidationError):
            self.assignment.save()

    def test_removed_role_disables_existing_assignment(self):
        self.manager.groups.remove(self.role)
        self.assertFalse(Program.for_manager(self.manager).exists())
        self.assertTrue(self.manager.program_assignments.exists())

    def test_inactive_manager_has_no_programs(self):
        self.manager.is_active = False
        self.manager.save()
        self.assertFalse(Program.for_manager(self.manager).exists())

    def test_admin_can_assign_only_managers(self):
        self.other.groups.add(Group.objects.get(name=CustomUser.Role.ADMIN))
        self.client.force_login(self.other)
        url = reverse("admin:main_managerprogram_add")
        response = self.client.post(
            url, {"manager": self.other.pk, "program": self.second.pk}
        )
        self.assertIn("manager", response.context["adminform"].form.errors)
        response = self.client.post(
            url, {"manager": self.manager.pk, "program": self.second.pk}
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(
            self.manager.program_assignments.filter(program=self.second).exists()
        )

    def test_manager_cannot_assign_program_to_self(self):
        self.client.force_login(self.manager)
        response = self.client.post(
            reverse("admin:main_managerprogram_add"),
            {"manager": self.manager.pk, "program": self.second.pk},
        )
        self.assertEqual(response.status_code, 403)
        self.assertFalse(
            self.manager.program_assignments.filter(program=self.second).exists()
        )
