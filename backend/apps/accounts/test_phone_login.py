from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from .models import User

PASSWORD = "S0mething-Strong!987"


class PhoneLoginTests(TestCase):
    def setUp(self):
        cache.clear()  # login is rate limited (10/min); don't leak attempts into other tests
        self.addCleanup(cache.clear)

    def post(self, path, payload):
        return APIClient().post(f"/api/v1/auth/{path}/", payload, format="json", secure=True)

    def register(self, **overrides):
        payload = {"full_name": "Asha K", "phone": "9876543210", "password": PASSWORD, "confirm_password": PASSWORD}
        payload.update(overrides)
        return self.post("register", payload)

    def test_register_without_email_then_login_with_mobile(self):
        response = self.register()
        self.assertEqual(response.status_code, 201, response.data)
        self.assertIsNone(User.objects.get(phone="9876543210").email)
        login = self.post("login", {"phone": "9876543210", "password": PASSWORD})
        self.assertEqual(login.status_code, 200, login.data)
        self.assertIn("access", login.data)

    def test_blank_email_is_stored_as_null_so_many_accounts_can_skip_it(self):
        self.assertEqual(self.register(email="").status_code, 201)
        self.assertEqual(self.register(phone="9876543211", email="").status_code, 201)
        self.assertEqual(User.objects.filter(email__isnull=True).count(), 2)

    def test_login_normalises_formatting_of_mobile_number(self):
        self.register()
        login = self.post("login", {"phone": "98765 43210", "password": PASSWORD})
        self.assertEqual(login.status_code, 200, login.data)

    def test_optional_email_still_works_for_registration_and_login(self):
        self.assertEqual(self.register(email="Asha@Example.com").status_code, 201)
        self.assertEqual(User.objects.get(phone="9876543210").email, "asha@example.com")
        self.assertEqual(self.post("login", {"email": "ASHA@example.com", "password": PASSWORD}).status_code, 200)
        self.assertEqual(self.post("login", {"phone": "9876543210", "password": PASSWORD}).status_code, 200)

    def test_duplicate_email_and_mobile_are_rejected(self):
        self.register(email="asha@example.com")
        self.assertEqual(self.register(phone="9876543211", email="asha@example.com").status_code, 400)
        self.assertEqual(self.register(email="other@example.com").status_code, 400)

    def test_wrong_password_unknown_number_and_missing_identifier_fail(self):
        self.register()
        self.assertEqual(self.post("login", {"phone": "9876543210", "password": "wrong-password"}).status_code, 400)
        self.assertEqual(self.post("login", {"phone": "9000000000", "password": PASSWORD}).status_code, 400)
        self.assertEqual(self.post("login", {"password": PASSWORD}).status_code, 400)

    def test_inactive_account_cannot_log_in(self):
        self.register()
        User.objects.filter(phone="9876543210").update(is_active=False)
        self.assertEqual(self.post("login", {"phone": "9876543210", "password": PASSWORD}).status_code, 400)

    def test_user_can_clear_email_from_profile(self):
        self.register(email="asha@example.com")
        access = self.post("login", {"phone": "9876543210", "password": PASSWORD}).data["access"]
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
        response = client.patch("/api/v1/auth/me/", {"email": ""}, format="json", secure=True)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertIsNone(User.objects.get(phone="9876543210").email)

    def test_create_superuser_and_user_require_a_mobile_number(self):
        admin = User.objects.create_superuser(phone="9000000001", password=PASSWORD)
        self.assertIsNone(admin.email)
        with self.assertRaises(ValueError):
            User.objects.create_user(phone="", password=PASSWORD)
