import io
import json
import os
import urllib.error
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from .models import PhoneOTP

FAST2SMS_ENV = {"SMS_BACKEND": "fast2sms", "FAST2SMS_API_KEY": "test-key", "FAST2SMS_SENDER_ID": "PANDYN", "FAST2SMS_DLT_MESSAGE_ID": "171234"}
MSG91_ENV = {"SMS_BACKEND": "msg91", "MSG91_AUTH_KEY": "test-auth", "MSG91_OTP_TEMPLATE_ID": "tmpl-1"}


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def reply(payload):
    return FakeResponse(json.dumps(payload).encode())


@override_settings(DEBUG=False)
class SMSProviderTests(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def request_code(self):
        return APIClient().post("/api/v1/auth/otp/request/", {"phone": "+91 98765 43210"}, format="json", secure=True)

    def send(self, env, response):
        with mock.patch.dict(os.environ, env, clear=False), \
                mock.patch("apps.accounts.otp.urllib.request.urlopen", side_effect=[response] if not isinstance(response, Exception) else response) as urlopen, \
                mock.patch("apps.accounts.otp.secrets.randbelow", return_value=7):
            result = self.request_code()
        return result, urlopen

    def test_fast2sms_sends_our_code_through_the_dlt_template(self):
        response, urlopen = self.send({**FAST2SMS_ENV, "FAST2SMS_DLT_VARIABLES": "{otp}|5"}, reply({"return": True, "request_id": "abc"}))
        self.assertEqual(response.status_code, 200, response.data)
        self.assertNotIn("dev_code", response.data)
        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url, "https://www.fast2sms.com/dev/bulkV2")
        self.assertEqual(request.get_header("Authorization"), "test-key")  # bare key, no "Bearer"
        self.assertEqual(json.loads(request.data), {"route": "dlt", "sender_id": "PANDYN", "message": "171234", "variables_values": "777777|5", "numbers": "9876543210"})
        self.assertEqual(PhoneOTP.objects.count(), 1)

    def test_msg91_sends_our_code(self):
        response, urlopen = self.send(MSG91_ENV, reply({"type": "success", "request_id": "r1"}))
        self.assertEqual(response.status_code, 200, response.data)
        request = urlopen.call_args.args[0]
        url = urlsplit(request.full_url)
        self.assertEqual(url.netloc + url.path, "control.msg91.com/api/v5/otp")
        query = parse_qs(url.query)
        self.assertEqual((query["mobile"], query["otp"], query["template_id"], query["otp_expiry"]), (["919876543210"], ["777777"], ["tmpl-1"], ["5"]))
        self.assertEqual(request.get_header("Authkey"), "test-auth")

    def test_refused_send_reports_an_error_and_frees_the_number(self):
        for env, refusal in [(FAST2SMS_ENV, {"return": False, "status_code": 424, "message": "Invalid Message ID"}),
                             (MSG91_ENV, {"type": "error", "message": "The provided flow ID or template ID is invalid."})]:
            cache.clear()
            response, _ = self.send(env, reply(refusal))
            self.assertEqual(response.status_code, 502, env["SMS_BACKEND"])
            self.assertEqual(PhoneOTP.objects.count(), 0)  # no cooldown for a code that was never sent

    def test_network_and_http_errors(self):
        response, _ = self.send(FAST2SMS_ENV, urllib.error.URLError("down"))
        self.assertEqual(response.status_code, 502)
        cache.clear()
        http_error = urllib.error.HTTPError("https://www.fast2sms.com/dev/bulkV2", 401, "Unauthorized", {}, io.BytesIO(b'{"return":false}'))
        response, _ = self.send(FAST2SMS_ENV, http_error)
        self.assertEqual(response.status_code, 502)

    def test_missing_settings_turn_sms_sign_in_off(self):
        response, urlopen = self.send({"SMS_BACKEND": "fast2sms", "FAST2SMS_API_KEY": "", "FAST2SMS_SENDER_ID": "", "FAST2SMS_DLT_MESSAGE_ID": ""}, reply({}))
        self.assertEqual(response.status_code, 503)
        urlopen.assert_not_called()
        cache.clear()
        response, _ = self.send({"SMS_BACKEND": "carrier-pigeon"}, reply({}))
        self.assertEqual(response.status_code, 503)

    @override_settings(DEBUG=True)
    def test_real_provider_never_shows_the_code_even_in_debug(self):
        response, _ = self.send(MSG91_ENV, reply({"type": "success"}))
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("dev_code", response.data)


class OTPStatusTests(TestCase):
    def status(self, env, debug):
        with mock.patch.dict(os.environ, env, clear=False), override_settings(DEBUG=debug):
            return APIClient().get("/api/v1/auth/otp/status/", secure=True).data["available"]

    def test_status_reflects_configuration(self):
        self.assertTrue(self.status({"SMS_BACKEND": "console"}, True))
        self.assertFalse(self.status({"SMS_BACKEND": "console"}, False))
        self.assertTrue(self.status(FAST2SMS_ENV, False))
        self.assertFalse(self.status({**FAST2SMS_ENV, "FAST2SMS_API_KEY": ""}, False))
        self.assertTrue(self.status(MSG91_ENV, False))
        self.assertFalse(self.status({"SMS_BACKEND": "carrier-pigeon"}, False))
