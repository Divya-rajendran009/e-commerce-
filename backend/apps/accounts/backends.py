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
            user = User.objects.filter(email__iexact=identifier).first()
        else:
            user = User.objects.filter(phone=normalize_phone(identifier)).first()
        if user is None:
            User().set_password(password)  # constant-ish timing for unknown accounts
            return None
        if user.check_password(password) and self.user_can_authenticate(user):
            return user
        return None
