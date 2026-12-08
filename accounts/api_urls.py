"""Endpoint Accounts. Awalan /api/v1/auth/ dipasang konfigurasi kelompok."""
from django.urls import path

from . import api_views

app_name = "accounts_api"
urlpatterns = [
    path("delete/", api_views.delete_account, name="delete"),
    path("onboarding/", api_views.onboarding, name="onboarding"),
    path("register/", api_views.register, name="register"),
    path("login/", api_views.login, name="login"),
    path("logout/", api_views.logout, name="logout"),
    path("me/", api_views.me, name="me"),
]
