from datetime import date

from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase

from ..models import (
    CustomUser,
    Flow,
    Group,
    Program,
    StudentFlow,
    StudentGroup,
    Subject,
)
from ..serializers import FlowSerializer, GroupSerializer, StudentFlowSerializer

START = date(2026, 9, 1)
END = date(2027, 2, 1)


def create_flow(subject_model, flow_model):
    subject = subject_model.objects.create(
        subject_number="01", subject_name="БД", type="lecture"
    )
    return flow_model.objects.create(
        subject=subject,
        flow_name="Л1",
        flow_type="lecture",
        start_date=START,
        end_date=END,
    )


class StudyPeriodTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.flow = create_flow(Subject, Flow)
        cls.student = CustomUser.objects.create_user(username="student")
        program = Program.objects.create(
            program_number="09.03.03", program_name="ПИ", start_date=START
        )
        cls.group = Group.objects.create(
            program=program, name_group="K3339", start_date=START, end_date=END
        )

    def join(self, start, end=None):
        return StudentFlow.objects.create(
            student=self.student, flow=self.flow, start_date=start, end_date=end
        )

    def test_return_preserves_history_and_allows_adjacent_dates(self):
        first = self.join(START, "2026-10-01")
        self.join("2026-10-01", "2026-11-01")
        self.join("2026-12-01")
        first.refresh_from_db()
        self.assertEqual(first.end_date, date(2026, 10, 1))
        self.assertEqual(self.student.student_flows.count(), 3)

    def test_rejects_overlaps_and_invalid_dates(self):
        self.join("2026-10-01", "2026-11-01")
        for start, end in [
            (START, START),
            (END, START),
            (START, "2026-10-02"),
            ("2026-10-15", None),
            ("2026-10-01", "2026-11-01"),
        ]:
            with (
                self.subTest(start=start, end=end),
                self.assertRaises(IntegrityError),
                transaction.atomic(),
            ):
                self.join(start, end)

    def test_open_period_blocks_second_entry_only_for_same_pair(self):
        self.join(START)
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.join("2026-12-01")
        self.flow.students_in_flow.create(
            student=CustomUser.objects.create_user(username="other"), start_date=START
        )
        self.student.student_flows.create(
            flow=create_flow(Subject, Flow), start_date=START
        )

    def test_database_checks_dates_on_group_and_flow_updates(self):
        for unit in (self.group, self.flow):
            for end in (START, date(2026, 8, 31)):
                with (
                    self.subTest(unit=unit, end=end),
                    self.assertRaises(IntegrityError),
                    transaction.atomic(),
                ):
                    type(unit).objects.filter(pk=unit.pk).update(end_date=end)

    def test_partial_updates_validate_against_existing_date(self):
        for serializer, instance in (
            (GroupSerializer, self.group),
            (FlowSerializer, self.flow),
            (StudentFlowSerializer, self.join(START, END)),
        ):
            for data in ({"start_date": END}, {"end_date": START}):
                with self.subTest(serializer=serializer, data=data):
                    form = serializer(instance, data=data, partial=True)
                    self.assertFalse(form.is_valid())
                    self.assertIn("end_date", form.errors)

    def test_entry_date_required_and_exit_optional(self):
        data = {"student": self.student.pk, "flow": self.flow.pk}
        form = StudentFlowSerializer(data=data)
        self.assertFalse(form.is_valid())
        self.assertIn("start_date", form.errors)
        form = StudentFlowSerializer(data={**data, "start_date": START})
        self.assertTrue(form.is_valid(), form.errors)
        self.assertIsNone(form.save().end_date)

    def test_model_validation_rejects_reversed_period_before_range_lookup(self):
        for membership in (
            StudentFlow(student=self.student, flow=self.flow),
            StudentGroup(user=self.student, group=self.group),
        ):
            membership.start_date = END
            membership.end_date = START
            with (
                self.subTest(model=type(membership)),
                self.assertRaises(ValidationError),
            ):
                membership.full_clean()


class StudyPeriodMigrationTests(TransactionTestCase):
    def test_existing_membership_starts_at_flow_start(self):
        executor = MigrationExecutor(connection)
        target = executor.loader.graph.leaf_nodes()
        state = executor.migrate([("main", "0007_manager_program")])
        try:
            model = state.apps.get_model
            flow = create_flow(model("main", "Subject"), model("main", "Flow"))
            user = model("main", "CustomUser").objects.create(username="legacy")
            old = model("main", "StudentFlow").objects.create(student=user, flow=flow)
        finally:
            MigrationExecutor(connection).migrate(target)
        current = StudentFlow.objects.get(pk=old.pk)
        self.assertEqual(current.start_date, START)
        self.assertIsNone(current.end_date)
        self.assertEqual((current.student_id, current.flow_id), (user.pk, flow.pk))
