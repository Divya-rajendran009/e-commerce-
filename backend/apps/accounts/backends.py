from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend


def normalize_phone(value):
    """Keep digits and a single leading '+', the same form stored at registration."""
    return "".join(ch for ch in str(value or "") if ch.isdigit() or ch == "+")


class PhoneOrEmailBackend(ModelBackend):
    """Sign in with the mobile number (primary). An email is still accepted if the account has one."""

    def authenticate(self, request, username=None, password=None, **kwargs):
        identifier = (username or kwargs.get("phone") or kwargs.get("email") or "").strip()
        if not identifier or password is None:
            return None
        User = get_user_model()
        if "@" in identifier:
            users = list(User.objects.filter(email__iexact=identifier)[:1])
        else:
            users = self._users_for_phone(User, identifier)
        if not users:
            User().set_password(password)  # constant-ish timing for unknown accounts
        return next((user for user in users if user.check_password(password) and self.user_can_authenticate(user)), None)

    @staticmethod
    def _users_for_phone(User, identifier):
        """The number exactly as typed, else the same Indian number stored with or without +91 / 0."""
        from .otp import normalize_indian_mobile, phone_variants
        exact = list(User.objects.filter(phone=normalize_phone(identifier)))
        mobile = normalize_indian_mobile(identifier)
        if exact or not mobile:
            return exact
        return list(User.objects.filter(phone__in=phone_variants(mobile)).order_by("pk"))
