import secrets
import string

from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.db import models
from django.db.models.functions import Lower

def referral_code():
    alphabet = string.ascii_uppercase + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(8))

class UserManager(BaseUserManager):
    use_in_migrations = True

    def create_user(self, phone=None, password=None, **extra_fields):
        if not phone:
            raise ValueError("A mobile number is required")
        email = extra_fields.pop("email", None)
        # Email is optional: store NULL (not "") so the unique constraint allows many accounts without one.
        extra_fields["email"] = self.normalize_email(email).strip().lower() if email and email.strip() else None
        user = self.model(phone=phone, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, phone=None, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        extra_fields.setdefault("role", User.Role.ADMIN)
        return self.create_user(phone, password, **extra_fields)

class User(AbstractUser):
    class Role(models.TextChoices):
        CUSTOMER = "customer", "Customer"
        DELIVERY_PARTNER = "delivery_partner", "Delivery Partner"
        ADMIN = "admin", "Administrator"
        SUPER_ADMIN = "super_admin", "Super Admin"
        PRODUCT_MANAGER = "product_manager", "Product Manager"
        ORDER_MANAGER = "order_manager", "Order Manager"
        INVENTORY_MANAGER = "inventory_manager", "Inventory Manager"
        CUSTOMER_SUPPORT = "customer_support", "Customer Support"
        MARKETING_MANAGER = "marketing_manager", "Marketing Manager"
        FINANCE_MANAGER = "finance_manager", "Finance Manager"

    username = None
    email = models.EmailField(unique=True, null=True, blank=True)
    phone = models.CharField(max_length=20, unique=True)
    role = models.CharField(max_length=24, choices=Role.choices, default=Role.CUSTOMER)
    admin_modules = models.JSONField(default=list, blank=True)
    referral_code = models.CharField(max_length=8, unique=True, default=referral_code)
    is_active = models.BooleanField(default=True)
    # Set when a customer finishes (or skips) the first-login welcome steps.
    onboarding_completed_at = models.DateTimeField(null=True, blank=True)
    USERNAME_FIELD = "phone"
    REQUIRED_FIELDS = ["first_name"]
    objects = UserManager()

    class Meta:
        constraints = [models.UniqueConstraint(Lower("email"), name="unique_user_email_case_insensitive")]

    def __str__(self):
        return self.phone


class PhoneOTP(models.Model):
    """A one-time sign-in code sent by SMS. Only a keyed hash of the code is stored."""

    class Purpose(models.TextChoices):
        LOGIN = "login", "Sign in"
        DELETE_ACCOUNT = "delete_account", "Delete account"

    phone = models.CharField(max_length=20, db_index=True)
    purpose = models.CharField(max_length=20, choices=Purpose.choices, default=Purpose.LOGIN)
    code_hash = models.CharField(max_length=64)
    attempts = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    expires_at = models.DateTimeField()
    consumed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.phone} ({self.purpose})"
