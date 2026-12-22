from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from ..models import CustomUser, Subject, TeacherSubjects
from .base import create_user


class TeacherSubjectsTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = CustomUser.objects.create_superuser(username="admin")
        cls.teacher = create_user(
            username="lecturer", role="teacher", first_name="Анна", last_name="Орлова"
        )
        cls.student = create_user(username="student", role="student")
        cls.subject = Subject.objects.create(
            subject_number="101", subject_name="Базы данных", type="lecture"
        )
        cls.other = Subject.objects.create(
            subject_number="102", subject_name="Алгоритмы", type="lecture"
        )
        cls.link = TeacherSubjects.objects.create(
            teacher=cls.teacher, subject=cls.subject
        )

    def setUp(self):
        self.client.force_authenticate(user=self.admin)
        self.url = reverse("teachersubjects-list")
        self.detail = reverse("teachersubjects-detail", args=[self.link.pk])
        self.payload = {"teacher_id": self.teacher.pk, "subject_id": self.other.pk}

    def test_list_and_detail_include_related_fields(self):
        expected = {
            "id": self.link.pk,
            "teacher_id": self.teacher.pk,
            "teacher_str": "Анна Орлова",
            "subject_id": self.subject.pk,
            "subject_name": self.subject.subject_name,
        }
        self.assertEqual(self.client.get(self.detail).json(), expected)
        self.assertEqual(self.client.get(self.url).json()["results"], [expected])

    def test_authenticated_student_can_read_assignments(self):
        self.client.force_authenticate(user=self.student)
        self.assertEqual(self.client.get(self.detail).status_code, 200)

    def test_create_assignment(self):
        response = self.client.post(self.url, self.payload, format="json")
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        link = TeacherSubjects.objects.get(pk=response.data["id"])
        self.assertEqual((link.teacher, link.subject), (self.teacher, self.other))

    def test_change_subject(self):
        response = self.client.patch(self.detail, {"subject_id": self.other.pk})
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.link.refresh_from_db()
        self.assertEqual(self.link.subject, self.other)
        self.assertEqual(response.data["subject_name"], self.other.subject_name)

    def test_invalid_assignments_are_rejected(self):
        for fields in (
            {"teacher_id": self.student.pk},
            {"subject_id": -1},
            {"subject_id": self.subject.pk},
        ):
            with self.subTest(fields=fields):
                response = self.client.post(
                    self.url, self.payload | fields, format="json"
                )
                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(TeacherSubjects.objects.count(), 1)

    def test_student_cannot_modify_assignments(self):
        self.client.force_authenticate(user=self.student)
        self.assertEqual(self.client.post(self.url, self.payload).status_code, 403)
        self.assertEqual(self.client.patch(self.detail, self.payload).status_code, 403)
        self.assertEqual(self.client.delete(self.detail).status_code, 403)
        self.assertTrue(TeacherSubjects.objects.filter(pk=self.link.pk).exists())

    def test_delete_assignment(self):
        self.assertEqual(self.client.delete(self.detail).status_code, 204)
        self.assertFalse(TeacherSubjects.objects.filter(pk=self.link.pk).exists())
