"""Registration operations serialize on the event row, including slot creation."""

from datetime import timedelta
from itertools import repeat

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.generics import get_object_or_404

from .models import CustomUser, Event, EventStatus, StudentEvent
from .models import RegistrationStatus as Status


def eligible(user, event):
    if not (
        user.is_active
        and user.approval_status == CustomUser.ApprovalStatus.APPROVED
        and user.has_role(CustomUser.Role.STUDENT)
    ):
        return False
    today = timezone.localdate()
    current = Q(start_date__lte=today) & (
        Q(end_date__isnull=True) | Q(end_date__gt=today)
    )
    return (
        user.user_groups.filter(current, group__events__event=event).exists()
        or user.student_flows.filter(current, flow__event_flows__event=event).exists()
    )


def validate_settings(data, event=None):
    scheduled = data.get("is_scheduled", getattr(event, "is_scheduled", False))
    capacity = data.get("capacity", getattr(event, "capacity", None))
    if capacity is not None and (scheduled or capacity <= 0):
        raise ValidationError(
            {"capacity": "Положительный лимит доступен только без слотов."}
        )
    start = data.get("start_time", getattr(event, "start_time", None))
    if data.get("waitlist_enabled") and not getattr(event, "waitlist_enabled", False):
        if start <= timezone.now() or (event and event.start_time <= timezone.now()):
            raise ValidationError({"waitlist_enabled": "Мероприятие уже началось."})
    if not event:
        return
    if event.waitlist_enabled and data.get("waitlist_enabled") is False:
        raise ValidationError(
            {"waitlist_enabled": "Отключение листа ожидания недоступно."}
        )
    active = event.student_events.exclude(status=Status.CANCELLED)
    if scheduled != event.is_scheduled and active.exists():
        raise ValidationError({"is_scheduled": "У мероприятия есть активные заявки."})
    if (
        capacity is not None
        and capacity < active.filter(status=Status.CONFIRMED).count()
    ):
        raise ValidationError(
            {"capacity": "Лимит меньше числа подтверждённых записей."}
        )


def free_slots(event):
    occupied = event.student_events.filter(status=Status.CONFIRMED, slot__isnull=False)
    duration = timedelta(minutes=event.time_on_one_student or 0)
    return (
        event.slots.filter(
            start_time__gte=event.start_time,
            start_time__lt=event.end_time,
            start_time__lte=event.end_time - duration,
        )
        .exclude(pk__in=occupied.values("slot_id"))
        .order_by("start_time", "pk")
    )


def remaining_capacity(event):
    if event.capacity is None:
        return None
    taken = event.student_events.filter(status=Status.CONFIRMED).count()
    return max(0, event.capacity - taken)


def promote(event):
    """Caller holds the event lock. A skipped candidate does not consume a place."""
    if (
        not event.waitlist_enabled
        or event.status != EventStatus.PUBLISHED
        or timezone.now() >= event.start_time
    ):
        return
    waiting = event.student_events.filter(status=Status.WAITING).select_related("user")
    candidates = iter(waiting.order_by("queued_at", "pk"))
    if event.is_scheduled:
        places = free_slots(event)
    else:
        count = remaining_capacity(event)
        places = repeat(None) if count is None else repeat(None, count)
    for slot in places:
        for entry in candidates:
            now = timezone.now()
            if now >= event.start_time:
                return
            if not eligible(entry.user, event):
                entry.status = Status.CANCELLED
                entry.cancelled_at = now
                entry.cancellation_reason = "Утрачено право участия"
                entry.save()
                continue
            entry.slot = slot
            entry.status = Status.CONFIRMED
            entry.confirmed_at = now
            entry.save()
            break
        else:
            return


def lock_open_event(pk):
    event = get_object_or_404(Event.objects.select_for_update(), pk=pk)
    if event.status != EventStatus.PUBLISHED or timezone.now() >= event.start_time:
        raise ValidationError(
            {"event": "Запись и отмена доступны до начала опубликованного мероприятия."}
        )
    return event


@transaction.atomic
def register(user, event_id, slot=None, note_student=""):
    event = lock_open_event(event_id)
    if not eligible(user, event):
        raise PermissionDenied(
            "Нужен подтверждённый профиль студента и доступ к мероприятию."
        )
    if event.student_events.filter(user=user).exclude(status=Status.CANCELLED).exists():
        raise ValidationError({"event": "У вас уже есть активная заявка."})
    if slot and (not event.is_scheduled or slot.event_id != event.pk):
        raise ValidationError({"slot": "Слот не подходит для этого мероприятия."})
    promote(event)
    if slot:
        if not free_slots(event).filter(pk=slot.pk).exists():
            raise ValidationError({"slot": "Слот недоступен."})
        waiting = False
    elif event.is_scheduled:
        if free_slots(event).exists():
            raise ValidationError({"slot": "Выберите свободный слот."})
        waiting = True
    else:
        waiting = event.capacity is not None and remaining_capacity(event) == 0
    if waiting and not event.waitlist_enabled:
        raise ValidationError({"event": "Свободных мест нет, лист ожидания отключён."})
    now = timezone.now()
    return StudentEvent.objects.create(
        event=event,
        user=user,
        slot=slot,
        note_student=note_student,
        status=Status.WAITING if waiting else Status.CONFIRMED,
        queued_at=now if waiting else None,
        confirmed_at=None if waiting else now,
    )


@transaction.atomic
def cancel(user, registration):
    if registration.user_id != user.pk:
        raise PermissionDenied("Можно отменить только свою заявку.")
    event = lock_open_event(registration.event_id)
    entry = get_object_or_404(event.student_events, pk=registration.pk)
    if entry.status == Status.CANCELLED:
        raise ValidationError("Заявка уже отменена.")
    entry.status = Status.CANCELLED
    entry.cancelled_at = timezone.now()
    entry.cancellation_reason = "Отменено студентом"
    entry.save()
    promote(event)


@transaction.atomic
def add_slot(user, event, start_time):
    event = get_object_or_404(Event.objects.select_for_update(), pk=event.pk)
    if not user.is_superuser and not (
        user.has_role(CustomUser.Role.TEACHER)
        and event.teacher_assignments.filter(teacher_subject__teacher=user).exists()
    ):
        raise PermissionDenied("Добавлять слоты может назначенный преподаватель.")
    if not event.is_scheduled or event.status == EventStatus.CANCELLED:
        raise ValidationError({"event": "Мероприятие не допускает добавления слотов."})
    if not event.start_time <= start_time < event.end_time or (
        event.time_on_one_student
        and event.time_on_one_student
        > (event.end_time - start_time).total_seconds() / 60
    ):
        raise ValidationError({"start_time": "Слот выходит за границы мероприятия."})
    if event.slots.filter(start_time=start_time).exists():
        raise ValidationError({"start_time": "Такой слот уже есть."})
    slot = event.slots.create(start_time=start_time)
    promote(event)
    return slot
