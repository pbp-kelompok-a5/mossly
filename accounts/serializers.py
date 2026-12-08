"""Kontrak JSON Accounts, memakai validasi form web yang sudah ada."""
from django.contrib.auth import get_user_model
from django.core.exceptions import NON_FIELD_ERRORS
from rest_framework import serializers
from rest_framework.settings import api_settings

from carbon.models import TransportMode
from .forms import DeleteAccountForm, LoginForm, PreferencesForm, ProfileForm, RegisterForm
from .models import UserProfile


def form_errors(form):
    """Ubah error Django Form ke bentuk error field standar DRF."""
    return {
        api_settings.NON_FIELD_ERRORS_KEY if name == NON_FIELD_ERRORS else name: list(messages)
        for name, messages in form.errors.items()
    }


class RegisterSerializer(serializers.ModelSerializer):
    # Deklarasi eksplisit memberi RegisterForm kesempatan menjalankan normalisasi
    # username, validasi email, umur, dan password persis seperti registrasi web.
    username = serializers.CharField()
    email = serializers.CharField()
    display_name = serializers.CharField(write_only=True)
    # Rentang PositiveSmallIntegerField harus aman juga saat deploy PostgreSQL.
    umur = serializers.IntegerField(write_only=True, min_value=18, max_value=32767)
    password1 = serializers.CharField(write_only=True, trim_whitespace=False)
    password2 = serializers.CharField(write_only=True, trim_whitespace=False)

    class Meta:
        model = get_user_model()
        fields = ("username", "email", "display_name", "umur", "password1", "password2")

    def validate(self, attrs):
        self.registration_form = RegisterForm(data=attrs)
        if not self.registration_form.is_valid():
            raise serializers.ValidationError(form_errors(self.registration_form))
        return attrs

    def create(self, validated_data):
        # save() form melakukan hashing password dan menyimpan UserProfile.
        return self.registration_form.save()


class LoginSerializer(serializers.Serializer):
    username = serializers.CharField()
    password = serializers.CharField(write_only=True, trim_whitespace=False)

    def validate(self, attrs):
        form = LoginForm(request=self.context.get("request"), data=attrs)
        if not form.is_valid():
            raise serializers.ValidationError(form_errors(form))
        attrs["user"] = form.get_user()
        return attrs


class OnboardingSerializer(serializers.Serializer):
    avatar = serializers.ChoiceField(choices=UserProfile.Avatar.choices)
    primary_mode = serializers.IntegerField(required=False, allow_null=True, default=None, min_value=1)
    focus_areas = serializers.ListField(
        child=serializers.ChoiceField(choices=UserProfile.FocusArea.choices),
        required=False, default=list, allow_empty=True,
    )
    share_achievements = serializers.BooleanField()

    def validate(self, attrs):
        # Reuse web validation, including active transport modes and duplicates.
        form = PreferencesForm(data=attrs, instance=self.context["profile"])
        if not form.is_valid():
            raise serializers.ValidationError(form_errors(form))
        return {name: form.cleaned_data[name] for name in form.Meta.fields}


class ProfileUpdateSerializer(OnboardingSerializer):
    display_name = serializers.CharField(max_length=80)

    def validate(self, attrs):
        profile = self.context["profile"]
        data = {
            "display_name": profile.display_name,
            "avatar": profile.avatar,
            "primary_mode": profile.primary_mode_id,
            "focus_areas": profile.focus_areas,
            "share_achievements": profile.share_achievements,
            **attrs,
        }
        form = ProfileForm(data=data, instance=profile)
        if not form.is_valid():
            raise serializers.ValidationError(form_errors(form))
        return {name: form.cleaned_data[name] for name in form.Meta.fields}


class DeleteAccountSerializer(serializers.Serializer):
    password = serializers.CharField(write_only=True, trim_whitespace=False)
    confirm = serializers.BooleanField()

    def validate(self, attrs):
        form = DeleteAccountForm(self.context["user"], data=attrs)
        if not form.is_valid():
            raise serializers.ValidationError(form_errors(form))
        return attrs


class TransportModeSummarySerializer(serializers.ModelSerializer):
    class Meta:
        model = TransportMode
        fields = ("id", "code", "name")
        read_only_fields = fields


class CurrentUserSerializer(serializers.ModelSerializer):
    """Data akun sendiri; tanpa password, izin admin, atau data pengguna lain."""
    id = serializers.IntegerField(source="user_id", read_only=True)
    username = serializers.CharField(source="user.username", read_only=True)
    email = serializers.EmailField(source="user.email", read_only=True)
    primary_mode = TransportModeSummarySerializer(read_only=True)

    class Meta:
        model = UserProfile
        fields = (
            "id", "username", "email", "display_name", "umur", "avatar",
            "is_onboarded", "onboarded_at", "primary_mode", "focus_areas",
            "share_achievements",
        )
        read_only_fields = fields
