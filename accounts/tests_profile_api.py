from django.contrib.auth import get_user_model
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APITestCase

from carbon.models import TransportMode
from community.models import Thread, Reply, ThreadLike
from habits.models import Habit
from .models import UserProfile


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class ProfileApiTests(APITestCase):
    def setUp(self):
        self.password = " Profile!Password-7284 "
        self.user = get_user_model().objects.create_user("profile_owner", email="owner@example.test", password=self.password)
        self.other = get_user_model().objects.create_user("profile_other")
        self.profile = self.user.profile
        self.profile.is_onboarded = True
        self.profile.onboarded_at = timezone.now()
        self.profile.save()
        self.token = Token.objects.create(user=self.user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {self.token.key}")
        self.me_url = reverse("accounts_api:me")
        self.delete_url = reverse("accounts_api:delete")
        self.mode = TransportMode.objects.filter(is_active=True).first()

    def preferences(self, **extra):
        return {"display_name": "Nama Baru", "avatar": "tree",
                "primary_mode": self.mode.pk, "focus_areas": ["energi"],
                "share_achievements": False, **extra}

    def test_username_login_keeps_existing_account_and_data_without_email(self):
        self.user.email = ""
        self.user.save(update_fields=["email"])
        habit = Habit.objects.create(user=self.user, name="Existing habit")
        thread = Thread.objects.create(author=self.user, title="Existing thread", body="Existing data")
        before = UserProfile.objects.filter(user=self.user).values().get()
        users_before = get_user_model().objects.count()
        self.client.credentials()
        response = self.client.post(reverse("accounts_api:login"), {
            "username": self.user.username, "password": self.password,
        }, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["user"]["id"], self.user.pk)
        self.assertEqual(response.data["token"], self.token.key)
        self.assertEqual(get_user_model().objects.count(), users_before)
        self.assertEqual(UserProfile.objects.filter(user=self.user).values().get(), before)
        self.assertTrue(Habit.objects.filter(pk=habit.pk, user=self.user).exists())
        self.assertTrue(Thread.objects.filter(pk=thread.pk, author=self.user).exists())

    def test_update_uses_web_fields_and_preserves_identity_and_onboarding(self):
        timestamp = self.profile.onboarded_at
        thread = Thread.objects.create(author=self.user, title="Test", body="Body")
        response = self.client.patch(self.me_url, self.preferences(
            user_id=self.other.pk, email="hijack@example.test", username="changed",
            umur=99, is_staff=True, is_onboarded=False,
        ), format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["display_name"], "Nama Baru")
        self.assertEqual(response.data["avatar"], "tree")
        self.assertFalse(response.data["share_achievements"])
        self.assertEqual(response.data["primary_mode"]["id"], self.mode.pk)
        self.assertIn("no-store", response["Cache-Control"])
        self.profile.refresh_from_db()
        self.user.refresh_from_db()
        self.assertEqual(self.profile.onboarded_at, timestamp)
        self.assertTrue(self.profile.is_onboarded)
        self.assertEqual(self.user.username, "profile_owner")
        self.assertEqual(self.user.email, "owner@example.test")
        self.assertIsNone(self.profile.umur)
        self.assertFalse(self.user.is_staff)
        self.assertEqual(UserProfile.objects.get(user=self.other).avatar, "sprout")
        self.assertTrue(Token.objects.filter(key=self.token.key).exists())
        detail = self.client.get(reverse("community_api:thread-detail", args=[thread.pk])).data
        self.assertEqual(detail["author"]["display_name"], "Nama Baru")
        self.assertEqual(detail["author"]["avatar"], "tree")
        self.assertEqual(detail["author"]["id"], self.user.pk)

    def test_partial_update_preserves_other_preferences(self):
        self.profile.avatar = "leaf"
        self.profile.focus_areas = ["sampah"]
        self.profile.share_achievements = False
        self.profile.save()
        response = self.client.patch(self.me_url, {"display_name": "  Nama Rapi  "}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["display_name"], "Nama Rapi")
        self.assertEqual(response.data["avatar"], "leaf")
        self.assertEqual(response.data["focus_areas"], ["sampah"])
        self.assertFalse(response.data["share_achievements"])

    def test_optional_preferences_can_be_cleared(self):
        response = self.client.patch(self.me_url, self.preferences(primary_mode=None, focus_areas=[]), format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertIsNone(response.data["primary_mode"])
        self.assertEqual(response.data["focus_areas"], [])

    def test_invalid_preferences_do_not_persist(self):
        inactive = TransportMode.objects.create(code="profile_inactive", name="Inactive", is_active=False)
        for extra in [{"display_name": ""}, {"display_name": "x" * 81},
                      {"avatar": "bad"}, {"primary_mode": inactive.pk},
                      {"focus_areas": ["energi", "energi"]}, {"share_achievements": "bad"}]:
            with self.subTest(extra=extra):
                response = self.client.patch(self.me_url, self.preferences(**extra), format="json")
                self.assertEqual(response.status_code, 400, response.data)
                self.profile.refresh_from_db()
                self.assertEqual(self.profile.avatar, "sprout")

    def test_profile_update_requires_completed_onboarding(self):
        self.profile.is_onboarded = False
        self.profile.onboarded_at = None
        self.profile.save()
        response = self.client.patch(self.me_url, self.preferences(), format="json")
        self.assertEqual(response.status_code, 403)

    def test_update_and_delete_require_authentication(self):
        self.client.credentials()
        self.assertEqual(self.client.patch(self.me_url, self.preferences(), format="json").status_code, 401)
        self.assertEqual(self.client.post(self.delete_url, {"password": self.password, "confirm": True}, format="json").status_code, 401)

    def test_delete_rejects_bad_password_missing_or_false_confirmation(self):
        for payload in [{"password": "wrong", "confirm": True},
                        {"password": self.password, "confirm": False},
                        {"password": self.password}, {"confirm": True}]:
            with self.subTest(fields=payload.keys()):
                response = self.client.post(self.delete_url, payload, format="json")
                self.assertEqual(response.status_code, 400)
                self.assertTrue(get_user_model().objects.filter(pk=self.user.pk).exists())
                self.assertTrue(Token.objects.filter(key=self.token.key).exists())

    def test_delete_only_own_account_and_cascades_related_records(self):
        owner_id = self.user.pk
        own_thread = Thread.objects.create(author=self.user, title="Own", body="Body")
        other_thread = Thread.objects.create(author=self.other, title="Other", body="Body")
        Reply.objects.create(author=self.other, thread=own_thread, body="Reply")
        own_reply = Reply.objects.create(author=self.user, thread=other_thread, body="Reply")
        own_like = ThreadLike.objects.create(user=self.user, thread=other_thread)
        habit = Habit.objects.create(user=self.user, name="Local test habit")
        response = self.client.post(self.delete_url, {
            "password": self.password, "confirm": True, "user_id": self.other.pk,
        }, format="json")
        self.assertEqual(response.status_code, 204)
        self.assertFalse(get_user_model().objects.filter(pk=owner_id).exists())
        self.assertFalse(UserProfile.objects.filter(user_id=owner_id).exists())
        self.assertFalse(Token.objects.filter(key=self.token.key).exists())
        self.assertFalse(Thread.objects.filter(pk=own_thread.pk).exists())
        self.assertFalse(Reply.objects.filter(pk=own_reply.pk).exists())
        self.assertFalse(ThreadLike.objects.filter(pk=own_like.pk).exists())
        self.assertFalse(Habit.objects.filter(pk=habit.pk).exists())
        self.assertTrue(get_user_model().objects.filter(pk=self.other.pk).exists())
        self.assertTrue(Thread.objects.filter(pk=other_thread.pk).exists())
        self.assertEqual(self.client.get(self.me_url).status_code, 401)
