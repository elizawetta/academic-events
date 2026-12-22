from django.apps import apps
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.forms import UserChangeForm
from django.utils import timezone

from .models import CustomUser, Event, ManagerProgram


@admin.register(Event)
class EventAdmin(admin.ModelAdmin):
    list_display = ("event_name", "event_type", "status", "created_by", "start_time")
    list_filter = ("event_type", "status")
    readonly_fields = ("created_by", "status", "cancelled_at", "cancellation_reason")

    def save_model(self, request, obj, form, change):
        if not change:
            obj.created_by = request.user
        super().save_model(request, obj, form, change)


class ProfileForm(UserChangeForm):
    class Meta(UserChangeForm.Meta):
        model = CustomUser

    def clean(self):
        data = super().clean()
        groups = data.get("groups")
        if groups is not None and not data.get("employee_number"):
            if groups.filter(name__in=["student", "teacher"]).exists():
                self.add_error("employee_number", "Для этой роли нужен номер ИСУ.")
        return data


@admin.register(CustomUser)
class ProfileAdmin(UserAdmin):
    form = ProfileForm
    list_display = (
        *UserAdmin.list_display,
        "approval_status",
        "approved_by",
        "approved_at",
    )
    list_filter = ("approval_status", *UserAdmin.list_filter)
    readonly_fields = ("approval_status", "approved_by", "approved_at")
    actions = ["approve_profiles"]
    fieldsets = UserAdmin.fieldsets + (
        ("Профиль", {"fields": ("employee_number", "middle_name", "tel")}),
        ("Подтверждение", {"fields": readonly_fields}),
    )

    def has_approve_permission(self, request):
        return request.user.is_superuser

    @admin.action(permissions=["approve"], description="Подтвердить выбранные профили")
    def approve_profiles(self, request, queryset):
        now = timezone.now()
        count = (
            queryset.filter(
                approval_status=CustomUser.ApprovalStatus.PENDING, is_active=True
            )
            .exclude(pk=request.user.pk)
            .update(
                approval_status=CustomUser.ApprovalStatus.APPROVED,
                approved_by=request.user,
                approved_at=now,
                updated_at=now,
            )
        )
        self.message_user(request, f"Подтверждено профилей — {count}.")


@admin.register(ManagerProgram)
class ManagerProgramAdmin(admin.ModelAdmin):
    list_display = ("manager", "program")
    list_select_related = ("manager", "program")

    def has_module_permission(self, request):
        return request.user.is_superuser or request.user.has_role(CustomUser.Role.ADMIN)

    def has_view_permission(self, request, obj=None):
        return self.has_module_permission(request)

    def has_add_permission(self, request):
        return self.has_module_permission(request)

    def has_change_permission(self, request, obj=None):
        return self.has_module_permission(request)

    def has_delete_permission(self, request, obj=None):
        return self.has_module_permission(request)


app_models = apps.get_app_config("main").get_models()

for model in app_models:
    try:
        admin.site.register(model)
    except admin.sites.AlreadyRegistered:
        pass
