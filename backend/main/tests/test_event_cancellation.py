from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from ..models import Event, EventStatus
from .base import EventTestCase, create_user


class CancellationTests(EventTestCase):
    def setUp(self):
        self.event = self.create_event(status="published", group_ids=self.group_ids)
        self.url = reverse("event-detail", args=[self.event.pk])

    def test_server_records_time_and_shows_reason_to_participant(self):
        student = create_user("participant", "student")
        slot = self.event.slots.create(start_time=self.event.start_time)
        registration = self.event.student_events.create(user=student, slot=slot)
        before = timezone.now()
        response = self.client.patch(
            self.url,
            {
                "status": "cancelled",
                "cancelled_at": "2000-01-01T00:00:00Z",
                "cancellation_reason": "  Аудитория закрыта  ",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.event.refresh_from_db()
        self.assertLessEqual(before, self.event.cancelled_at)
        self.assertLessEqual(self.event.cancelled_at, timezone.now())
        self.assertEqual(self.event.status, EventStatus.CANCELLED)
        self.assertEqual(self.event.cancellation_reason, "Аудитория закрыта")
        registration.refresh_from_db()
        self.client.force_authenticate(student)
        detail = self.client.get(self.url)
        listing = self.client.get(reverse("event-list"))
        for data in (response.data, detail.data, listing.data["results"][0]):
            self.assertEqual(
                parse_datetime(data["cancelled_at"]), self.event.cancelled_at
            )
            self.assertEqual(
                data["cancellation_reason"], self.event.cancellation_reason
            )

    def test_optional_reason_and_immutable_cancellation(self):
        self.assertEqual(
            self.client.patch(self.url, {"status": "cancelled"}).status_code, 200
        )
        self.event.refresh_from_db()
        original = self.event.cancelled_at
        self.assertIsNotNone(original)
        retry = self.client.patch(
            self.url, {"status": "cancelled", "cancellation_reason": "x"}
        )
        self.assertEqual(retry.status_code, 400)
        self.event.refresh_from_db()
        self.assertEqual(self.event.cancelled_at, original)
        self.assertEqual(self.event.cancellation_reason, "")

    def test_reason_rejected_without_cancellation(self):
        response = self.client.patch(
            self.url, {"cancellation_reason": "x", "note": "change"}
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("cancellation_reason", response.data)
        self.event.refresh_from_db()
        self.assertEqual(self.event.note, "")
        self.assertIsNone(self.event.cancelled_at)
        response = self.client.post(
            reverse("event-list"),
            {
                "event_name": "Новая встреча",
                "flow": self.flow.pk,
                "start_time": self.event.start_time,
                "end_time": self.event.end_time,
                "cancellation_reason": "x",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("cancellation_reason", response.data)
        self.assertEqual(Event.objects.count(), 1)

    def test_student_cannot_cancel(self):
        self.client.force_authenticate(create_user("student", "student"))
        response = self.client.patch(
            self.url, {"status": "cancelled", "cancellation_reason": "x"}
        )
        self.assertEqual(response.status_code, 403)
        self.event.refresh_from_db()
        self.assertEqual(self.event.status, EventStatus.PUBLISHED)
        self.assertIsNone(self.event.cancelled_at)
        self.assertEqual(self.event.cancellation_reason, "")

    def test_database_rejects_inconsistent_metadata(self):
        for change in (
            {"status": "cancelled"},
            {"cancelled_at": timezone.now()},
            {"status": "draft", "cancellation_reason": "x"},
        ):
            with (
                self.subTest(change=change),
                self.assertRaises(IntegrityError),
                transaction.atomic(),
            ):
                Event.objects.filter(pk=self.event.pk).update(**change)


class CancellationMigrationTests(TransactionTestCase):
    def test_legacy_cancellations_use_last_update_only_for_cancelled_events(self):
        executor = MigrationExecutor(connection)
        target = executor.loader.graph.leaf_nodes()
        state = executor.migrate([("main", "0009_event_type_status_creator")])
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
            old = [
                model("main", "Event").objects.create(
                    flow=flow,
                    event_name="Сдача",
                    status=status,
                    start_time="2027-03-10T10:00:00Z",
                    end_time="2027-03-10T11:00:00Z",
                )
                for status in ("draft", "published", "cancelled")
            ]
        finally:
            MigrationExecutor(connection).migrate(target)
        for previous in old:
            current = Event.objects.get(pk=previous.pk)
            expected = previous.updated_at if previous.status == "cancelled" else None
            self.assertEqual(current.cancelled_at, expected)
            self.assertEqual(current.cancellation_reason, "")
