from django.db import IntegrityError, transaction
from django.test import TestCase

from ..models import CustomUser, Group, Program, StudentGroup


class StudentGroupTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        program = Program.objects.create(
            program_number="09.03.03", program_name="ПИ", start_date="2025-09-01"
        )
        cls.group = Group.objects.create(
            program=program,
            name_group="K3339",
            start_date="2025-09-01",
            end_date="2029-07-01",
        )
        cls.user = CustomUser.objects.create_user(
            username="student", employee_number="123456"
        )
        cls.first = StudentGroup.objects.create(
            user=cls.user,
            group=cls.group,
            start_date="2025-09-01",
            end_date="2026-02-01",
        )

    def test_return_preserves_previous_period(self):
        self.user.user_groups.create(
            group=self.group, start_date="2026-09-01", end_date="2027-02-01"
        )
        self.assertEqual(self.user.user_groups.count(), 2)
        self.first.refresh_from_db()
        self.assertEqual(self.first.end_date.isoformat(), "2026-02-01")

    def test_adjacent_period_allowed_and_open_period_blocks_overlap(self):
        self.user.user_groups.create(group=self.group, start_date="2026-02-01")
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.user.user_groups.create(group=self.group, start_date="2026-09-01")

    def test_invalid_or_overlapping_periods_rejected(self):
        for start, end in (
            ("2025-09-01", "2026-02-01"),
            ("2025-12-01", "2026-03-01"),
            ("2026-04-01", "2026-04-01"),
            ("2026-04-01", "2026-03-01"),
        ):
            with (
                self.subTest(start=start, end=end),
                self.assertRaises(IntegrityError),
                transaction.atomic(),
            ):
                self.user.user_groups.create(
                    group=self.group, start_date=start, end_date=end
                )

    def test_another_student_can_join_same_group(self):
        other = CustomUser.objects.create_user(
            username="other", employee_number="123457"
        )
        other.user_groups.create(
            group=self.group, start_date="2025-09-01", end_date="2026-02-01"
        )
        self.assertEqual(self.group.group_users.count(), 2)
