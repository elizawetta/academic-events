from django.db import models
from rest_framework import serializers

from . import enrollment
from .models import (
    CustomUser,
    Event,
    EventFlow,
    EventGroup,
    EventSlot,
    Flow,
    Group,
    Program,
    ProgramSubjects,
    RegistrationStatus,
    StudentEvent,
    StudentFlow,
    StudentGroup,
    Subject,
    TeacherSubjects,
    TeacherSubjectsEvent,
)
from .registration import RegistrationSerializer


class UserNumberSerializer(serializers.ModelSerializer):
    class Meta:
        extra_kwargs = {
            "employee_number": {"allow_blank": False, "trim_whitespace": False}
        }


class CustomUserSerializer(UserNumberSerializer):
    """Чтение/обновление юзера"""

    roles = serializers.ListField(child=serializers.CharField(), read_only=True)
    full_name = serializers.SerializerMethodField()

    class Meta(UserNumberSerializer.Meta):
        model = CustomUser
        fields = [
            "id",
            "username",
            "email",
            "first_name",
            "last_name",
            "middle_name",
            "employee_number",
            "approval_status",
            "approved_at",
            "roles",
            "tel",
            "full_name",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "created_at",
            "updated_at",
            "approval_status",
            "approved_at",
        ]

    def validate(self, attrs):
        if {"approval_status", "approved_by", "approved_at"} & self.initial_data.keys():
            raise serializers.ValidationError(
                {"approval_status": "Подтверждение профиля нельзя изменить вручную."}
            )
        if {"role", "roles", "groups"} & self.initial_data.keys():
            raise serializers.ValidationError({"roles": "Роли назначаются в админке."})
        if (
            self.instance
            and attrs.get("employee_number", self.instance.employee_number) is None
        ):
            if set(self.instance.roles) & {
                CustomUser.Role.STUDENT,
                CustomUser.Role.TEACHER,
            }:
                raise serializers.ValidationError(
                    {"employee_number": "Для этой роли нужен номер ИСУ."}
                )
        return attrs

    def get_full_name(self, obj):
        parts = [obj.last_name, obj.first_name, obj.middle_name]
        return " ".join(filter(None, parts))


class CustomUserCreateSerializer(RegistrationSerializer):
    class Meta(RegistrationSerializer.Meta):
        fields = (
            *RegistrationSerializer.Meta.fields,
            "first_name",
            "last_name",
            "middle_name",
            "tel",
        )


class CustomUserListSerializer(serializers.ModelSerializer):
    """Сокращенный для списка юзеров"""

    roles = serializers.ListField(child=serializers.CharField(), read_only=True)
    full_name = serializers.SerializerMethodField()

    class Meta:
        model = CustomUser
        fields = ["id", "username", "full_name", "email", "roles", "employee_number"]

    def get_full_name(self, obj):
        parts = [obj.last_name, obj.first_name, obj.middle_name]
        return " ".join(filter(None, parts))


class EventSerializer(serializers.ModelSerializer):
    created_by_name = serializers.SerializerMethodField()

    class Meta:
        model = Event
        fields = "__all__"
        read_only_fields = ("created_by",)

    def get_created_by_name(self, obj):
        if obj.created_by_id:
            return obj.created_by.get_full_name() or obj.created_by.username
        return None


class EventCreateSerializer(EventSerializer):
    """Создание мероприятия"""

    group_ids = serializers.ListField(
        child=serializers.IntegerField(),
        write_only=True,
        required=False,
        allow_empty=True,
        help_text="Список ID групп для проверки пересечений (опционально)",
    )

    class Meta:
        model = Event
        fields = [
            "id",
            "created_by",
            "created_by_name",
            "event_type",
            "status",
            "cancelled_at",
            "cancellation_reason",
            "is_scheduled",
            "flow",
            "event_name",
            "start_time",
            "end_time",
            "capacity",
            "waitlist_enabled",
            "recommended_number_students",
            "note",
            "event_location",
            "time_on_one_student",
            "group_ids",
        ]

    def validate(self, data):
        if data["start_time"] >= data["end_time"]:
            raise serializers.ValidationError(
                "Время окончания должно быть позже времени начала"
            )

        group_ids = data.get("group_ids")
        if group_ids is not None:
            existing_groups = Group.objects.filter(id__in=group_ids)
            if len(existing_groups) != len(group_ids):
                raise serializers.ValidationError("Некоторые группы не найдены")

        return data


