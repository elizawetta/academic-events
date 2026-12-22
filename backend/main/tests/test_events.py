from django.urls import reverse

from ..models import Event, Flow, Subject, TeacherSubjects
from .base import EventTestCase, create_user


class EventCreationTests(EventTestCase):
    def test_create_without_group_ids(self):
        event = self.create_event()
        self.assertFalse(event.groups.exists())

    def test_create_with_empty_group_ids(self):
        event = self.create_event(group_ids=[])
        self.assertFalse(event.groups.exists())

    def test_create_with_selected_groups(self):
        event = self.create_event(group_ids=self.group_ids)
        self.assertCountEqual(
            event.groups.values_list("group_id", flat=True), self.group_ids
        )


class EventUpdateTests(EventTestCase):
    def setUp(self):
        self.event = self.create_event(group_ids=self.group_ids[:1])
        self.url = reverse("event-detail", args=[self.event.pk])
        self.second = create_user(username="second", role="teacher")
        self.link = TeacherSubjects.objects.create(
            teacher=self.second, subject=self.flow.subject
        )
        self.event.teacher_assignments.create(teacher_subject=self.link)
        self.payload = {
            "event_name": "Экзамен",
            "flow": self.flow.pk,
            "start_time": "2027-03-10T12:00:00Z",
            "end_time": "2027-03-10T13:00:00Z",
        }

    def test_second_teacher_can_put_without_losing_assignments(self):
        self.client.force_authenticate(self.second)
        response = self.client.put(self.url, self.payload, format="json")
        self.assertEqual(response.status_code, 200)
        self.event.refresh_from_db()
        self.assertEqual(self.event.event_name, "Экзамен")
        self.assertEqual(self.event.teacher_assignments.count(), 2)
        self.assertEqual(self.event.groups.get().group_id, self.group_ids[0])

    def test_student_and_unassigned_teacher_cannot_update(self):
        for role in ("student", "teacher"):
            user = create_user(username="other_" + role, role=role)
            if role == "teacher":
                TeacherSubjects.objects.create(teacher=user, subject=self.flow.subject)
            self.client.force_authenticate(user)
            for method in (self.client.put, self.client.patch):
                with self.subTest(role=role, method=method.__name__):
                    response = method(self.url, self.payload, format="json")
                    self.assertEqual(response.status_code, 403)
        self.event.refresh_from_db()
        self.assertEqual(self.event.event_name, "Консультация")

    def test_missing_assignment_does_not_grant_access(self):
        self.event.teacher_assignments.all().delete()
        self.assertEqual(self.client.patch(self.url, {"note": "x"}).status_code, 403)

    def test_partial_time_validation_uses_stored_boundary(self):
        for change in (
            {"start_time": "2027-03-10T11:00:00Z"},
            {"end_time": "2027-03-10T09:00:00Z"},
        ):
            response = self.client.patch(self.url, change | {"note": "x"})
            self.assertEqual(response.status_code, 400)
        self.event.refresh_from_db()
        self.assertEqual(self.event.note, "")

    def test_replace_and_clear_groups(self):
        for ids in (self.group_ids[1:], []):
            response = self.client.patch(self.url, {"group_ids": ids}, format="json")
            self.assertEqual(response.status_code, 200)
            self.assertCountEqual(
                self.event.groups.values_list("group_id", flat=True), ids
            )

    def test_invalid_groups_do_not_change_event(self):
        response = self.client.patch(
            self.url, {"group_ids": [-1], "note": "x"}, format="json"
        )
        self.assertEqual(response.status_code, 400)
        self.event.refresh_from_db()
        self.assertEqual(self.event.note, "")
        self.assertEqual(self.event.groups.get().group_id, self.group_ids[0])

    def test_flow_change_requires_all_teachers_to_teach_new_subject(self):
        subject = Subject.objects.create(
            subject_number="102", subject_name="Алгоритмы", type="lecture"
        )
        flow = Flow.objects.create(
            subject=subject,
            flow_name="А",
            flow_type="lecture",
            start_date=self.flow.start_date,
            end_date=self.flow.end_date,
        )
        TeacherSubjects.objects.create(teacher=self.teacher, subject=subject)
        response = self.client.patch(self.url, {"flow": flow.pk})
        self.assertEqual(response.status_code, 400)
        self.event.refresh_from_db()
        self.assertEqual(self.event.flow_id, self.flow.pk)
        TeacherSubjects.objects.create(teacher=self.second, subject=subject)
        self.assertEqual(
            self.client.patch(self.url, {"flow": flow.pk}).status_code, 200
        )
        self.assertCountEqual(
            self.event.teacher_assignments.filter(
                teacher_subject__subject=subject
            ).values_list("teacher_subject__teacher_id", flat=True),
            [self.teacher.pk, self.second.pk],
        )

    def test_second_teacher_conflict_requires_confirmation(self):
        other = Event.objects.create(
            **(self.payload | {"flow": self.flow, "status": "published"})
        )
        other.teacher_assignments.create(teacher_subject=self.link)
        response = self.client.put(self.url, self.payload, format="json")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(
            response.data["warnings"]["conflicts"][0]["teacher_id"], self.second.pk
        )
        self.event.refresh_from_db()
        self.assertEqual(self.event.event_name, "Консультация")
        response = self.client.put(
            self.url, self.payload | {"confirm_conflicts": True}, format="json"
        )
        self.assertEqual(response.status_code, 200)
        self.event.refresh_from_db()
        self.assertEqual(self.event.event_name, "Экзамен")

    def test_touching_times_allowed_and_stored_groups_checked_on_overlap(self):
        other = Event.objects.create(
            **(self.payload | {"flow": self.flow, "status": "published"})
        )
        other.groups.create(group_id=self.group_ids[0])
        for hour, expected in ((12, 200), (13, 409)):
            response = self.client.patch(
                self.url, {"end_time": f"2027-03-10T{hour}:00:00Z"}
            )
            self.assertEqual(response.status_code, expected)
        self.event.refresh_from_db()
        self.assertEqual(self.event.end_time.hour, 12)
