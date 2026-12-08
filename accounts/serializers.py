"""Kontrak JSON Accounts, memakai validasi form web yang sudah ada."""
from django.contrib.auth import get_user_model
from django.core.exceptions import NON_FIELD_ERRORS
from rest_framework import serializers
from rest_framework.settings import api_settings

from carbon.models import TransportMode
from .forms import LoginForm, PreferencesForm, RegisterForm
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
    # Older clients may still send username; mobile now sends email only.
    email = serializers.EmailField(required=False)
    username = serializers.CharField(required=False)
    password = serializers.CharField(write_only=True, trim_whitespace=False, required=False)

    email_failure = "Email atau kata sandi salah. Silakan coba lagi."

    def validate(self, attrs):
        errors = {}
        if "email" not in attrs and "username" not in attrs:
            errors["email"] = ["Masukkan email."]
            errors["username"] = ["Masukkan email atau username."]
        if "password" not in attrs:
            errors["password"] = ["Masukkan kata sandi."]
        if errors:
            raise serializers.ValidationError(errors)
        if "email" in attrs and "username" in attrs:
            raise serializers.ValidationError({
                "non_field_errors": ["Gunakan satu identitas untuk masuk."],
            })

        credentials = {"password": attrs["password"]}
        email_login = "email" in attrs
        if email_login:
            User = get_user_model()
            try:
                user = User.objects.get(email__iexact=attrs["email"])
            except (User.DoesNotExist, User.MultipleObjectsReturned):
                # User.email on legacy accounts has no unique constraint. Never
                # pick an arbitrary account or fall back to a matching username.
                User().set_password(attrs["password"])
                raise serializers.ValidationError({
                    "non_field_errors": [self.email_failure],
                })
            credentials["username"] = user.get_username()
        else:
            credentials["username"] = attrs["username"]
        form = LoginForm(request=self.context.get("request"), data=credentials)
        if email_login:
            form.error_messages = {
                **form.error_messages,
                "invalid_login": self.email_failure,
                "inactive": self.email_failure,
            }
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
