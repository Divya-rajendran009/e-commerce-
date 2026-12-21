from rest_framework import permissions, status
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.exceptions import TokenError
from django.conf import settings
from django.db import IntegrityError, transaction
from .models import PhoneOTP, User
from .serializers import LoginSerializer, LogoutSerializer, OTPRequestSerializer, OTPVerifySerializer, RegistrationSerializer, UserSerializer, referrer_for_code

class RegisterView(APIView):
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "register"
    serializer_class = RegistrationSerializer

    def post(self, request):
        serializer = RegistrationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            user = serializer.save()
        except IntegrityError:  # the same number signed up at the same moment (e.g. a double tap)
            raise ValidationError({"phone": ["This number already has an account. Please sign in."]})
        refresh = RefreshToken.for_user(user)
        return Response({"user": UserSerializer(user).data, "access": str(refresh.access_token), "refresh": str(refresh)}, status=status.HTTP_201_CREATED)

class LoginView(APIView):
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "login"
    serializer_class = LoginSerializer

    def post(self, request):
        serializer = LoginSerializer(data=request.data, context={"request": request})
        try:
            serializer.is_valid(raise_exception=True)
        except ValidationError:
            from apps.customer_services.models import SecurityEvent
            identifier = str(request.data.get("phone") or request.data.get("email") or "")[:254]
            SecurityEvent.objects.create(
                event_type="failed_login",
                email=identifier,
                ip_address=self._client_ip(request),
            )
            raise
        payload = serializer.save()
        user = serializer.validated_data["user"]
        if user.role != "customer" and (not user.is_staff or not user.is_active):
            return Response({"detail": "Administrator access is not enabled."}, status=status.HTTP_403_FORBIDDEN)
        if user.role != "customer":
            from apps.customer_services.models import SecurityEvent
            SecurityEvent.objects.create(
                event_type="staff_login",
                email=user.email or user.phone,
                ip_address=self._client_ip(request),
            )
        return Response(payload)

    @staticmethod
    def _client_ip(request):
        forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "").split(",")[0].strip()
        return forwarded or request.META.get("REMOTE_ADDR") or None

class LogoutView(APIView):
    serializer_class = LogoutSerializer

    def post(self, request):
        try:
            RefreshToken(request.data["refresh"]).blacklist()
        except (KeyError, ValueError, TokenError):
            return Response({"detail": "A valid refresh token is required."}, status=status.HTTP_400_BAD_REQUEST)
        return Response(status=status.HTTP_205_RESET_CONTENT)

def _otp_error_response(error):
    response = Response({"detail": error.message}, status=error.status)
    if error.retry_after:
        response["Retry-After"] = str(error.retry_after)
    return response


def _code_sent_response(code):
    from .otp import OTP_RESEND_SECONDS, OTP_TTL_SECONDS, sms_backend_name
    payload = {"detail": "We sent a 6-digit code to your mobile number.", "expires_in": OTP_TTL_SECONDS, "resend_in": OTP_RESEND_SECONDS}
    if settings.DEBUG and sms_backend_name() == "console":
        payload["dev_code"] = code  # local development only: no SMS is really sent
    return Response(payload)


class OTPStatusView(APIView):
    """Tells the sign-in page whether to offer SMS codes."""
    permission_classes = [permissions.AllowAny]

    def get(self, request):
        from .otp import sms_available
        return Response({"available": sms_available()})


class OTPRequestView(APIView):
    """Send a sign-in code. The response is the same whether or not an account exists."""
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "otp_request"
    serializer_class = OTPRequestSerializer

    def post(self, request):
        from .otp import OTPError, issue_code
        serializer = OTPRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            _, code = issue_code(serializer.validated_data["phone"])
        except OTPError as error:
            return _otp_error_response(error)
        return _code_sent_response(code)


class OTPVerifyView(APIView):
    """Check a sign-in code. Signs in an existing customer or creates a new account."""
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "login"
    serializer_class = OTPVerifySerializer

    def post(self, request):
        from .otp import OTPError, phone_variants, verify_code
        serializer = OTPVerifySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        mobile = serializer.validated_data["phone"]
        user = User.objects.filter(phone__in=phone_variants(mobile)).order_by("pk").first()
        referrer = None
        if user is None:
            referrer = referrer_for_code(serializer.validated_data.get("referral_code"), mobile)
        try:
            verify_code(mobile, serializer.validated_data["code"])
        except OTPError as error:
            from apps.customer_services.models import SecurityEvent
            SecurityEvent.objects.create(event_type="failed_login", email=mobile, ip_address=LoginView._client_ip(request))
            return _otp_error_response(error)
        created = False
        if user is None:
            with transaction.atomic():
                user = User.objects.create_user(phone=mobile, password=None)
                if referrer:
                    from apps.referrals.models import Referral
                    Referral.objects.create(referrer=referrer, referred=user)
            created = True
        elif not user.is_active:
            return Response({"detail": "This account is inactive."}, status=status.HTTP_400_BAD_REQUEST)
        elif user.role != User.Role.CUSTOMER or user.is_staff:
            return Response({"detail": "Staff accounts sign in with their password."}, status=status.HTTP_403_FORBIDDEN)
        refresh = RefreshToken.for_user(user)
        return Response({"user": UserSerializer(user).data, "access": str(refresh.access_token), "refresh": str(refresh), "is_new_user": created},
                        status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


class DeleteAccountOTPView(APIView):
    """Send a confirmation code to the signed-in customer's own number (for accounts without a password)."""
    permission_classes = [permissions.IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "otp_request"

    def post(self, request):
        from .otp import OTPError, issue_code, normalize_indian_mobile
        mobile = normalize_indian_mobile(request.user.phone)
        if not mobile:
            return Response({"detail": "Your account has no Indian mobile number to send a code to."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            _, code = issue_code(mobile, PhoneOTP.Purpose.DELETE_ACCOUNT)
        except OTPError as error:
            return _otp_error_response(error)
        return _code_sent_response(code)


class DeleteAccountView(APIView):
    permission_classes = [permissions.IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "login"

    def post(self, request):
        if request.data.get("code"):
            from .otp import OTPError, normalize_indian_mobile, verify_code
            try:
                verify_code(normalize_indian_mobile(request.user.phone) or "", request.data["code"], PhoneOTP.Purpose.DELETE_ACCOUNT)
            except OTPError as error:
                raise ValidationError({"code": error.message})
        elif not request.user.check_password(str(request.data.get("password", ""))):
            raise ValidationError({"password": "Password is incorrect."})
        from .deletion import delete_customer_account
        delete_customer_account(request.user)
        return Response(status=status.HTTP_204_NO_CONTENT)

class MeView(APIView):
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = UserSerializer

    def get(self, request):
        return Response(UserSerializer(request.user).data)

    def patch(self, request):
        serializer = UserSerializer(request.user, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)
