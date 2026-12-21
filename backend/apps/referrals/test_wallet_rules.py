from datetime import timedelta
from decimal import Decimal
from importlib import import_module
from uuid import uuid4

from django.apps import apps
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.catalog.models import Category, Product
from apps.orders.models import Order
from apps.orders.services import change_order_status, place_order

from .models import Referral, ReferralProgram, ReferralReward, WalletLedger
from .services import reverse_referral_rewards_for_order
from .wallet import balance, expire_all_credits, next_expiry


class WalletRulesTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(phone="9000000001", password="1")
        self.program = ReferralProgram.current()
        self.program.wallet_spending_enabled = True
        self.program.save()
        category = Category.objects.create(name="Rice", slug="rice")
        self.product = Product.objects.create(category=category, name="Rice", slug="rice", sku="RICE", price=970, stock=30)
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def credit(self, amount, *, expires_in=None, **fields):
        extra = {} if expires_in is None else {"expires_at": timezone.now() + timedelta(days=expires_in)}
        return WalletLedger.objects.create(customer=self.user, amount=Decimal(amount), description="Reward", **{"transaction_type": "credit", **extra, **fields})

    def payload(self, **fields):
        return dict(customer_name="Customer", phone="9000000001", address="Test address", delivery_pin_code="625531",
                    items=[{"product_id": self.product.pk, "quantity": 1}], use_wallet=True, checkout_key=uuid4(), **fields)

    def quote(self):
        return self.client.post("/api/v1/orders/quote/", {"items": self.payload()["items"], "delivery_pin_code": "625531", "use_wallet": True}, format="json", secure=True).data

    # Expiry

    def test_new_credits_last_thirty_days(self):
        entry = self.credit(100)
        self.assertAlmostEqual(entry.expires_at, timezone.now() + timedelta(days=30), delta=timedelta(minutes=1))
        self.assertEqual(balance(self.user, entry.expires_at - timedelta(seconds=1)), 100)
        self.assertEqual(balance(self.user, entry.expires_at), 0)

    def test_expiry_is_recorded_once_and_only_for_unspent_money(self):
        self.credit(100, expires_in=-1)
        WalletLedger.objects.create(customer=self.user, amount=-40, transaction_type="redemption")
        self.credit(25, expires_in=10)
        for _ in range(3):
            self.assertEqual(balance(self.user), 25)
        expired = WalletLedger.objects.get(transaction_type="expiry")
        self.assertEqual((expired.amount, expired.description), (Decimal("-60"), "Wallet credit expired"))

    def test_money_that_expires_soonest_is_spent_first(self):
        self.credit(100, expires_in=20)
        self.credit(50, expires_in=5)
        WalletLedger.objects.create(customer=self.user, amount=-70, transaction_type="redemption")
        self.assertEqual(next_expiry(self.user)["amount"], 80)
        self.assertEqual(balance(self.user, timezone.now() + timedelta(days=6)), 80)

    def test_debt_is_paid_by_the_next_credit_before_it_can_expire(self):
        WalletLedger.objects.create(customer=self.user, amount=-30, transaction_type="adjustment")
        self.credit(100, expires_in=1)
        self.assertEqual(balance(self.user), 70)
        self.assertEqual(balance(self.user, timezone.now() + timedelta(days=2)), 0)

    def test_no_expiry_when_the_setting_is_empty(self):
        self.program.wallet_expiry_days = None
        self.program.save()
        self.assertIsNone(self.credit(100).expires_at)
        self.assertEqual(balance(self.user, timezone.now() + timedelta(days=5000)), 100)
        self.assertIsNone(next_expiry(self.user))

    def test_changing_the_period_leaves_existing_credits_alone(self):
        entry = self.credit(100)
        self.program.wallet_expiry_days = 1
        self.program.save()
        entry.refresh_from_db()
        self.assertEqual(balance(self.user, timezone.now() + timedelta(days=29)), 100)

    def test_reversing_an_expired_reward_does_not_take_the_money_twice(self):
        buyer = User.objects.create_user(phone="9000000002", password="1")
        order = Order.objects.create(customer=buyer, customer_name="B", phone="9000000002", address="A", subtotal=500, total=500)
        referral = Referral.objects.create(referrer=self.user, referred=buyer)
        for level, spent, expected in ((1, 0, 0), (2, 40, -40)):
            WalletLedger.objects.filter(customer=self.user).delete()
            reward = ReferralReward.objects.create(referral=referral, recipient=self.user, recipient_type="referrer", order=order, level=level, amount=100)
            self.credit(100, expires_in=-1, reward=reward, idempotency_key=f"wallet:{level}")
            if spent:
                WalletLedger.objects.create(customer=self.user, amount=-spent, transaction_type="redemption")
            self.assertEqual(balance(self.user), 0)
            reverse_referral_rewards_for_order(order, reason="returned")
            self.assertEqual(balance(self.user), expected)

    def test_expired_money_cannot_be_redeemed(self):
        self.credit(100, expires_in=-1)
        self.assertEqual(Decimal(self.quote()["wallet_amount"]), 0)
        self.assertEqual(place_order(customer=self.user, payload=self.payload()).wallet_amount, 0)

    def test_cancelled_order_returns_money_with_a_new_expiry(self):
        self.credit(100, expires_in=2)
        order = place_order(customer=self.user, payload=self.payload())
        self.assertEqual(balance(self.user), 0)
        change_order_status(order=order, new_status="cancelled")
        self.assertEqual(balance(self.user, timezone.now() + timedelta(days=29)), 100)
        self.assertEqual(balance(self.user, timezone.now() + timedelta(days=31)), 0)

    def test_store_wide_expiry_and_api(self):
        self.credit(100, expires_in=-1)
        self.credit(60, expires_in=3)
        expire_all_credits()
        self.assertEqual(WalletLedger.objects.filter(transaction_type="expiry").count(), 1)
        wallet = self.client.get("/api/v1/referrals/me/wallet/", secure=True).data
        self.assertEqual((wallet["balance"], wallet["next_expiry"]["amount"], wallet["expiry_days"], wallet["min_order_amount"]), (60, 60, 30, 1000))
        dashboard = self.client.get("/api/v1/referrals/me/", secure=True)
        self.assertEqual(Decimal(dashboard.data["wallet_balance"]), 60)
        self.assertIn("expires_at", dashboard.json()["wallet_next_expiry"])

    def test_existing_money_gets_thirty_days_from_the_launch(self):
        entry = self.credit(100)
        WalletLedger.objects.filter(pk=entry.pk).update(expires_at=None, created_at=timezone.now() - timedelta(days=200))
        ReferralProgram.objects.update(wallet_expiry_days=None)
        import_module("apps.referrals.migrations.0011_start_wallet_expiry").start_expiry(apps, None)
        self.program.refresh_from_db()
        self.assertEqual(self.program.wallet_expiry_days, 30)
        self.assertEqual(balance(self.user, timezone.now() + timedelta(days=29)), 100)
        self.assertEqual(balance(self.user, timezone.now() + timedelta(days=31)), 0)

    # Minimum order

    def test_minimum_is_the_final_price_and_includes_exactly_one_thousand(self):
        self.credit(100)
        quote = self.quote()  # 970 + 30 delivery
        self.assertEqual((quote["total"], quote["wallet_amount"]), (1000, 100))
        self.assertEqual(place_order(customer=self.user, payload=self.payload()).wallet_amount, 100)

    def test_below_the_minimum_the_wallet_is_refused_and_untouched(self):
        self.credit(100)
        Product.objects.update(price=Decimal("969.99"))
        self.assertEqual(self.quote()["wallet_amount"], 0)
        response = self.client.post("/api/v1/orders/", self.payload(), format="json", secure=True)
        self.assertEqual(response.status_code, 400)
        self.assertIn("₹1000.00 or more", str(response.data["use_wallet"]))
        self.assertEqual((balance(self.user), Order.objects.count()), (100, 0))
        self.assertEqual(self.client.post("/api/v1/orders/", {**self.payload(), "use_wallet": False}, format="json", secure=True).status_code, 201)
