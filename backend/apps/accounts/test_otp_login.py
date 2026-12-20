from datetime import timedelta
from unittest import mock

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from .models import PhoneOTP, User
from .otp import OTP_MAX_ATTEMPTS, normalize_indian_mobile

PASSWORD = "S0mething-Strong!987"


@override_settings(DEBUG=True)
class OTPLoginTests(TestCase):
    def setUp(self):
        cache.clear()  # the OTP and login endpoints are rate limited
        self.addCleanup(cache.clear)
        self.sent = []
        # Never reach a real SMS provider from tests, whatever backend/.env says.
        env = mock.patch.dict("os.environ", {"SMS_BACKEND": "console", "OTP_WEBOTP_DOMAIN": ""})
        env.start()
        self.addCleanup(env.stop)
        from apps.accounts import otp
        self._real_send_sms = otp.send_sms
        patcher = mock.patch("apps.accounts.otp.send_sms", side_effect=lambda phone, code, message: self.sent.append((phone, message)))
        patcher.start()
        self.addCleanup(patcher.stop)

    def post(self, path, payload, client=None):
        return (client or APIClient()).post(f"/api/v1/auth/{path}", payload, format="json", secure=True)

    def request_code(self, phone="9876543210"):
        response = self.post("otp/request/", {"phone": phone})
        self.assertEqual(response.status_code, 200, response.data)
        return response.data["dev_code"]

    def age_codes(self, seconds=60):
        PhoneOTP.objects.update(created_at=timezone.now() - timedelta(seconds=seconds))

    def test_normalises_indian_mobile_formats(self):
        for raw in ["9876543210", "+91 98765 43210", "919876543210", "09876543210", "98765-43210"]:
            self.assertEqual(normalize_indian_mobile(raw), "9876543210", raw)
        for raw in ["12345", "5876543210", "+1 415 555 0100", ""]:
            self.assertIsNone(normalize_indian_mobile(raw), raw)

    def test_new_number_creates_account_that_needs_onboarding(self):
        code = self.request_code("+91 98765 43210")
        self.assertEqual(self.sent[0][0], "9876543210")
        self.assertIn(code, self.sent[0][1])
        self.assertNotIn(code, PhoneOTP.objects.get().code_hash)
        response = self.post("otp/verify/", {"phone": "9876543210", "code": code})
        self.assertEqual(response.status_code, 201, response.data)
        self.assertTrue(response.data["is_new_user"])
        self.assertFalse(response.data["user"]["onboarding_completed"])
        self.assertFalse(response.data["user"]["has_password"])
        user = User.objects.get(phone="9876543210")
        self.assertFalse(user.has_usable_password())
        self.assertEqual(user.role, User.Role.CUSTOMER)

    def test_existing_customer_signs_in_including_older_stored_formats(self):
        User.objects.create_user(phone="+919876543210", password=PASSWORD, first_name="Asha")
        code = self.request_code()
        response = self.post("otp/verify/", {"phone": "98765 43210", "code": code})
        self.assertEqual(response.status_code, 200, response.data)
        self.assertFalse(response.data["is_new_user"])
        self.assertEqual(response.data["user"]["first_name"], "Asha")
        self.assertEqual(User.objects.count(), 1)

    def test_code_is_single_use(self):
        code = self.request_code()
        self.assertEqual(self.post("otp/verify/", {"phone": "9876543210", "code": code}).status_code, 201)
        self.assertEqual(self.post("otp/verify/", {"phone": "9876543210", "code": code}).status_code, 400)

    def test_wrong_code_attempts_are_limited(self):
        code = self.request_code()
        wrong = "000000" if code != "000000" else "111111"
        for _ in range(OTP_MAX_ATTEMPTS):
            self.assertEqual(self.post("otp/verify/", {"phone": "9876543210", "code": wrong}).status_code, 400)
        cache.clear()
        response = self.post("otp/verify/", {"phone": "9876543210", "code": code})
        self.assertEqual(response.status_code, 400)
        self.assertFalse(User.objects.filter(phone="9876543210").exists())

    def test_expired_code_is_rejected(self):
        code = self.request_code()
        PhoneOTP.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self.post("otp/verify/", {"phone": "9876543210", "code": code}).status_code, 400)

    def test_new_code_replaces_old_one_and_resend_has_cooldown(self):
        first = self.request_code()
        self.assertEqual(self.post("otp/request/", {"phone": "9876543210"}).status_code, 429)
        self.age_codes()
        second = self.request_code()
        if first != second:
            self.assertEqual(self.post("otp/verify/", {"phone": "9876543210", "code": first}).status_code, 400)
        self.assertEqual(self.post("otp/verify/", {"phone": "9876543210", "code": second}).status_code, 201)

    def test_hourly_send_cap_per_number(self):
        for _ in range(5):
            self.request_code()
            self.age_codes()
            cache.clear()
        self.assertEqual(self.post("otp/request/", {"phone": "9876543210"}).status_code, 429)

    def test_invalid_number_is_rejected_without_sending(self):
        self.assertEqual(self.post("otp/request/", {"phone": "12345"}).status_code, 400)
        self.assertEqual(self.sent, [])

    def test_staff_and_inactive_accounts_cannot_use_otp(self):
        User.objects.create_user(phone="9000000001", password=PASSWORD, role=User.Role.ADMIN, is_staff=True)
        User.objects.create_user(phone="9000000002", password=PASSWORD, is_active=False)
        code = self.request_code("9000000001")
        self.assertEqual(self.post("otp/verify/", {"phone": "9000000001", "code": code}).status_code, 403)
        code = self.request_code("9000000002")
        self.assertEqual(self.post("otp/verify/", {"phone": "9000000002", "code": code}).status_code, 400)

    def test_referral_code_applies_to_new_accounts(self):
        from apps.referrals.models import Referral, ReferralProgram
        program = ReferralProgram.current()
        program.active = True
        program.save()
        referrer = User.objects.create_user(phone="9000000003", password=PASSWORD)
        self.assertEqual(self.post("otp/verify/", {"phone": "9876543210", "code": "123456", "referral_code": "NOPE1234"}).status_code, 400)
        code = self.request_code()
        response = self.post("otp/verify/", {"phone": "9876543210", "code": code, "referral_code": referrer.referral_code.lower()})
        self.assertEqual(response.status_code, 201, response.data)
        self.assertTrue(Referral.objects.filter(referrer=referrer, referred__phone="9876543210").exists())

    @override_settings(DEBUG=False)
    def test_console_sms_backend_refuses_in_production(self):
        from apps.accounts import otp
        otp.send_sms = self._real_send_sms
        response = self.post("otp/request/", {"phone": "9876543210"})
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("dev_code", response.data)

    def test_onboarding_completion_is_saved_and_phone_cannot_change(self):
        code = self.request_code()
        session = self.post("otp/verify/", {"phone": "9876543210", "code": code}).data
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {session['access']}")
        response = client.patch("/api/v1/auth/me/", {"first_name": "Asha", "last_name": "K", "onboarding_completed": True}, format="json", secure=True)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertTrue(response.data["onboarding_completed"])
        self.assertIsNotNone(User.objects.get(phone="9876543210").onboarding_completed_at)
        response = client.patch("/api/v1/auth/me/", {"phone": "9000000009"}, format="json", secure=True)
        self.assertEqual(response.status_code, 400)

    def test_password_registration_also_starts_onboarding_but_staff_skip_it(self):
        response = self.post("register/", {"full_name": "Ravi", "phone": "9876543211", "password": PASSWORD, "confirm_password": PASSWORD})
        self.assertFalse(response.data["user"]["onboarding_completed"])
        User.objects.create_user(phone="9000000004", password=PASSWORD, role=User.Role.ADMIN, is_staff=True)
        login = self.post("login/", {"phone": "9000000004", "password": PASSWORD})
        self.assertTrue(login.data["user"]["onboarding_completed"])

    def test_passwordless_account_can_be_deleted_with_a_code(self):
        session = self.post("otp/verify/", {"phone": "9876543210", "code": self.request_code()}).data
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {session['access']}")
        self.assertEqual(self.post("delete-account/", {"password": ""}, client).status_code, 400)
        response = self.post("delete-account/code/", {}, client)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(self.post("delete-account/", {"code": "999999" if response.data["dev_code"] != "999999" else "888888"}, client).status_code, 400)
        self.assertEqual(self.post("delete-account/", {"code": response.data["dev_code"]}, client).status_code, 204)
        self.assertFalse(User.objects.get(pk=session["user"]["id"]).is_active)