class EventListSerializer(EventSerializer):
    """Список мероприятий со статистикой"""

    flow_name = serializers.CharField(source="flow.flow_name", read_only=True)
    subject_name = serializers.CharField(
        source="flow.subject.subject_name", read_only=True
    )
    teachers = serializers.SerializerMethodField()
    registered_count = serializers.SerializerMethodField()
    waiting_count = serializers.SerializerMethodField()
    is_registered = serializers.SerializerMethodField()
    groups = serializers.StringRelatedField(
        many=True, source="groups.group", read_only=True
    )

    class Meta:
        model = Event
        fields = [
            "id",
            "created_by",
            "created_by_name",
            "event_type",
            "status",
            "cancelled_at",
            "cancellation_reason",
            "event_name",
            "flow_name",
            "subject_name",
            "start_time",
            "end_time",
            "event_location",
            "teachers",
            "registered_count",
            "waiting_count",
            "is_scheduled",
            "is_registered",
            "capacity",
            "waitlist_enabled",
            "recommended_number_students",
            "groups",
            "note",
        ]

    def get_teachers(self, obj):
        teachers = CustomUser.objects.filter(
            teacher_subjects__events__event=obj
        ).distinct()
        return [f"{t.last_name} {t.first_name}" for t in teachers]

    def get_registered_count(self, obj):
        return obj.student_events.filter(status=RegistrationStatus.CONFIRMED).count()

    def get_waiting_count(self, obj):
        return obj.student_events.filter(status=RegistrationStatus.WAITING).count()

    def get_is_registered(self, obj):
        request = self.context.get("request")
        if request and request.user.is_authenticated:
            return obj.student_events.filter(
                user=request.user, status=RegistrationStatus.CONFIRMED
            ).exists()
        return False


class ProgramSerializer(serializers.ModelSerializer):
    class Meta:
        model = Program
        fields = "__all__"


class DatePeriodSerializer(serializers.ModelSerializer):
    def validate(self, attrs):
        start = attrs.get("start_date", getattr(self.instance, "start_date", None))
        end = attrs.get("end_date", getattr(self.instance, "end_date", None))
        if start and end and end <= start:
            raise serializers.ValidationError(
                {"end_date": "Дата окончания должна быть позже даты начала."}
            )
        return attrs


class GroupSerializer(DatePeriodSerializer):
    class Meta:
        model = Group
        fields = "__all__"


class SubjectSerializer(serializers.ModelSerializer):
    class Meta:
        model = Subject
        fields = "__all__"


class TeacherSubjectsSerializer(serializers.ModelSerializer):
    subject_id = serializers.PrimaryKeyRelatedField(
        source="subject", queryset=Subject.objects.all()
    )
    subject_name = serializers.CharField(source="subject.subject_name", read_only=True)
    teacher_id = serializers.PrimaryKeyRelatedField(
        source="teacher",
        queryset=CustomUser.objects.filter(groups__name=CustomUser.Role.TEACHER),
    )
    teacher_str = serializers.CharField(source="teacher.get_full_name", read_only=True)

    class Meta:
        model = TeacherSubjects
        fields = [
            "id",
            "subject_id",
            "subject_name",
            "teacher_id",
            "teacher_str",
        ]


class TeacherSubjectsEventSerializer(serializers.ModelSerializer):
    class Meta:
        model = TeacherSubjectsEvent
        fields = "__all__"


