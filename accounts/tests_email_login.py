from django.contrib.auth import get_user_model
from django.test import override_settings
from django.urls import reverse
from rest_framework.authtoken.models import Token
from rest_framework.test import APITestCase


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class EmailLoginApiTests(APITestCase):
    def setUp(self):
        self.password = " Login!Password-7284 "
        self.user = get_user_model().objects.create_user(
            username="nama_publik", email="member@example.test", password=self.password,
        )
        self.url = reverse("accounts_api:login")

    def login(self, email, password=None, **extra):
        return self.client.post(self.url, {
            "email": email, "password": self.password if password is None else password,
            **extra,
        }, format="json")

    def test_email_is_case_insensitive_and_keeps_public_username(self):
        response = self.login("  MEMBER@EXAMPLE.TEST  ")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["user"]["id"], self.user.pk)
        self.assertEqual(response.data["user"]["username"], "nama_publik")
        self.assertEqual(response.data["token"], Token.objects.get(user=self.user).key)
        self.assertNotIn("password", response.data)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {response.data["token"]}')
        self.assertEqual(self.client.get(reverse("accounts_api:me")).data["id"], self.user.pk)

    def test_unknown_wrong_password_and_inactive_email_use_same_error(self):
        inactive = get_user_model().objects.create_user(
            username="inactive_email", email="inactive@example.test",
            password=self.password, is_active=False,
        )
        responses = [
            self.login("unknown@example.test"),
            self.login(self.user.email, "wrong-password"),
            self.login(inactive.email),
        ]
        for response in responses:
            self.assertEqual(response.status_code, 400)
            self.assertNotIn("token", response.data)
            self.assertIn("non_field_errors", response.data)
        self.assertEqual(responses[0].data, responses[1].data)
        self.assertEqual(responses[0].data, responses[2].data)
        self.assertFalse(Token.objects.exists())

    def test_ambiguous_legacy_emails_do_not_authenticate_arbitrary_user(self):
        get_user_model().objects.create_user(
            username="duplicate_email", email="MEMBER@example.test", password=self.password,
        )
        response = self.login(self.user.email)
        self.assertEqual(response.status_code, 400)
        self.assertFalse(Token.objects.exists())

    def test_email_never_falls_back_to_another_users_username(self):
        get_user_model().objects.create_user(
            username="unknown@example.test", email="other@example.test", password=self.password,
        )
        response = self.login("unknown@example.test")
        self.assertEqual(response.status_code, 400)
        self.assertFalse(Token.objects.exists())

    def test_bad_email_missing_identity_and_mixed_identity_are_rejected(self):
        self.assertEqual(self.login("nama_publik").status_code, 400)
        self.assertEqual(self.login(self.user.email, username="nama_publik").status_code, 400)
        missing = self.client.post(self.url, {"password": self.password}, format="json")
        self.assertEqual(missing.status_code, 400)
        self.assertIn("email", missing.data)
        self.assertFalse(Token.objects.exists())

    def test_legacy_username_clients_still_work(self):
        response = self.client.post(self.url, {
            "username": self.user.username, "password": self.password,
        }, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["user"]["id"], self.user.pk)
