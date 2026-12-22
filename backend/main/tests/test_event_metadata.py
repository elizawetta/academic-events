from datetime import timedelta

from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.db.models.deletion import ProtectedError
from django.test import TransactionTestCase
from django.urls import reverse

from ..models import Event, EventStatus, EventType, TeacherSubjects
from .base import EventTestCase, create_user


class EventMetadataTests(EventTestCase):
    def setUp(self):
        self.student = create_user("student", "student")
        self.list_url = reverse("event-list")

    def detail(self, event):
        return reverse("event-detail", args=[event.pk])

    def test_defaults_and_creator_come_from_server(self):
        event = self.create_event(created_by=self.student.pk)
        self.assertEqual(event.status, EventStatus.DRAFT)
        self.assertEqual(event.event_type, EventType.OTHER)
        self.assertEqual(event.created_by, self.teacher)
        with self.assertRaises(ProtectedError):
            self.teacher.delete()

    def test_co_teacher_cannot_replace_creator(self):
        event = self.create_event(event_type="lab_defense")
        other = create_user("other", "teacher")
        link = TeacherSubjects.objects.create(teacher=other, subject=self.flow.subject)
        event.teacher_assignments.create(teacher_subject=link)
        self.client.force_authenticate(other)
        response = self.client.patch(
            self.detail(event),
            {"created_by": other.pk, "event_type": "exam"},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        event.refresh_from_db()
        self.assertEqual(event.created_by, self.teacher)
        self.assertEqual(event.event_type, EventType.EXAM)
        event.teacher_assignments.exclude(teacher_subject=link).delete()
        self.assertEqual(
            self.client.get(self.detail(event)).data["created_by"], self.teacher.pk
        )

    def test_draft_hidden_until_published(self):
        event = self.create_event(event_type="consultation", group_ids=self.group_ids)
        url = self.detail(event)
        self.assertEqual(self.client.get(self.list_url).data["count"], 1)
        self.client.force_authenticate(self.student)
        self.assertEqual(self.client.get(self.list_url).data["count"], 0)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.client.force_authenticate(self.teacher)
        self.assertEqual(
            self.client.patch(url, {"status": "published"}).status_code, 200
        )
        self.client.force_authenticate(self.student)
        for data in (
            self.client.get(self.list_url).data["results"][0],
            self.client.get(url).data,
        ):
            self.assertEqual(data["status"], "published")
            self.assertEqual(data["event_type"], "consultation")
            self.assertEqual(data["created_by"], self.teacher.pk)
            self.assertEqual(data["created_by_name"], self.teacher.username)

    def test_publication_requires_audience(self):
        event = self.create_event()
        response = self.client.patch(self.detail(event), {"status": "published"})
        self.assertEqual(response.status_code, 400)
        event.refresh_from_db()
        self.assertEqual(event.status, EventStatus.DRAFT)

    def test_scheduled_publication_requires_full_slot(self):
        event = self.create_event(
            group_ids=self.group_ids, is_scheduled=True, time_on_one_student=15
        )
        url = self.detail(event)
        event.slots.create(start_time=event.end_time - timedelta(minutes=5))
        self.assertEqual(
            self.client.patch(url, {"status": "published"}).status_code, 400
        )
        event.slots.create(start_time=event.end_time - timedelta(minutes=15))
        self.assertEqual(
            self.client.patch(url, {"status": "published"}).status_code, 200
        )

    def test_cancellation_is_terminal(self):
        event = self.create_event(status="published", group_ids=self.group_ids)
        url = self.detail(event)
        self.assertEqual(self.client.delete(url).status_code, 403)
        self.assertEqual(self.client.patch(url, {"status": "draft"}).status_code, 400)
        self.assertEqual(
            self.client.patch(url, {"status": "cancelled"}).status_code, 200
        )
        self.assertEqual(
            self.client.patch(url, {"status": "published"}).status_code, 400
        )
        event.refresh_from_db()
        self.assertEqual(event.status, EventStatus.CANCELLED)
        self.assertEqual(self.client.delete(url).status_code, 403)

    def test_invalid_choices_rejected_by_api_and_database(self):
        event = self.create_event()
        for change in ({"event_type": "unknown"}, {"status": "completed"}):
            self.assertEqual(
                self.client.patch(self.detail(event), change).status_code, 400
            )
            with self.assertRaises(IntegrityError), transaction.atomic():
                Event.objects.filter(pk=event.pk).update(**change)

    def test_cannot_register_for_draft_using_slot_id(self):
        event = self.create_event()
        slot = event.slots.create(start_time=event.start_time)
        self.client.force_authenticate(self.student)
        self.assertEqual(self.client.get(reverse("eventslot-list")).data["count"], 0)
        response = self.client.post(
            reverse("studentevent-list"),
            {
                "event": event.pk,
                "user": self.student.pk,
                "slot": slot.pk,
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertFalse(event.student_events.exists())


class EventMigrationTests(TransactionTestCase):
    def test_existing_event_remains_published_without_inventing_creator(self):
        executor = MigrationExecutor(connection)
        target = executor.loader.graph.leaf_nodes()
        state = executor.migrate([("main", "0008_study_periods")])
        try:
            model = state.apps.get_model
            subject = model("main", "Subject").objects.create(
                subject_number="01", subject_name="БД", type="lecture"
            )
            flow = model("main", "Flow").objects.create(
                subject=subject,
                flow_name="Л1",
                flow_type="lecture",
                start_date="2026-09-01",
                end_date="2027-06-30",
            )
            event = model("main", "Event").objects.create(
                flow=flow,
                event_name="Сдача",
                start_time="2027-03-10T10:00:00Z",
                end_time="2027-03-10T11:00:00Z",
            )
        finally:
            MigrationExecutor(connection).migrate(target)
        migrated = Event.objects.get(pk=event.pk)
        self.assertEqual(migrated.status, EventStatus.PUBLISHED)
        self.assertEqual(migrated.event_type, EventType.OTHER)
        self.assertIsNone(migrated.created_by_id)
