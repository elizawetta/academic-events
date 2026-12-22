from django.contrib.auth.models import AbstractUser
from django.contrib.postgres.constraints import ExclusionConstraint
from django.contrib.postgres.fields import DateRangeField, RangeOperators
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models


class CustomUser(AbstractUser):
    class ApprovalStatus(models.TextChoices):
        PENDING = "pending", "Ожидает подтверждения"
        APPROVED = "approved", "Подтверждён"

    approval_status = models.CharField(
        "Статус подтверждения",
        max_length=10,
        choices=ApprovalStatus,
        default=ApprovalStatus.PENDING,
        editable=False,
        db_index=True,
    )
    approved_by = models.ForeignKey(
        "self",
        on_delete=models.PROTECT,
        null=True,
        editable=False,
        related_name="approved_profiles",
        verbose_name="Кто подтвердил",
    )
    approved_at = models.DateTimeField("Дата подтверждения", null=True, editable=False)

    class Role(models.TextChoices):
        ADMIN = "admin", "Администратор"
        TEACHER = "teacher", "Преподаватель"
        STUDENT = "student", "Студент"
        MANAGER = "manager", "Менеджер"

    @property
    def roles(self):
        return sorted(g.name for g in self.groups.all() if g.name in self.Role.values)

    def has_role(self, role):
        return role in self.roles

    def save(self, *args, **kwargs):
        if (
            self.pk
            and not self.employee_number
            and self.groups.filter(
                name__in=[self.Role.STUDENT, self.Role.TEACHER]
            ).exists()
        ):
            raise ValidationError({"employee_number": "Для этой роли нужен номер ИСУ."})
        return super().save(*args, **kwargs)

    employee_number = models.CharField(
        max_length=6,
        unique=True,
        null=True,
        blank=True,
        validators=[
            RegexValidator(r"\A[0-9]{6}\Z", "Номер ИСУ должен содержать ровно 6 цифр.")
        ],
    )
    middle_name = models.CharField(max_length=50, blank=True)
    tel = models.CharField(max_length=15, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["last_name", "first_name", "middle_name"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(employee_number__regex=r"^[0-9]{6}$"),
                name="isu_six_digits",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(
                        approval_status="pending", approved_by=None, approved_at=None
                    )
                    | (
                        models.Q(
                            approval_status="approved",
                            approved_by__isnull=False,
                            approved_at__isnull=False,
                        )
                        & ~models.Q(approved_by=models.F("pk"))
                    )
                ),
                name="consistent_profile_approval",
            ),
        ]

    def __str__(self):
        return f"{self.first_name} {self.last_name} {self.middle_name} ({self.employee_number})"


class Program(models.Model):
    program_number = models.CharField(max_length=8)
    program_name = models.CharField(max_length=100)
    start_date = models.DateField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["program_number"]

    @classmethod
    def for_manager(cls, user):
        if not user.is_authenticated or not user.pk:
            return cls.objects.none()
        return cls.objects.filter(
            manager_assignments__manager=user,
            manager_assignments__manager__is_active=True,
            manager_assignments__manager__groups__name=CustomUser.Role.MANAGER,
        )

    def __str__(self):
        return f"{self.program_name} ({self.program_number})"


class ManagerProgram(models.Model):
    manager = models.ForeignKey(
        CustomUser,
        on_delete=models.CASCADE,
        related_name="program_assignments",
        limit_choices_to={"groups__name": CustomUser.Role.MANAGER},
    )
    program = models.ForeignKey(
        Program,
        on_delete=models.CASCADE,
        related_name="manager_assignments",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["manager", "program"], name="unique_manager_program"
            ),
        ]
        verbose_name = "Назначение менеджера"
        verbose_name_plural = "Назначения менеджеров"

    def save(self, *args, **kwargs):
        # Django checks limit_choices_to during field validation, not on save.
        self.clean_fields()
        return super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.manager} — {self.program}"


class Group(models.Model):
    name_group = models.CharField(max_length=10)
    program = models.ForeignKey(
        Program, on_delete=models.PROTECT, related_name="groups"
    )
    start_date = models.DateField()
    end_date = models.DateField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(end_date__gt=models.F("start_date")),
                name="group_valid_dates",
            ),
        ]
        ordering = ["start_date", "name_group"]

    def __str__(self):
        return f"{self.name_group} ({self.start_date} - {self.end_date})"


class Subject(models.Model):
    subject_number = models.CharField(max_length=10)
    subject_name = models.CharField(max_length=100)
    type = models.CharField(max_length=20)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["subject_name"]

    def __str__(self):
        return self.subject_name


