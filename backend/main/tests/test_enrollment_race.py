from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier

from django.contrib.auth.models import Group as Role
from django.db import connections
from django.test import TransactionTestCase
from django.utils import timezone

from ..enrollment import register
from ..models import CustomUser, Event, Flow, Group, Program, Subject


class ConcurrentEnrollmentTests(TransactionTestCase):
    def test_only_one_request_takes_last_place(self):
        now = timezone.now()
        today = timezone.localdate()
        dates = {"start_date": today, "end_date": today + timedelta(days=30)}
        program = Program.objects.create(
            program_number="01", program_name="ПИ", start_date=today
        )
        group = Group.objects.create(name_group="К3339", program=program, **dates)
        subject = Subject.objects.create(
            subject_name="БД", subject_number="01", type="lecture"
        )
        flow = Flow.objects.create(
            flow_name="Л1", flow_type="lecture", subject=subject, **dates
        )
        teacher = CustomUser.objects.create_user(username="teacher")
        event = Event.objects.create(
            event_name="КР",
            flow=flow,
            created_by=teacher,
            capacity=1,
            waitlist_enabled=True,
            status="published",
            start_time=now + timedelta(days=1),
            end_time=now + timedelta(days=2),
        )
        event.groups.create(group=group)
        role, _ = Role.objects.get_or_create(name="student")
        users = []
        for i in range(2):
            user = CustomUser.objects.create_user(
                username=f"student{i}",
                employee_number=str(100000 + i),
                approval_status="approved",
                approved_by=teacher,
                approved_at=now,
            )
            user.groups.add(role)
            user.user_groups.create(group=group, start_date=today)
            users.append(user)

        barrier = Barrier(2)

        def join(user):
            try:
                connections["default"].ensure_connection()
                barrier.wait(timeout=5)
                return register(user, event.pk).status
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(list(pool.map(join, users)), ["confirmed", "waiting"])
