from rest_framework import filters, permissions, status, viewsets
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from . import enrollment
from .models import (
    CustomUser,
    Event,
    EventSlot,
    EventStatus,
    Group,
    Program,
    StudentEvent,
    Subject,
    TeacherSubjects,
)
from .serializers import (
    CustomUserCreateSerializer,
    CustomUserListSerializer,
    CustomUserSerializer,
    EventCreateSerializer,
    EventListSerializer,
    EventSerializer,
    EventSlotSerializer,
    EventUpdateSerializer,
    GroupSerializer,
    ProgramSerializer,
    StudentEventSerializer,
    SubjectSerializer,
    TeacherSubjectsSerializer,
)
from .services import EventService


class ProfileAccess(permissions.IsAuthenticated):
    def has_object_permission(self, request, view, obj):
        return (
            request.method in permissions.SAFE_METHODS
            or request.user.is_superuser
            or request.user.pk == obj.pk
        )


class CustomUserViewSet(viewsets.ModelViewSet):
    queryset = CustomUser.objects.prefetch_related("groups")
    serializer_class = CustomUserSerializer
    permission_classes = [ProfileAccess]
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ["first_name", "last_name", "email", "employee_number"]
    ordering_fields = ["last_name", "created_at"]

    def get_permissions(self):
        if self.action == "create":
            return [permissions.AllowAny()]
        return super().get_permissions()

    def get_serializer_class(self):
        if self.action == "create":
            return CustomUserCreateSerializer
        if self.action == "list":
            return CustomUserListSerializer
        return CustomUserSerializer


class ProgramViewSet(viewsets.ModelViewSet):
    queryset = Program.objects.all()
    serializer_class = ProgramSerializer


class GroupViewSet(viewsets.ModelViewSet):
    queryset = Group.objects.all()
    serializer_class = GroupSerializer


class SubjectViewSet(viewsets.ModelViewSet):
    queryset = Subject.objects.all()
    serializer_class = SubjectSerializer


class CanManageTeacherSubjects(permissions.BasePermission):
    def has_permission(self, request, view):
        # Program-scoped permission checks for managers are still pending.
        return request.method in permissions.SAFE_METHODS or request.user.is_superuser


class TeacherSubjectsViewSet(viewsets.ModelViewSet):
    permission_classes = [permissions.IsAuthenticated, CanManageTeacherSubjects]
    queryset = TeacherSubjects.objects.select_related("teacher", "subject")
    serializer_class = TeacherSubjectsSerializer


class EventSlotViewSet(viewsets.ModelViewSet):
    queryset = EventSlot.objects.all()
    serializer_class = EventSlotSerializer
    http_method_names = ["get", "post", "head", "options"]

    def perform_create(self, serializer):
        serializer.instance = enrollment.add_slot(
            self.request.user, **serializer.validated_data
        )

    def get_queryset(self):
        return self.queryset.filter(
            event__in=EventService.visible_events(self.request.user)
        )


class EventViewSet(viewsets.ModelViewSet):
    queryset = Event.objects.all()
    serializer_class = EventSerializer

    def get_queryset(self):
        if self.action in ("update", "partial_update"):
            # The service checks assignments under a row lock and returns 403.
            return self.queryset.all()
        return EventService.visible_events(self.request.user)

    def perform_destroy(self, instance):
        if instance.status != EventStatus.DRAFT:
            raise PermissionDenied("Удалить можно только черновик мероприятия.")
        super().perform_destroy(instance)

    def get_serializer_class(self):
        if self.action == "create":
            return EventCreateSerializer
        elif self.action == "list":
            return EventListSerializer
        elif self.action in ("update", "partial_update"):
            return EventUpdateSerializer
        return EventSerializer

    def update(self, request, *args, **kwargs):
        instance = self.get_object()
        serializer = self.get_serializer(
            instance, data=request.data, partial=kwargs.get("partial", False)
        )
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        event, warnings = EventService.update_event(
            instance.pk,
            data,
            request.user,
            groups=data.pop("group_ids", None),
            confirm_conflicts=data.pop("confirm_conflicts", False),
        )
        if warnings:
            return Response(
                {
                    "warnings": {
                        "message": "Для сохранения подтвердите пересечения расписания",
                        "conflicts": warnings,
                    }
                },
                status=status.HTTP_409_CONFLICT,
            )
        return Response(self.get_serializer(event).data)

    def perform_create(self, serializer):
        """Создание мероприятия с проверками"""
        group_ids = serializer.validated_data.pop("group_ids", [])
        groups = Group.objects.filter(id__in=group_ids)

        event, warnings = EventService.create_event(
            serializer.validated_data, self.request.user, groups
        )
        serializer.instance = event

        if warnings:
            self.warnings = warnings

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        self.perform_create(serializer)

        headers = self.get_success_headers(serializer.data)
        response_data = serializer.data

        if hasattr(self, "warnings") and self.warnings:
            response_data["warnings"] = {
                "message": "Обнаружены пересечения с существующими мероприятиями",
                "conflicts": self.warnings,
            }

        return Response(response_data, status=status.HTTP_201_CREATED, headers=headers)


class StudentEventViewSet(viewsets.ModelViewSet):
    queryset = StudentEvent.objects.all()
    serializer_class = StudentEventSerializer

    def perform_destroy(self, instance):
        enrollment.cancel(self.request.user, instance)

    def perform_update(self, serializer):
        if serializer.instance.user_id != self.request.user.pk:
            raise PermissionDenied("Нельзя менять чужую заявку.")
        instance = serializer.instance
        if "note_student" in serializer.validated_data:
            instance.note_student = serializer.validated_data["note_student"]
            instance.save(update_fields=["note_student", "updated_at"])

    def get_queryset(self):
        return self.queryset.filter(
            event__in=EventService.visible_events(self.request.user)
        )
