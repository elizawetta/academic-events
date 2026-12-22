from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.db.models.signals import m2m_changed
from django.dispatch import receiver

from .models import CustomUser


@receiver(m2m_changed, sender=CustomUser.groups.through)
def require_isu_for_membership(
    sender, instance, action, reverse, pk_set, using, **kwargs
):
    if action != "pre_add" or not pk_set:
        return
    required = (CustomUser.Role.STUDENT, CustomUser.Role.TEACHER)
    if reverse:
        if instance.name not in required:
            return
        user_ids = pk_set
    else:
        if (
            not Group.objects.using(using)
            .filter(pk__in=pk_set, name__in=required)
            .exists()
        ):
            return
        user_ids = [instance.pk]
    if (
        CustomUser.objects.using(using)
        .filter(pk__in=user_ids, employee_number=None)
        .exists()
    ):
        raise ValidationError("Студентам и преподавателям требуется номер ИСУ.")
