"""Register, login, logout, dan profil untuk klien Flutter berbasis token."""
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.views.decorators.cache import never_cache
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.authtoken.models import Token
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from .serializers import CurrentUserSerializer, LoginSerializer, RegisterSerializer, OnboardingSerializer, ProfileUpdateSerializer, DeleteAccountSerializer
from .models import UserProfile
from .views import get_profile


def current_user_data(user):
    return CurrentUserSerializer(get_profile(user)).data


@never_cache
@api_view(["POST"])
@permission_classes([AllowAny])
def register(request):
    serializer = RegisterSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    try:
        # User, profil, dan token harus berhasil bersama. Kegagalan token tidak
        # boleh meninggalkan akun setengah jadi yang tidak bisa didaftarkan ulang.
        with transaction.atomic():
            user = serializer.save()
            token, _ = Token.objects.get_or_create(user=user)
            data = {"token": token.key, "user": current_user_data(user)}
    except IntegrityError:
        raise serializers.ValidationError({
            "non_field_errors": [
                "Akun tidak dapat dibuat. Periksa username dan coba lagi."
            ],
        })
    return Response(data, status=status.HTTP_201_CREATED)


@never_cache
@api_view(["POST"])
@permission_classes([AllowAny])
def login(request):
    serializer = LoginSerializer(data=request.data, context={"request": request})
    serializer.is_valid(raise_exception=True)
    user = serializer.validated_data["user"]
    token, _ = Token.objects.get_or_create(user=user)
    return Response({"token": token.key, "user": current_user_data(user)})


@never_cache
@api_view(["POST"])
def logout(request):
    # Default permission IsAuthenticated melindungi endpoint ini. Hanya token
    # akun aktif yang dicabut; session website dan akun orang lain tetap utuh.
    Token.objects.filter(user=request.user).delete()
    return Response(status=status.HTTP_204_NO_CONTENT)


@never_cache
@api_view(["GET", "PATCH"])
@permission_classes([IsAuthenticated])
def me(request):
    if request.method == "GET":
        return Response(current_user_data(request.user))
    get_profile(request.user)
    with transaction.atomic():
        profile = UserProfile.objects.select_for_update().get(user=request.user)
        if not profile.is_onboarded:
            return Response({"detail": "Selesaikan onboarding terlebih dahulu."}, status=403)
        serializer = ProfileUpdateSerializer(
            data=request.data, partial=True, context={"profile": profile},
        )
        serializer.is_valid(raise_exception=True)
        for name, value in serializer.validated_data.items():
            setattr(profile, name, value)
        profile.save()
        data = CurrentUserSerializer(profile).data
    return Response(data)


@never_cache
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def onboarding(request):
    get_profile(request.user)
    with transaction.atomic():
        profile = UserProfile.objects.select_for_update().get(user=request.user)
        # Retrying a completed submission must not overwrite preferences/timestamp.
        if not profile.is_onboarded:
            serializer = OnboardingSerializer(data=request.data, context={"profile": profile})
            serializer.is_valid(raise_exception=True)
            for name, value in serializer.validated_data.items():
                setattr(profile, name, value)
            profile.is_onboarded = True
            profile.onboarded_at = timezone.now()
            profile.full_clean()
            profile.save()
        data = CurrentUserSerializer(profile).data
    return Response(data)


@never_cache
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def delete_account(request):
    with transaction.atomic():
        user = get_user_model().objects.select_for_update().get(pk=request.user.pk)
        serializer = DeleteAccountSerializer(data=request.data, context={"user": user})
        serializer.is_valid(raise_exception=True)
        user.delete()
    return Response(status=status.HTTP_204_NO_CONTENT)