class TeacherSubjects(models.Model):
    subject = models.ForeignKey(
        Subject, on_delete=models.PROTECT, related_name="teachers"
    )
    teacher = models.ForeignKey(
        CustomUser, on_delete=models.CASCADE, related_name="teacher_subjects"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("subject", "teacher")
        ordering = ["subject__subject_name"]

    def __str__(self):
        return f"{self.teacher.first_name} {self.teacher.last_name} - {self.subject.subject_name}"


class TeacherSubjectsEvent(models.Model):
    teacher_subject = models.ForeignKey(
        TeacherSubjects, on_delete=models.CASCADE, related_name="events"
    )
    event = models.ForeignKey(
        "Event", on_delete=models.CASCADE, related_name="teacher_assignments"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("teacher_subject", "event")
        ordering = ["event__start_time"]

    def __str__(self):
        return f"{self.teacher_subject} - {self.event}"


class Flow(models.Model):
    subject = models.ForeignKey(Subject, on_delete=models.PROTECT, related_name="flows")
    flow_name = models.CharField(max_length=100)
    start_date = models.DateField(db_index=True)
    end_date = models.DateField()
    flow_type = models.CharField(max_length=20)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(end_date__gt=models.F("start_date")),
                name="flow_valid_dates",
            ),
        ]
        ordering = ["flow_name", "start_date"]

    def __str__(self):
        return self.flow_name


def _membership_constraints(prefix, user_field, unit_field):
    return [
        models.CheckConstraint(
            condition=models.Q(end_date__isnull=True)
            | models.Q(end_date__gt=models.F("start_date")),
            name=f"{prefix}_valid_dates",
        ),
        ExclusionConstraint(
            name=f"{prefix}_no_overlap",
            expressions=[
                (user_field, RangeOperators.EQUAL),
                (unit_field, RangeOperators.EQUAL),
                (
                    models.Func(
                        "start_date",
                        "end_date",
                        function="DATERANGE",
                        output_field=DateRangeField(),
                    ),
                    RangeOperators.OVERLAPS,
                ),
            ],
        ),
    ]


class MembershipPeriod(models.Model):
    start_date = models.DateField()
    end_date = models.DateField(null=True, blank=True)

    class Meta:
        abstract = True

    def clean_fields(self, exclude=None):
        super().clean_fields(exclude=exclude)
        if exclude and {"start_date", "end_date"}.intersection(exclude):
            return
        # Reject reversed dates before PostgreSQL constructs the exclusion range.
        if self.end_date and self.end_date <= self.start_date:
            raise ValidationError(
                {"end_date": "Дата выхода должна быть позже даты вступления."}
            )


class StudentFlow(MembershipPeriod):
    student = models.ForeignKey(
        CustomUser, on_delete=models.CASCADE, related_name="student_flows"
    )
    flow = models.ForeignKey(
        Flow, on_delete=models.CASCADE, related_name="students_in_flow"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = _membership_constraints("student_flow", "student", "flow")

    def __str__(self):
        return f"{self.flow.flow_name} - {self.student.employee_number}"


class EventType(models.TextChoices):
    CONSULTATION = "consultation", "Консультация"
    LAB_DEFENSE = "lab_defense", "Защита лабораторной работы"
    TEST = "test", "Контрольная работа"
    EXAM = "exam", "Экзамен"
    CREDIT = "credit", "Зачёт"
    OTHER = "other", "Другое"


class EventStatus(models.TextChoices):
    DRAFT = "draft", "Черновик"
    PUBLISHED = "published", "Опубликовано"
    CANCELLED = "cancelled", "Отменено"


class Event(models.Model):
    flow = models.ForeignKey(Flow, on_delete=models.CASCADE, related_name="events")
    event_name = models.CharField(max_length=100)
    event_type = models.CharField(
        max_length=20, choices=EventType, default=EventType.OTHER
    )
    status = models.CharField(
        max_length=12, choices=EventStatus, default=EventStatus.DRAFT
    )
    cancelled_at = models.DateTimeField(null=True, blank=True, editable=False)
    cancellation_reason = models.TextField(blank=True)
    created_by = models.ForeignKey(
        CustomUser,
        on_delete=models.PROTECT,
        related_name="created_events",
        null=True,
        editable=False,
    )
    start_time = models.DateTimeField(db_index=True)
    end_time = models.DateTimeField()
    recommended_number_students = models.IntegerField(null=True, blank=True)
    capacity = models.PositiveIntegerField(null=True, blank=True)
    waitlist_enabled = models.BooleanField(default=False)
    note = models.CharField(max_length=512, blank=True)
    is_scheduled = models.BooleanField(default=False)
    time_on_one_student = models.IntegerField(null=True, blank=True)
    event_location = models.CharField(max_length=300, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["start_time", "event_name"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(capacity__isnull=True)
                | models.Q(is_scheduled=False, capacity__gt=0),
                name="event_general_capacity",
            ),
            models.CheckConstraint(
                condition=models.Q(event_type__in=EventType.values),
                name="event_type_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(status__in=EventStatus.values),
                name="event_status_valid",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(status=EventStatus.CANCELLED, cancelled_at__isnull=False)
                    | (
                        ~models.Q(status=EventStatus.CANCELLED)
                        & models.Q(cancelled_at__isnull=True, cancellation_reason="")
                    )
                ),
                name="event_cancellation_consistent",
            ),
        ]

    def __str__(self):
        return f"{self.event_name}"