class FlowSerializer(DatePeriodSerializer):
    class Meta:
        model = Flow
        fields = "__all__"


class StudentFlowSerializer(DatePeriodSerializer):
    class Meta:
        model = StudentFlow
        fields = "__all__"


class EventUpdateSerializer(EventSerializer):
    group_ids = serializers.PrimaryKeyRelatedField(
        queryset=Group.objects.all(), many=True, required=False, write_only=True
    )
    confirm_conflicts = serializers.BooleanField(required=False, write_only=True)

    def validate_group_ids(self, groups):
        if len(set(groups)) != len(groups):
            raise serializers.ValidationError("Группы не должны повторяться")
        return groups


class LegacyTimeMixin:
    """Accept the old API key without bypassing the model field validators."""

    def to_internal_value(self, data):
        if hasattr(data, "keys") and "time" in data:
            field = self.time_field
            if field in data and str(data[field]) != str(data["time"]):
                raise serializers.ValidationError(
                    {"time": f"Значения time и {field} различаются."}
                )
            data = data.copy()
            data[field] = data["time"]
        return super().to_internal_value(data)


class EventSlotSerializer(LegacyTimeMixin, serializers.ModelSerializer):
    time_field = "start_time"
    time = serializers.DateTimeField(source="start_time", read_only=True)

    def validate_event(self, event):
        from .services import EventService

        if (
            not EventService.visible_events(self.context["request"].user)
            .filter(pk=event.pk)
            .exists()
        ):
            raise serializers.ValidationError("Мероприятие недоступно.")
        return event

    class Meta:
        model = EventSlot
        fields = "__all__"


class StudentEventSerializer(LegacyTimeMixin, serializers.ModelSerializer):
    time_field = "slot"
    time = serializers.IntegerField(source="slot_id", read_only=True)

    queue_position = serializers.SerializerMethodField()

    class Meta:
        model = StudentEvent
        fields = "__all__"
        read_only_fields = (
            "user",
            "status",
            "queued_at",
            "confirmed_at",
            "cancelled_at",
            "cancellation_reason",
            "note_teacher",
            "is_visit",
        )
        validators = []  # Active uniqueness is checked under the event lock.

    def get_queue_position(self, obj):
        if obj.status != RegistrationStatus.WAITING:
            return None
        return obj.event.student_events.filter(
            models.Q(queued_at__lt=obj.queued_at)
            | models.Q(queued_at=obj.queued_at, pk__lte=obj.pk),
            status=RegistrationStatus.WAITING,
        ).count()

    def validate(self, attrs):
        user = self.context["request"].user
        if "user" in self.initial_data and str(self.initial_data["user"]) != str(
            user.pk
        ):
            raise serializers.ValidationError(
                {"user": "Записаться можно только за себя."}
            )
        if self.instance and any(key in attrs for key in ("event", "slot")):
            raise serializers.ValidationError(
                "Для смены времени отмените запись и запишитесь заново."
            )
        return attrs

    def create(self, validated_data):
        return enrollment.register(
            self.context["request"].user,
            validated_data.pop("event").pk,
            **validated_data,
        )

    def to_representation(self, instance):
        data = super().to_representation(instance)
        user = self.context["request"].user
        if (
            not user.is_superuser
            and not instance.event.teacher_assignments.filter(
                teacher_subject__teacher=user
            ).exists()
        ):
            data.pop("note_teacher", None)
            if instance.user_id != user.pk:
                for key in ("note_student", "is_visit", "cancellation_reason"):
                    data.pop(key, None)
        return data


class UserGroupSerializer(DatePeriodSerializer):
    class Meta:
        model = StudentGroup
        fields = "__all__"


class ProgramSubjectsSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProgramSubjects
        fields = "__all__"


class EventGroupSerializer(serializers.ModelSerializer):
    class Meta:
        model = EventGroup
        fields = "__all__"


class EventFlowSerializer(serializers.ModelSerializer):
    class Meta:
        model = EventFlow
        fields = "__all__"
