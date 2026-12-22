from datetime import timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone

from ..models import RegistrationStatus as Status
from ..models import StudentEvent
from .base import EventTestCase, create_user


class EnrollmentTests(EventTestCase):
    url = "/main/student-events/"

    def setUp(self):
        self.start = timezone.now() + timedelta(days=1)
        self.students = [
            create_user(
                f"student{i}",
                "student",
                approval_status="approved",
                approved_by=self.teacher,
                approved_at=timezone.now(),
            )
            for i in range(4)
        ]
        for user in self.students:
            user.user_groups.create(
                group_id=self.group_ids[0], start_date=timezone.localdate()
            )

    def setup_event(self, scheduled=False, **kwargs):
        self.event = self.create_event(
            group_ids=self.group_ids,
            is_scheduled=scheduled,
            status="draft" if scheduled else "published",
            start_time=self.start.isoformat(),
            end_time=(self.start + timedelta(hours=2)).isoformat(),
            time_on_one_student=15 if scheduled else None,
            **kwargs,
        )
        self.detail = f"/main/events/{self.event.pk}/"
        if scheduled:
            self.slot = self.event.slots.create(start_time=self.start)
            self.change(status="published")

    def change(self, expected=200, **data):
        self.client.force_authenticate(self.teacher)
        result = self.client.patch(self.detail, data, format="json")
        self.assertEqual(result.status_code, expected, result.data)

    def join(self, i, expected=201, **kwargs):
        self.client.force_authenticate(self.students[i])
        response = self.client.post(
            self.url, {"event": self.event.pk, **kwargs}, format="json"
        )
        self.assertEqual(response.status_code, expected, response.data)
        return response.data

    def cancel(self, i, entry, expected=204):
        self.client.force_authenticate(self.students[i])
        response = self.client.delete(f"{self.url}{entry['id']}/")
        self.assertEqual(response.status_code, expected, response.data)

    def test_unlimited_without_slots_and_no_duplicate(self):
        self.setup_event(recommended_number_students=1)
        for i in range(3):
            data = self.join(i)
            self.assertEqual(data["status"], "confirmed")
            self.assertIsNone(data["slot"])
            self.assertIsNotNone(data["confirmed_at"])
        self.join(0, 400)
        self.assertFalse(self.event.slots.exists())

    def test_limit_queue_and_reentry_at_tail(self):
        self.setup_event(capacity=1)
        first = self.join(0)
        self.join(1, 400)
        self.change(waitlist_enabled=True)
        second = self.join(1, status="confirmed")
        self.assertEqual(second["status"], "waiting")
        self.assertIsNone(second["slot"])
        self.assertEqual(second["queue_position"], 1)
        self.assertEqual(self.join(2)["queue_position"], 2)
        self.cancel(2, first, 403)
        self.cancel(0, first)
        promoted = StudentEvent.objects.get(pk=second["id"])
        self.assertEqual(promoted.status, Status.CONFIRMED)
        self.assertIsNotNone(promoted.queued_at)
        self.assertIsNotNone(promoted.confirmed_at)
        self.assertEqual(self.join(0)["queue_position"], 2)
        self.cancel(1, second)
        self.assertEqual(
            self.event.student_events.get(status="confirmed").user, self.students[2]
        )
        self.assertEqual(
            self.event.student_events.filter(status="cancelled").count(), 2
        )

    def test_capacity_increase_and_removal(self):
        self.setup_event(capacity=1, waitlist_enabled=True)
        for i in range(4):
            self.join(i)
        self.change(capacity=2)
        self.assertEqual(
            self.event.student_events.filter(status="confirmed").count(), 2
        )
        self.change(400, capacity=1)
        self.change(400, waitlist_enabled=False)
        self.change(capacity=None)
        self.assertEqual(
            self.event.student_events.filter(status="confirmed").count(), 4
        )

    def test_free_slot_required_then_reallocated_with_history(self):
        self.setup_event(scheduled=True, waitlist_enabled=True)
        self.join(0, 400)
        first = self.join(0, slot=self.slot.pk)
        self.join(0, 400)
        self.join(1, 400, slot=self.slot.pk)
        second = self.join(1)
        self.assertEqual(second["status"], "waiting")
        self.assertIsNone(second["slot"])
        self.cancel(0, first)
        self.assertEqual(self.slot.student_events.count(), 2)
        self.assertEqual(
            self.slot.student_events.get(status="confirmed").user, self.students[1]
        )
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.slot.student_events.create(event=self.event, user=self.students[3])

    def test_new_slot_skips_student_who_lost_access(self):
        self.setup_event(scheduled=True, waitlist_enabled=True)
        self.join(0, slot=self.slot.pk)
        self.join(1)
        self.join(2)
        self.students[1].user_groups.all().delete()
        self.client.force_authenticate(self.teacher)
        response = self.client.post(
            "/main/event-slots/",
            {"event": self.event.pk, "start_time": self.start + timedelta(minutes=15)},
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)
        skipped = self.students[1].student_events.get()
        self.assertEqual(skipped.status, "cancelled")
        self.assertTrue(skipped.cancellation_reason)
        self.assertEqual(
            self.students[2].student_events.get().slot_id, response.data["id"]
        )

    def test_waiting_student_can_leave_and_rejoin(self):
        self.setup_event(capacity=1, waitlist_enabled=True)
        self.join(0)
        waiting = self.join(1)
        self.join(2)
        self.cancel(1, waiting)
        self.assertEqual(self.join(1)["queue_position"], 2)
        listing = self.client.get("/main/events/").data["results"][0]
        self.assertEqual(listing["registered_count"], 1)
        self.assertEqual(listing["waiting_count"], 2)
        self.assertFalse(listing["is_registered"])

    def test_access_and_mode_checks(self):
        self.setup_event()
        self.students[0].user_groups.all().delete()
        self.join(0, 403)
        self.students[0].student_flows.create(
            flow=self.flow, start_date=timezone.localdate()
        )
        self.join(0, 403)
        self.event.event_flows.create(flow=self.flow)
        self.join(0)
        self.join(1, 400, user=self.students[2].pk)
        self.change(400, is_scheduled=True)
        self.change(400, capacity=0)
        self.students[2].approval_status = "pending"
        self.students[2].approved_at = self.students[2].approved_by = None
        self.students[2].save()
        self.join(2, 403)

    def test_event_cancellation_stops_queue(self):
        self.setup_event(capacity=1, waitlist_enabled=True)
        self.join(0)
        self.join(1)
        self.change(status="cancelled", cancellation_reason="Перенос")
        self.assertEqual(
            self.event.student_events.filter(
                status="cancelled",
                cancellation_reason="Перенос",
                cancelled_at__isnull=False,
            ).count(),
            2,
        )
        self.join(2, 400)

    def test_registration_closed_at_start(self):
        self.setup_event(capacity=1, waitlist_enabled=True)
        first = self.join(0)
        self.join(1)
        self.event.start_time = timezone.now()
        self.event.save(update_fields=["start_time"])
        self.cancel(0, first, 400)
        self.join(2, 400)
        self.change(capacity=2)
        self.assertEqual(self.event.student_events.filter(status="waiting").count(), 1)
