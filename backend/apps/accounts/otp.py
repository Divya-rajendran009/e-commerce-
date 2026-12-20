"""One-time SMS codes for mobile-number sign-in.

Codes are 6 digits, valid for OTP_TTL_SECONDS, allow OTP_MAX_ATTEMPTS guesses,
and only a keyed hash is stored. Sending is rate limited per number
(cooldown + hourly cap) on top of the per-IP throttle on the view.

The app always creates and checks the code itself; the SMS provider only
delivers it. Choose the provider with ``SMS_BACKEND``:

- ``console`` (default): logs the code, development only. With DEBUG off it
  refuses (503) so a deployment never pretends to send codes.
- ``fast2sms``: Fast2SMS DLT route (``/dev/bulkV2``, ``route=dlt``).
  Needs FAST2SMS_API_KEY, FAST2SMS_SENDER_ID and FAST2SMS_DLT_MESSAGE_ID (the
  "Message ID" on the template card in DLT Manager, not the 19-digit template
  ID). FAST2SMS_DLT_VARIABLES gives the template's variables, separated by
  "|", with {otp} where the code goes (default "{otp}").
- ``msg91``: MSG91 SendOTP (``/api/v5/otp``) with our own code.
  Needs MSG91_AUTH_KEY and MSG91_OTP_TEMPLATE_ID (a template with ##OTP##).

Indian operators deliver OTP SMS only through a DLT-registered sender ID and
approved template, so the message text itself comes from the template.
"""
import hashlib
import hmac
import json
import logging
import os
import secrets
import urllib.error
import urllib.request
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .models import PhoneOTP

logger = logging.getLogger(__name__)

OTP_LENGTH = 6
OTP_TTL_SECONDS = 300
OTP_RESEND_SECONDS = 30
OTP_MAX_ATTEMPTS = 5
OTP_MAX_SENDS_PER_HOUR = 5


class OTPError(Exception):
    """A problem the customer can act on; the message is safe to show."""

    def __init__(self, message, status=400, retry_after=None):
        super().__init__(message)
        self.message = message
        self.status = status
        self.retry_after = retry_after


class SMSNotConfigured(OTPError):
    def __init__(self):
        super().__init__("Sign-in by SMS code is not available right now. Please sign in with your password.", status=503)


def normalize_indian_mobile(value):
    """Return the 10-digit Indian mobile number, or None if it is not one."""
    digits = "".join(ch for ch in str(value or "") if ch.isdigit())
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if len(digits) == 10 and digits[0] in "6789":
        return digits
    return None


def phone_variants(mobile):
    """Stored forms a 10-digit mobile number may have from older registrations."""
    return [mobile, f"+91{mobile}", f"91{mobile}", f"0{mobile}"]


def _hash(phone, purpose, code):
    message = f"{phone}:{purpose}:{code}".encode()
    return hmac.new(settings.SECRET_KEY.encode(), message, hashlib.sha256).hexdigest()


class SMSSendError(OTPError):
    def __init__(self):
        super().__init__("We couldn't send the code right now. Please try again in a minute.", status=502)


def _env(name):
    value = os.getenv(name, "").strip()
    if not value:
        logger.error("SMS backend %r is missing setting %s", sms_backend_name(), name)
        raise SMSNotConfigured()
    return value


def _post_json(url, payload, headers, provider):
    """POST JSON and return the decoded reply. Never retried: a retry could send (and charge) twice."""
    request = urllib.request.Request(url, data=json.dumps(payload).encode(), method="POST",
                                     headers={"Content-Type": "application/json", "Accept": "application/json", **headers})
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            body = response.read()
    except urllib.error.HTTPError as error:
        body = error.read()
        logger.error("%s SMS HTTP %s: %s", provider, error.code, body[:300])
        raise SMSSendError()
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        logger.error("%s SMS could not be reached: %s", provider, error)
        raise SMSSendError()
    try:
        return json.loads(body or b"{}")
    except ValueError:
        logger.error("%s SMS returned non-JSON: %s", provider, body[:300])
        raise SMSSendError()


def _console_backend(phone, code, message):
    if not settings.DEBUG:
        raise SMSNotConfigured()
    logger.warning("SMS to +91%s: %s", phone, message)


def _fast2sms_backend(phone, code, message):
    variables = os.getenv("FAST2SMS_DLT_VARIABLES", "").strip() or "{otp}"
    payload = {
        "route": "dlt",
        "sender_id": _env("FAST2SMS_SENDER_ID"),
        "message": _env("FAST2SMS_DLT_MESSAGE_ID"),
        "variables_values": variables.replace("{otp}", code),
        "numbers": phone,
    }
    reply = _post_json("https://www.fast2sms.com/dev/bulkV2", payload, {"authorization": _env("FAST2SMS_API_KEY")}, "Fast2SMS")
    if reply.get("return") is not True:
        logger.error("Fast2SMS refused the SMS: %s %s", reply.get("status_code"), reply.get("message"))
        raise SMSSendError()
    logger.info("Fast2SMS accepted OTP SMS to %sxxxxxx%s (request %s)", phone[:2], phone[-2:], reply.get("request_id"))


