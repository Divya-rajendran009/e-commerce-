from datetime import timedelta
from decimal import Decimal
from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone


def default_qualifying_order_statuses():
    return ["delivered"]

def default_referral_rates():
    return {
        1: Decimal("1.00"),
        2: Decimal("0.75"),
        3: Decimal("0.50"),
        4: Decimal("0.40"),
        5: Decimal("0.30"),
    }


class ReferralProgram(models.Model):
    class CategoryScope(models.TextChoices):
        ALL = "all", "All Categories"
        SPECIFIC = "specific", "Specific Categories"

    active = models.BooleanField(default=True)
    reward_type = models.CharField(max_length=12, choices=[("wallet", "Wallet credit")], default="wallet")
    referrer_reward = models.DecimalField(max_digits=8, decimal_places=2, default=Decimal("100.00"), validators=[MinValueValidator(0)])
    customer_reward = models.DecimalField(max_digits=8, decimal_places=2, default=Decimal("50.00"), validators=[MinValueValidator(0)])
    minimum_order_amount = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("500.00"), validators=[MinValueValidator(0)])
    qualification_threshold = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("1000.00"), validators=[MinValueValidator(0)])
    qualification_period = models.CharField(max_length=20, choices=[("calendar_month", "Calendar month"), ("rolling_days", "Rolling days")], default="rolling_days")
    qualification_period_days = models.PositiveIntegerField(default=30, validators=[MinValueValidator(1), MaxValueValidator(3650)])
    max_reward_per_referral = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True, validators=[MinValueValidator(0)])
    max_depth = models.PositiveSmallIntegerField(default=5, validators=[MinValueValidator(1), MaxValueValidator(5)])
    qualifying_order_statuses = models.JSONField(default=default_qualifying_order_statuses)
    reward_on_first_qualifying_order_only = models.BooleanField(default=True)
    reward_referrer = models.BooleanField(default=True)
    reward_ancestors = models.BooleanField(default=True)
    reward_referred_customer = models.BooleanField(default=True)
    reverse_on_full_refund = models.BooleanField(default=True)
    reverse_on_cancellation = models.BooleanField(default=True)
    wallet_spending_enabled = models.BooleanField(default=False)
    # Days until a wallet credit expires, applied when the credit is added. Empty means credits never expire.
    wallet_expiry_days = models.PositiveIntegerField(null=True, blank=True, default=30, validators=[MinValueValidator(1), MaxValueValidator(3650)])
    # Smallest order total (after discounts, including delivery) that wallet money can be used on.
    wallet_min_order_amount = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("1000.00"), db_default=Decimal("1000.00"), validators=[MinValueValidator(0)])
    configuration_version = models.PositiveIntegerField(default=1)
    category_scope = models.CharField(max_length=12, choices=CategoryScope.choices, default=CategoryScope.ALL)
    category_overrides_enabled = models.BooleanField(default=True)
    referral_rewards_enabled = models.BooleanField(default=True)
    updated_at = models.DateTimeField(auto_now=True)

    @classmethod
    def current(cls):
        program = cls.objects.get_or_create(pk=1)[0]
        existing_levels = set(program.level_rules.filter(category__isnull=True).values_list("level", flat=True))
        for level, rate in default_referral_rates().items():
            if level in existing_levels:
                continue
            ReferralLevelRule.objects.filter(category__isnull=True).get_or_create(
                program=program,
                level=level,
                defaults={
                    "reward_type": ReferralLevelRule.RewardType.PERCENTAGE,
                    "amount": rate,
                },
            )
        return program


class ReferralLevelRule(models.Model):
    class RewardType(models.TextChoices):
        FIXED = "fixed", "Fixed wallet credit"
        PERCENTAGE = "percentage", "Percentage of qualifying order"

    program = models.ForeignKey(ReferralProgram, related_name="level_rules", on_delete=models.CASCADE)
    level = models.PositiveSmallIntegerField(validators=[MinValueValidator(1), MaxValueValidator(5)])
    reward_type = models.CharField(max_length=12, choices=RewardType.choices, default=RewardType.FIXED)
    amount = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.00"), validators=[MinValueValidator(0)])
    active = models.BooleanField(default=True)
    category = models.ForeignKey(
        "catalog.Category",
        related_name="referral_level_rules",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
    )
    scope_key = models.CharField(max_length=32, default="all", editable=False)

    class Meta:
        ordering = ["level"]
        constraints = [
            models.UniqueConstraint(fields=["program", "level", "scope_key"], name="unique_referral_program_level_scope"),
            models.CheckConstraint(condition=models.Q(level__gte=1, level__lte=6), name="referral_rule_level_range"),
            models.CheckConstraint(condition=models.Q(amount__gte=0), name="referral_rule_amount_nonnegative"),
            models.CheckConstraint(
                condition=~models.Q(reward_type="percentage") | models.Q(amount__lte=100),
                name="referral_percentage_max_100",
            ),
        ]

    def save(self, *args, **kwargs):
        self.scope_key = f"category:{self.category_id}" if self.category_id else "all"
        super().save(*args, **kwargs)


