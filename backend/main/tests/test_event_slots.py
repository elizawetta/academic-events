from datetime import timedelta

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase
from django.utils import timezone

from ..models import EventSlot, StudentEvent
from .base import EventTestCase, create_user


class EventSlotTests(EventTestCase):
    def setUp(self):
        start = timezone.now() + timedelta(days=2)
        self.event = self.create_event(
            is_scheduled=True,
            time_on_one_student=15,
            group_ids=self.group_ids,
            start_time=start.isoformat(),
            end_time=(start + timedelta(hours=1)).isoformat(),
        )
        self.student = create_user(
            "participant",
            "student",
            approval_status="approved",
            approved_by=self.teacher,
            approved_at=timezone.now(),
        )
        self.student.user_groups.create(
            group_id=self.group_ids[0], start_date=timezone.localdate()
        )

    def check_registration(self, path, start_field, slot_field):
        response = self.client.post(
            path,
            {
                "event": self.event.pk,
                start_field: self.event.start_time.isoformat(),
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)
        slot = self.event.slots.get()
        self.assertEqual(slot.start_time, self.event.start_time)
        self.assertEqual(response.data["time"], response.data["start_time"])
        self.assertEqual(response.data["id"], slot.pk)
        published = self.client.patch(
            f"/main/events/{self.event.pk}/", {"status": "published"}
        )
        self.assertEqual(published.status_code, 200, published.data)
        self.client.force_authenticate(self.student)
        response = self.client.post(
            "/main/student-events/",
            {
                "event": self.event.pk,
                "user": self.student.pk,
                slot_field: slot.pk,
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["slot"], slot.pk)
        self.assertEqual(response.data["time"], slot.pk)
        self.assertEqual(slot.student_events.get().user, self.student)

    def test_new_fields(self):
        self.check_registration("/main/event-slots/", "start_time", "slot")

    def test_legacy_fields(self):
        self.check_registration("/main/wrote-time/", "time", "time")

    def test_conflicting_time_fields_rejected(self):
        response = self.client.post(
            "/main/event-slots/",
            {
                "event": self.event.pk,
                "start_time": self.event.start_time.isoformat(),
                "time": self.event.end_time.isoformat(),
            },
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertFalse(self.event.slots.exists())


class EventSlotMigrationTests(TransactionTestCase):
    def test_occupied_slot_preserves_time_registration_and_attendance(self):
        executor = MigrationExecutor(connection)
        target = executor.loader.graph.leaf_nodes()
        state = executor.migrate([("main", "0010_event_cancellation")])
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
                status="published",
                start_time="2027-03-10T10:00:00Z",
                end_time="2027-03-10T11:00:00Z",
            )
            student = model("main", "CustomUser").objects.create(username="student")
            old = model("main", "WroteTime").objects.create(
                event=event, time=event.start_time
            )
            registration = model("main", "StudentEvent").objects.create(
                user=student, event=None, time=old, is_visit=True, note_student="ЛР 1"
            )
        finally:
            MigrationExecutor(connection).migrate(target)
        slot = EventSlot.objects.get(pk=old.pk)
        current = StudentEvent.objects.get(pk=registration.pk)
        self.assertEqual(slot.event_id, event.pk)
        self.assertEqual(slot.start_time, slot.event.start_time)
        self.assertEqual(current.event_id, event.pk)
        self.assertEqual(current.status, "confirmed")
        self.assertEqual(current.confirmed_at, current.created_at)
        self.assertEqual(current.slot, slot)
        self.assertEqual(current.user_id, student.pk)
        self.assertTrue(current.is_visit)
        self.assertEqual(current.note_student, "ЛР 1")
