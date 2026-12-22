from datetime import timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from . import enrollment
from .models import (
    Event,
    EventGroup,
    EventStatus,
    Group,
    RegistrationStatus,
    TeacherSubjects,
    TeacherSubjectsEvent,
)


class EventService:
    """Сервис для управления мероприятиями, включая проверку пересечений
    и создание/обновление мероприятий"""

    @staticmethod
    def visible_events(user):
        events = Event.objects.select_related("created_by", "flow__subject")
        if not user.is_authenticated:
            return events.none()
        if user.is_superuser:
            return events
        visible = Q(status=EventStatus.PUBLISHED) | Q(
            status=EventStatus.CANCELLED, student_events__user=user
        )
        if user.has_role(user.Role.TEACHER):
            visible |= Q(teacher_assignments__teacher_subject__teacher=user)
        return events.filter(visible).distinct()

    @staticmethod
    def validate_publication(event, groups, teacher_ids):
        if not teacher_ids:
            raise ValidationError({"status": "Для публикации нужен преподаватель."})
        if not groups and not event.event_flows.exists():
            raise ValidationError(
                {"group_ids": "Выберите группы или потоки для публикации."}
            )
        if event.is_scheduled:
            minutes = event.time_on_one_student
            if (
                not minutes
                or minutes <= 0
                or minutes > (event.end_time - event.start_time).total_seconds() / 60
            ):
                raise ValidationError(
                    {"time_on_one_student": "Укажите допустимую длительность слота."}
                )
            if not event.slots.filter(
                start_time__gte=event.start_time,
                start_time__lte=event.end_time - timedelta(minutes=minutes),
            ).exists():
                raise ValidationError(
                    {"status": "Для публикации нужен хотя бы один полный слот."}
                )

    @staticmethod
    def check_event_conflict(groups, start_time, end_time, exclude_event_id=None):
        """
        Проверка пересечений мероприятий для групп.
        Возвращает список конфликтующих мероприятий
        """
        conflicting_events = Event.objects.filter(
            status=EventStatus.PUBLISHED,
            start_time__lt=end_time,
            end_time__gt=start_time,
        )

        if exclude_event_id:
            conflicting_events = conflicting_events.exclude(id=exclude_event_id)

        conflicting_events = conflicting_events.filter(
            groups__group__in=groups
        ).distinct()

        return conflicting_events

    @staticmethod
    def get_conflict_warnings(groups, start_time, end_time, exclude_event_id=None):
        """
        Получить предупреждения о пересечениях для групп
        """
        conflicts = EventService.check_event_conflict(
            groups, start_time, end_time, exclude_event_id
        )

        if not conflicts.exists():
            return None

        warnings = []
        for group in groups:
            group_conflicts = conflicts.filter(groups__group=group)
            if group_conflicts.exists():
                warnings.append(
                    {
                        "group_id": group.id,
                        "group_name": group.name_group,
                        "conflicting_events": [
                            {
                                "id": e.id,
                                "name": e.event_name,
                                "start": e.start_time,
                                "end": e.end_time,
                            }
                            for e in group_conflicts
                        ],
                    }
                )

        return warnings

    @staticmethod
    def create_event(data, teacher, groups=None):
        """
        Создание мероприятия с проверкой пересечений
        """
        enrollment.validate_settings(data)
        start_time = data.get("start_time")
        end_time = data.get("end_time")

        warnings = None
        if groups:
            warnings = EventService.get_conflict_warnings(groups, start_time, end_time)

        flow = data.get("flow")
        teacher_subject = TeacherSubjects.objects.filter(
            teacher=teacher, subject=flow.subject
        ).exists()

        if not teacher.has_role(teacher.Role.TEACHER) or not teacher_subject:
            raise ValidationError(
                "Вы не можете создавать мероприятия по этому предмету"
            )

        # Создание мероприятия в транзакции
        with transaction.atomic():
            if data.get("status") == EventStatus.CANCELLED:
                raise ValidationError(
                    {"status": "Нельзя создать отменённое мероприятие."}
                )
            if data.get("cancellation_reason"):
                raise ValidationError(
                    {"cancellation_reason": "Причину можно указать только при отмене."}
                )
            event = Event.objects.create(
                **{**data, "created_by": teacher, "cancelled_at": None}
            )

            TeacherSubjectsEvent.objects.create(
                teacher_subject=TeacherSubjects.objects.get(
                    teacher=teacher, subject=flow.subject
                ),
                event=event,
            )

            if groups:
                for group in groups:
                    EventGroup.objects.create(event=event, group=group)
            if event.status == EventStatus.PUBLISHED:
                EventService.validate_publication(event, groups, [teacher.pk])

        return event, warnings

    @staticmethod
    @transaction.atomic
    def update_event(event_id, data, teacher, groups=None, confirm_conflicts=False):
        event = Event.objects.select_for_update().get(pk=event_id)
        assignments = list(event.teacher_assignments.select_related("teacher_subject"))
        teacher_ids = {a.teacher_subject.teacher_id for a in assignments}
        if not teacher.is_superuser and (
            not teacher.has_role(teacher.Role.TEACHER) or teacher.pk not in teacher_ids
        ):
            raise PermissionDenied("Вы не можете редактировать это мероприятие")

        if event.status == EventStatus.CANCELLED:
            raise ValidationError({"status": "Отменённое мероприятие нельзя изменить."})
        enrollment.validate_settings(data, event)
        new_status = data.get("status", event.status)
        if event.status == EventStatus.PUBLISHED and new_status == EventStatus.DRAFT:
            raise ValidationError(
                {"status": "Нельзя вернуть опубликованное мероприятие в черновики."}
            )
        if (
            new_status == EventStatus.CANCELLED
            and event.status != EventStatus.PUBLISHED
        ):
            raise ValidationError(
                {"status": "Отменить можно только опубликованное мероприятие."}
            )
        if new_status == EventStatus.CANCELLED:
            event.cancelled_at = timezone.now()
        elif data.get("cancellation_reason"):
            raise ValidationError(
                {"cancellation_reason": "Причину можно указать только при отмене."}
            )
        start = data.get("start_time", event.start_time)
        end = data.get("end_time", event.end_time)
        if start >= end:
            raise ValidationError({"end_time": "Окончание должно быть позже начала"})

        if "flow" in data:
            links = {
                link.teacher_id: link
                for link in TeacherSubjects.objects.filter(
                    teacher_id__in=teacher_ids, subject_id=data["flow"].subject_id
                )
            }
            if links.keys() != teacher_ids:
                raise ValidationError(
                    {"flow": "Все преподаватели должны вести дисциплину потока"}
                )

        if groups is None:
            effective_groups = Group.objects.filter(events__event=event)
        else:
            effective_groups = groups

        for key, value in data.items():
            if key not in ("created_by", "created_by_id", "cancelled_at"):
                setattr(event, key, value)
        if new_status == EventStatus.PUBLISHED:
            EventService.validate_publication(event, effective_groups, teacher_ids)

        warnings = []
        if not confirm_conflicts and new_status != EventStatus.CANCELLED:
            warnings = (
                EventService.get_conflict_warnings(
                    effective_groups, start, end, exclude_event_id=event.pk
                )
                or []
            )
            overlaps = (
                TeacherSubjectsEvent.objects.filter(
                    event__status=EventStatus.PUBLISHED,
                    teacher_subject__teacher_id__in=teacher_ids,
                    event__start_time__lt=end,
                    event__end_time__gt=start,
                )
                .exclude(event=event)
                .select_related("teacher_subject", "event")
            )
            for assignment in overlaps:
                other = assignment.event
                warnings.append(
                    {
                        "teacher_id": assignment.teacher_subject.teacher_id,
                        "conflicting_events": [
                            {
                                "id": other.pk,
                                "name": other.event_name,
                                "start": other.start_time,
                                "end": other.end_time,
                            }
                        ],
                    }
                )
            if warnings:
                return None, warnings

        event.save()
        if "flow" in data:
            for assignment in assignments:
                link = links[assignment.teacher_subject.teacher_id]
                if assignment.teacher_subject_id != link.pk:
                    assignment.teacher_subject = link
                    assignment.save(update_fields=["teacher_subject"])

        if groups is not None:
            ids = {group.pk for group in groups}
            event.groups.exclude(group_id__in=ids).delete()
            existing = set(event.groups.values_list("group_id", flat=True))
            EventGroup.objects.bulk_create(
                [EventGroup(event=event, group_id=pk) for pk in ids - existing]
            )
        if event.status == EventStatus.CANCELLED:
            event.student_events.exclude(status=RegistrationStatus.CANCELLED).update(
                status=RegistrationStatus.CANCELLED,
                cancelled_at=event.cancelled_at,
                cancellation_reason=event.cancellation_reason or "Мероприятие отменено",
                updated_at=event.cancelled_at,
            )
        else:
            enrollment.promote(event)
        return event, warnings
