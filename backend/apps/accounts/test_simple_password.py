from unittest import mock

from django.core.cache import cache
from django.db import IntegrityError
from django.test import TestCase
from rest_framework.test import APIClient

from apps.customer_services.models import ResellerAttribution, ResellerProfile
from apps.referrals.models import Referral, ReferralProgram

from .models import User
from .serializers import RegistrationSerializer


class SimplePasswordTests(TestCase):
    """Customers sign up with a mobile number and any password they like."""

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def post(self, path, **payload):
        return APIClient().post(f"/api/v1/auth/{path}/", payload, format="json", secure=True)

    def test_any_password_is_accepted_and_signs_in(self):
        for index, password in enumerate(["1", "1234", "password", "9876543210", "அம்மா", "a b", "x" * 500]):
            cache.clear()
            phone = f"98765432{index:02d}"
            created = self.post("register", phone=phone, password=password)
            self.assertEqual(created.status_code, 201, created.data)
            self.assertFalse(created.data["user"]["onboarding_completed"])
            self.assertIsNone(created.data["user"]["email"])
            self.assertEqual(self.post("login", phone=phone, password=password).status_code, 200)

    def test_a_password_is_still_required_and_must_match(self):
        self.assertIn("password", self.post("register", phone="9876543210").data)
        self.assertIn("password", self.post("register", phone="9876543210", password="").data)
        self.assertEqual(User.objects.count(), 0)
        self.post("register", phone="9876543210", password="1234")
        self.assertEqual(self.post("login", phone="9876543210", password="1235").status_code, 400)
        self.assertEqual(self.post("login", phone="9876543210").status_code, 400)

    def test_number_alone_never_signs_in(self):
        User.objects.create_user(phone="9876543210", password="1234")
        self.assertEqual(self.post("phone-login", phone="9876543210").status_code, 404)

    def test_same_number_in_any_format_is_one_account(self):
        User.objects.create_user(phone="+919876543210", password="1234")
        for phone in ["9876543210", "+91 98765-43210", "09876543210"]:
            self.assertIn("already has an account", str(self.post("register", phone=phone, password="x").data["phone"]))
            self.assertEqual(self.post("login", phone=phone, password="1234").status_code, 200, phone)
            self.assertEqual(self.post("login", phone=phone, password="wrong").status_code, 400, phone)
        self.assertEqual(User.objects.count(), 1)

    def test_invalid_number_is_rejected(self):
        for phone in ["", "12345", "5876543210", "+1 415 555 0100"]:
            self.assertEqual(self.post("register", phone=phone, password="1234").status_code, 400, phone)

    def test_sign_up_cannot_create_staff(self):
        self.post("register", phone="9876543210", password="1234", role="admin", is_staff=True, is_superuser=True)
        user = User.objects.get(phone="9876543210")
        self.assertEqual((user.role, user.is_staff, user.is_superuser), (User.Role.CUSTOMER, False, False))

    def test_staff_passwords_keep_their_rules(self):
        admin = User.objects.create_user(phone="9000000001", password="x", role=User.Role.SUPER_ADMIN, is_staff=True, is_superuser=True)
        client = APIClient()
        client.force_authenticate(admin)
        response = client.post("/api/v1/admin/staff/", {"phone": "9000000002", "first_name": "Ravi", "role": "order_manager", "password": "1234"}, format="json", secure=True)
        self.assertEqual(response.status_code, 400)
        self.assertIn("password", response.data)

    def test_referral_and_reseller_codes_apply(self):
        program = ReferralProgram.current()
        program.active = True
        program.save()
        referrer = User.objects.create_user(phone="9000000003", password="x")
        reseller = ResellerProfile.objects.create(customer=referrer, status=ResellerProfile.Status.APPROVED)
        response = self.post("register", phone="9876543210", password="1234", referral_code=referrer.referral_code, reseller_code=reseller.reseller_code)
        self.assertEqual(response.status_code, 201, response.data)
        self.assertTrue(Referral.objects.filter(referrer=referrer, referred__phone="9876543210").exists())
        self.assertTrue(ResellerAttribution.objects.filter(reseller=reseller, customer__phone="9876543210").exists())

    def test_double_tap_gets_a_clear_message(self):
        with mock.patch.object(RegistrationSerializer, "create", side_effect=IntegrityError):
            response = self.post("register", phone="9876543210", password="1234")
        self.assertEqual(response.status_code, 400)
        self.assertIn("already has an account", str(response.data))

    def test_sign_up_is_rate_limited(self):
        statuses = [self.post("register", phone=f"98765432{index:02d}", password="1").status_code for index in range(11)]
        self.assertEqual(statuses[-1], 429)
