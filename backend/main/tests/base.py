from django.contrib.auth.models import Group as AuthGroup
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from ..models import CustomUser, Event, Flow, Group, Program, Subject, TeacherSubjects


def create_user(username, role, **kwargs):
    user = CustomUser.objects.create_user(
        username=username,
        employee_number=str(100000 + CustomUser.objects.count()),
        **kwargs,
    )
    user.groups.add(AuthGroup.objects.get(name=role))
    return user


class EventTestCase(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.teacher = create_user(username="teacher", role="teacher")
        subject = Subject.objects.create(
            subject_number="101", subject_name="Базы данных", type="lecture"
        )
        TeacherSubjects.objects.create(teacher=cls.teacher, subject=subject)
        dates = {"start_date": "2026-09-01", "end_date": "2027-06-30"}
        cls.flow = Flow.objects.create(
            subject=subject, flow_name="БД", flow_type="lecture", **dates
        )
        program = Program.objects.create(
            program_number="09.03.03",
            program_name="Прикладная информатика",
            start_date=dates["start_date"],
        )
        cls.group_ids = [
            Group.objects.create(name_group=name, program=program, **dates).pk
            for name in ("K3339", "K3340")
        ]

    def create_event(self, **fields):
        self.client.force_authenticate(user=self.teacher)
        response = self.client.post(
            reverse("event-list"),
            {
                "flow": self.flow.pk,
                "event_name": "Консультация",
                "start_time": "2027-03-10T10:00:00Z",
                "end_time": "2027-03-10T11:00:00Z",
                **fields,
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        return Event.objects.get()
