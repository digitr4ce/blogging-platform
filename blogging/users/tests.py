import re
from urllib.parse import urlparse

from allauth.account.models import EmailAddress
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse

from .models import PenName

User = get_user_model()

PASSWORD = "S3curePass!2026"


class AccountFlowTests(TestCase):
    def setUp(self):
        cache.clear()

    def signup(
        self,
        username="newuser",
        email="newuser@example.com",
        pen_name="new-pen-name",
    ):
        response = self.client.post(
            reverse("account_signup"),
            {
                "username": username,
                "email": email,
                "pen_name": pen_name,
                "password1": PASSWORD,
                "password2": PASSWORD,
            },
        )
        self.assertRedirects(
            response,
            reverse("account_email_verification_sent"),
            fetch_redirect_response=False,
        )
        return User.objects.get(username=username)

    def confirm_email(self):
        body = mail.outbox[0].body
        match = re.search(r"https?://[^\s]+/accounts/confirm-email/[^\s]+", body)
        self.assertIsNotNone(match)
        path = urlparse(match.group(0)).path
        self.assertEqual(self.client.get(path).status_code, 200)
        self.client.post(path)

    def test_signup_creates_pen_name_profile_and_unverified_email(self):
        user = self.signup()

        self.assertEqual(user.email, "newuser@example.com")
        self.assertTrue(hasattr(user, "profile"))
        pen_name = PenName.objects.get(nickname="new-pen-name")
        self.assertEqual(user.profile.pen_name_ids, [str(pen_name.pk)])
        self.assertEqual(user.profile.selected_pen_name_id, str(pen_name.pk))
        address = EmailAddress.objects.get(user=user)
        self.assertFalse(address.verified)

    def test_signup_rejects_reserved_pen_name(self):
        response = self.client.post(
            reverse("account_signup"),
            {
                "username": "newuser",
                "email": "newuser@example.com",
                "pen_name": "admin",
                "password1": PASSWORD,
                "password2": PASSWORD,
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("pen_name", response.context["form"].errors)
        self.assertFalse(User.objects.filter(username="newuser").exists())

    def test_signup_rejects_duplicate_pen_name(self):
        PenName.objects.create(nickname="taken-name")

        response = self.client.post(
            reverse("account_signup"),
            {
                "username": "newuser",
                "email": "newuser@example.com",
                "pen_name": "taken-name",
                "password1": PASSWORD,
                "password2": PASSWORD,
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("pen_name", response.context["form"].errors)
        self.assertFalse(User.objects.filter(username="newuser").exists())

    def test_login_is_blocked_until_email_is_verified(self):
        self.signup()

        response = self.client.post(
            reverse("account_login"),
            {"login": "newuser", "password": PASSWORD},
        )

        self.assertEqual(response.status_code, 302)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_email_verification_allows_login(self):
        user = self.signup()
        self.confirm_email()

        self.assertTrue(EmailAddress.objects.get(user=user).verified)
        self.assertIn("_auth_user_id", self.client.session)

    def test_login_with_username_or_email(self):
        user = self.signup()
        self.confirm_email()
        self.client.logout()

        for login in (user.username, user.email):
            with self.subTest(login=login):
                response = self.client.post(
                    reverse("account_login"),
                    {"login": login, "password": PASSWORD},
                )
                self.assertEqual(response.status_code, 302)
                self.assertIn("_auth_user_id", self.client.session)
                self.client.logout()

    def test_password_reset_sends_email(self):
        user = self.signup()
        mail.outbox.clear()

        response = self.client.post(
            reverse("account_reset_password"),
            {"email": user.email},
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(len(mail.outbox), 1)

    def test_auth_messages_render_in_base_template(self):
        self.signup()
        self.confirm_email()

        response = self.client.post(reverse("account_logout"), follow=True)

        self.assertContains(response, "You have signed out.")

    def test_social_provider_urls_resolve(self):
        self.assertTrue(reverse("google_login").startswith("/accounts/google/"))
        self.assertTrue(reverse("github_login").startswith("/accounts/github/"))