class EventSlot(models.Model):
    start_time = models.DateTimeField()
    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="slots")

    class Meta:
        ordering = ["event__start_time", "start_time"]

    def __str__(self):
        return f"{self.event} - {self.start_time}"


class RegistrationStatus(models.TextChoices):
    CONFIRMED = "confirmed", "Подтверждена"
    WAITING = "waiting", "В очереди"
    CANCELLED = "cancelled", "Отменена"


class StudentEvent(models.Model):
    event = models.ForeignKey(
        Event,
        on_delete=models.PROTECT,
        related_name="student_events",
    )
    slot = models.ForeignKey(
        EventSlot,
        on_delete=models.PROTECT,
        related_name="student_events",
        null=True,
        blank=True,
    )
    status = models.CharField(
        max_length=12, choices=RegistrationStatus, default=RegistrationStatus.CONFIRMED
    )
    queued_at = models.DateTimeField(null=True, blank=True)
    confirmed_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancellation_reason = models.TextField(blank=True)
    note_student = models.CharField(max_length=255, blank=True)
    note_teacher = models.CharField(max_length=255, blank=True)
    is_visit = models.BooleanField(default=False)
    user = models.ForeignKey(
        CustomUser, on_delete=models.CASCADE, related_name="student_events"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["event__start_time", "created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["event", "user"],
                condition=~models.Q(status=RegistrationStatus.CANCELLED),
                name="one_active_registration_per_student",
            ),
            models.UniqueConstraint(
                fields=["slot"],
                condition=models.Q(status=RegistrationStatus.CONFIRMED),
                name="one_confirmed_registration_per_slot",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    status=RegistrationStatus.WAITING,
                    slot__isnull=True,
                    queued_at__isnull=False,
                    confirmed_at__isnull=True,
                )
                | models.Q(
                    status__in=[
                        RegistrationStatus.CONFIRMED,
                        RegistrationStatus.CANCELLED,
                    ]
                ),
                name="registration_valid_status_and_queue",
            ),
        ]

    def __str__(self):
        return f"{self.event} - {self.user}"


class StudentGroup(MembershipPeriod):
    user = models.ForeignKey(
        CustomUser, on_delete=models.CASCADE, related_name="user_groups"
    )
    group = models.ForeignKey(
        Group, on_delete=models.CASCADE, related_name="group_users"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = _membership_constraints("student_group", "user", "group")
        ordering = ["user__last_name", "user__first_name", "start_date"]

    def __str__(self):
        return f"{self.user.employee_number} - {self.group.name_group}"


class ProgramSubjects(models.Model):
    program = models.ForeignKey(
        Program, on_delete=models.CASCADE, related_name="program_subjects"
    )
    subject = models.ForeignKey(
        Subject, on_delete=models.PROTECT, related_name="subject_programs"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("program", "subject")
        ordering = ["program__program_number", "subject__subject_name"]

    def __str__(self):
        return f"{self.program.program_name} - {self.subject.subject_name}"


class EventGroup(models.Model):
    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="groups")
    group = models.ForeignKey(Group, on_delete=models.CASCADE, related_name="events")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("event", "group")
        ordering = ["event__start_time", "group__name_group"]

    def __str__(self):
        return f"{self.event} - {self.group.name_group}"


class EventFlow(models.Model):
    event = models.ForeignKey(
        Event, on_delete=models.CASCADE, related_name="event_flows"
    )
    flow = models.ForeignKey(Flow, on_delete=models.CASCADE, related_name="event_flows")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("event", "flow")
        ordering = ["event__start_time", "flow__flow_name"]

    def __str__(self):
        return f"{self.event} - {self.flow.flow_name}"