def _msg91_backend(phone, code, message):
    from urllib.parse import urlencode
    query = urlencode({
        "template_id": _env("MSG91_OTP_TEMPLATE_ID"),
        "mobile": f"91{phone}",
        "otp": code,
        "otp_length": len(code),
        "otp_expiry": max(1, OTP_TTL_SECONDS // 60),
    })
    reply = _post_json(f"https://control.msg91.com/api/v5/otp?{query}", {}, {"authkey": _env("MSG91_AUTH_KEY")}, "MSG91")
    if reply.get("type") != "success":
        logger.error("MSG91 refused the SMS: %s", reply.get("message"))
        raise SMSSendError()
    logger.info("MSG91 accepted OTP SMS to %sxxxxxx%s (request %s)", phone[:2], phone[-2:], reply.get("request_id"))


_PROVIDERS = {"console": _console_backend, "fast2sms": _fast2sms_backend, "msg91": _msg91_backend}


def sms_backend_name():
    return os.getenv("SMS_BACKEND", "console").strip().lower() or "console"


_REQUIRED_SETTINGS = {
    "fast2sms": ("FAST2SMS_API_KEY", "FAST2SMS_SENDER_ID", "FAST2SMS_DLT_MESSAGE_ID"),
    "msg91": ("MSG91_AUTH_KEY", "MSG91_OTP_TEMPLATE_ID"),
}


def sms_available():
    """Whether sign-in by SMS code can work right now (so the app can hide it if not)."""
    name = sms_backend_name()
    if name == "console":
        return bool(settings.DEBUG)
    required = _REQUIRED_SETTINGS.get(name)
    return required is not None and all(os.getenv(key, "").strip() for key in required)


def send_sms(phone, code, message):
    backend = _PROVIDERS.get(sms_backend_name())
    if backend is None:
        logger.error("Unknown SMS_BACKEND %r", sms_backend_name())
        raise SMSNotConfigured()
    backend(phone, code, message)


def issue_code(phone, purpose=PhoneOTP.Purpose.LOGIN):
    """Create and send a new code. Returns (otp, code); the code is only for dev display."""
    now = timezone.now()
    recent = PhoneOTP.objects.filter(phone=phone, purpose=purpose, created_at__gte=now - timedelta(hours=1))
    latest = recent.first()
    if latest and (now - latest.created_at).total_seconds() < OTP_RESEND_SECONDS:
        wait = OTP_RESEND_SECONDS - int((now - latest.created_at).total_seconds())
        raise OTPError(f"Please wait {wait} seconds before asking for a new code.", status=429, retry_after=wait)
    if recent.count() >= OTP_MAX_SENDS_PER_HOUR:
        raise OTPError("Too many codes were requested for this number. Please try again in an hour.", status=429, retry_after=3600)

    code = "".join(str(secrets.randbelow(10)) for _ in range(OTP_LENGTH))
    with transaction.atomic():
        PhoneOTP.objects.filter(phone=phone, purpose=purpose, consumed_at__isnull=True).update(consumed_at=now)
        otp = PhoneOTP.objects.create(
            phone=phone, purpose=purpose, code_hash=_hash(phone, purpose, code),
            expires_at=now + timedelta(seconds=OTP_TTL_SECONDS),
        )
    message = f"{code} is your Pandiyan Stores code. It expires in {OTP_TTL_SECONDS // 60} minutes. Do not share it with anyone."
    webotp_domain = os.getenv("OTP_WEBOTP_DOMAIN", "").strip()
    if webotp_domain:
        # Lets Android Chrome offer to fill the code in automatically (WebOTP format).
        message += f"\n\n@{webotp_domain} #{code}"
    try:
        send_sms(phone, code, message)
    except OTPError:
        otp.delete()  # nothing was delivered: don't count it against the cooldown or hourly cap
        raise
    return otp, code


def verify_code(phone, code, purpose=PhoneOTP.Purpose.LOGIN):
    """Consume the current code for this number if ``code`` matches; raise OTPError otherwise."""
    code = "".join(ch for ch in str(code or "") if ch.isdigit())
    error = None
    with transaction.atomic():
        otp = (PhoneOTP.objects.select_for_update()
               .filter(phone=phone, purpose=purpose, consumed_at__isnull=True)
               .first())
        if otp is None or otp.expires_at <= timezone.now():
            error = OTPError("This code has expired. Please ask for a new one.")
        elif otp.attempts >= OTP_MAX_ATTEMPTS:
            error = OTPError("Too many wrong attempts. Please ask for a new code.")
        else:
            otp.attempts += 1
            if len(code) == OTP_LENGTH and hmac.compare_digest(otp.code_hash, _hash(phone, purpose, code)):
                otp.consumed_at = timezone.now()
            else:
                left = OTP_MAX_ATTEMPTS - otp.attempts
                error = OTPError(f"That code is not right. {left} {'try' if left == 1 else 'tries'} left." if left else "Too many wrong attempts. Please ask for a new code.")
            # Saved before raising: an exception inside the atomic block would roll back the attempt count.
            otp.save(update_fields=["attempts", "consumed_at"])
    if error:
        raise error
    return otp
