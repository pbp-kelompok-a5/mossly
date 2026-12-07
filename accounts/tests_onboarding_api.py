from django.contrib.auth import get_user_model
from django.test import override_settings
from django.urls import reverse
from rest_framework.authtoken.models import Token
from rest_framework.test import APITestCase

from carbon.models import TransportMode, Trip
from habits.models import Habit, Goal
from .models import UserProfile


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class OnboardingApiTests(APITestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("mobile", password="test-password")
        self.other = get_user_model().objects.create_user("other")
        self.url = reverse("accounts_api:onboarding")
        token = Token.objects.create(user=self.user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
        self.mode = TransportMode.objects.filter(is_active=True).first()

    def payload(self, **extra):
        return {"avatar": "leaf", "primary_mode": self.mode.pk,
                "focus_areas": ["transportasi", "energi"],
                "share_achievements": False, **extra}

    def test_requires_authentication(self):
        self.client.credentials()
        self.assertEqual(self.client.post(self.url, self.payload(), format="json").status_code, 401)
        self.assertFalse(UserProfile.objects.get(user=self.user).is_onboarded)

    def test_saves_own_preferences_and_web_reads_same_profile(self):
        counts = (Trip.objects.count(), Habit.objects.count(), Goal.objects.count())
        response = self.client.post(self.url, self.payload(user_id=self.other.pk, is_staff=True), format="json")
        self.assertEqual(response.status_code, 200, response.data)
        data = response.json()
        self.assertEqual(data["id"], self.user.pk)
        self.assertTrue(data["is_onboarded"])
        self.assertIsNotNone(data["onboarded_at"])
        self.assertEqual(data["avatar"], "leaf")
        self.assertEqual(data["primary_mode"]["id"], self.mode.pk)
        self.assertEqual(data["focus_areas"], ["transportasi", "energi"])
        self.assertFalse(data["share_achievements"])
        self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(self.client.get(reverse("accounts_api:me")).json(), data)
        self.assertFalse(UserProfile.objects.get(user=self.other).is_onboarded)
        self.assertEqual(counts, (Trip.objects.count(), Habit.objects.count(), Goal.objects.count()))
        self.client.force_login(self.user)
        self.assertRedirects(self.client.get(reverse("accounts:onboarding")), reverse("dashboard:index"))

    def test_optional_preferences_can_be_empty(self):
        response = self.client.post(self.url, self.payload(primary_mode=None, focus_areas=[]), format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertIsNone(response.json()["primary_mode"])
        self.assertEqual(response.json()["focus_areas"], [])

    def test_invalid_preferences_are_not_saved(self):
        inactive = TransportMode.objects.create(code="qa_inactive", name="Inactive", is_active=False)
        for extra in [{"avatar": "invalid"}, {"primary_mode": inactive.pk},
                      {"primary_mode": 999999}, {"focus_areas": ["energi", "energi"]},
                      {"focus_areas": ["invalid"]}, {"focus_areas": "energi"},
                      {"share_achievements": "invalid"}]:
            with self.subTest(extra=extra):
                response = self.client.post(self.url, self.payload(**extra), format="json")
                self.assertEqual(response.status_code, 400, response.data)
                profile = UserProfile.objects.get(user=self.user)
                self.assertFalse(profile.is_onboarded)
                self.assertIsNone(profile.onboarded_at)
                self.assertEqual(profile.avatar, "sprout")

    def test_retry_keeps_first_preferences_and_completion_time(self):
        first = self.client.post(self.url, self.payload(), format="json")
        self.assertEqual(first.status_code, 200)
        second = self.client.post(self.url, self.payload(avatar="tree", share_achievements=True), format="json")
        self.assertEqual(second.status_code, 200)
        self.assertEqual(first.json(), second.json())

    def test_missing_required_fields_does_not_complete(self):
        response = self.client.post(self.url, {}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("avatar", response.json())
        self.assertIn("share_achievements", response.json())
        self.assertFalse(UserProfile.objects.get(user=self.user).is_onboarded)
