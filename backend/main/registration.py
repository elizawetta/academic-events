from django.contrib.auth.models import Group
from django.db import transaction
from djoser.serializers import UserCreatePasswordRetypeSerializer
from rest_framework import serializers

from .models import CustomUser


class RegistrationSerializer(UserCreatePasswordRetypeSerializer):
    class Meta(UserCreatePasswordRetypeSerializer.Meta):
        fields = (*UserCreatePasswordRetypeSerializer.Meta.fields, "employee_number")
        extra_kwargs = {
            **getattr(UserCreatePasswordRetypeSerializer.Meta, "extra_kwargs", {}),
            "employee_number": {
                "required": True,
                "allow_null": False,
                "allow_blank": False,
                "trim_whitespace": False,
            },
        }

    def validate(self, attrs):
        if {"role", "roles", "groups"} & self.initial_data.keys():
            raise serializers.ValidationError({"roles": "Роли назначаются в админке."})
        return super().validate(attrs)

    @transaction.atomic
    def perform_create(self, validated_data):
        user = super().perform_create(validated_data)
        user.groups.add(Group.objects.get(name=CustomUser.Role.STUDENT))
        return user