class Referral(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending first qualifying order"
        COMPLETED = "completed", "Reward issued"
        INACTIVE = "inactive", "Program inactive"

    referrer = models.ForeignKey(settings.AUTH_USER_MODEL, related_name="sent_referrals", on_delete=models.PROTECT)
    referred = models.OneToOneField(settings.AUTH_USER_MODEL, related_name="referral_attribution", on_delete=models.PROTECT)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    qualifying_order = models.ForeignKey("orders.Order", null=True, blank=True, related_name="qualified_referrals", on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["referrer", "status"])]
        constraints = [models.CheckConstraint(condition=~models.Q(referrer=models.F("referred")), name="referral_not_self")]

class ReferralReward(models.Model):
    class RecipientType(models.TextChoices):
        REFERRER = "referrer", "Referrer"
        CUSTOMER = "customer", "Referred customer"
        ANCESTOR = "ancestor", "Downline ancestor"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        CREDITED = "credited", "Credited"
        REVERSED = "reversed", "Reversed"
        INELIGIBLE = "ineligible", "Ineligible"
        EXPIRED = "expired", "Expired"

    referral = models.ForeignKey(Referral, related_name="rewards", on_delete=models.PROTECT)
    recipient = models.ForeignKey(settings.AUTH_USER_MODEL, related_name="referral_rewards", on_delete=models.PROTECT)
    recipient_type = models.CharField(max_length=12, choices=RecipientType.choices)
    order = models.ForeignKey("orders.Order", null=True, blank=True, related_name="referral_rewards", on_delete=models.PROTECT)
    level = models.PositiveSmallIntegerField(default=1, validators=[MinValueValidator(0), MaxValueValidator(5)])
    reward_type = models.CharField(max_length=12, default="wallet")
    amount = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(0)])
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.CREDITED)
    pending_expires_at = models.DateTimeField(null=True, blank=True, db_index=True)
    eligible_order_amount = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.00"))
    configuration_version = models.PositiveIntegerField(default=1)
    configuration_snapshot = models.JSONField(default=dict, blank=True)
    idempotency_key = models.CharField(max_length=100, unique=True, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["order", "recipient", "level"], name="unique_referral_order_reward_level")]
        ordering = ["-created_at"]


class WalletLedger(models.Model):
    class TransactionType(models.TextChoices):
        REDEMPTION = "redemption", "Checkout payment"
        RESTORE = "restore", "Checkout refund"
        CREDIT = "credit", "Credit"
        REVERSAL = "reversal", "Reversal"
        ADJUSTMENT = "adjustment", "Manual adjustment"
        EXPIRY = "expiry", "Expired"

    class Status(models.TextChoices):
        CREDITED = "credited", "Credited"
        REVERSED = "reversed", "Reversed"

    reward = models.ForeignKey(ReferralReward, related_name="ledger_entries", null=True, blank=True, on_delete=models.PROTECT)
    customer = models.ForeignKey(settings.AUTH_USER_MODEL, related_name="wallet_entries", on_delete=models.PROTECT)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    description = models.CharField(max_length=200)
    transaction_type = models.CharField(max_length=12, choices=TransactionType.choices, default=TransactionType.CREDIT)
    currency = models.CharField(max_length=3, default="INR")
    order = models.ForeignKey("orders.Order", null=True, blank=True, related_name="wallet_entries", on_delete=models.PROTECT)
    referral = models.ForeignKey(Referral, null=True, blank=True, related_name="wallet_entries", on_delete=models.PROTECT)
    level = models.PositiveSmallIntegerField(null=True, blank=True, validators=[MinValueValidator(0), MaxValueValidator(5)])
    configuration_version = models.PositiveIntegerField(default=1)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.CREDITED)
    idempotency_key = models.CharField(max_length=100, unique=True, null=True, blank=True)
    reversal_of = models.OneToOneField("self", related_name="reversal", null=True, blank=True, on_delete=models.PROTECT)
    # Set on money added to the wallet. Unspent money is removed by an "expiry" entry; see wallet.py.
    expires_at = models.DateTimeField(null=True, blank=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(condition=~models.Q(amount=0), name="wallet_ledger_amount_nonzero"),
            models.CheckConstraint(
                condition=(
                    models.Q(transaction_type="credit", amount__gt=0)
                    | models.Q(transaction_type="reversal", amount__lt=0)
                    | models.Q(transaction_type="adjustment")
                    | models.Q(transaction_type="redemption", amount__lt=0)
                    | models.Q(transaction_type="restore", amount__gt=0)
                    | models.Q(transaction_type="expiry", amount__lt=0)
                ),
                name="wallet_ledger_signed_transaction",
            ),
        ]

    def save(self, *args, **kwargs):
        # Every way of adding money (rewards, refunds, manual credits) gets the current expiry period.
        if self._state.adding and self.amount > 0 and self.expires_at is None:
            days = ReferralProgram.objects.filter(pk=1).values_list("wallet_expiry_days", flat=True).first()
            if days:
                self.expires_at = timezone.now() + timedelta(days=days)
        super().save(*args, **kwargs)
