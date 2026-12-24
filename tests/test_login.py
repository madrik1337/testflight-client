import json
import sys
import unittest
from unittest import mock

with mock.patch.dict(sys.modules, {"apple_auth": mock.MagicMock()}):
    from tfclient import login

COOKIES = [
    {"name": "mz_at0-1234567890", "value": "SECRET", "domain": "apple.com", "path": "/", "host_only": False, "expires": 0},
    {"name": "local", "value": "SECRET2", "domain": "buy.itunes.apple.com", "path": "/x", "host_only": True, "expires": 0},
    {"name": "old", "value": "SECRET3", "domain": "apple.com", "path": "/", "host_only": False, "expires": 1},
]
CONTEXT = {"storeCookies": {"mz_at0-1234567890": "SECRET"},
           "headers": {"User-Agent": login.HEADERS["User-Agent"], "X-Apple-Store-Front": "143469-16,29"}}


class Login(unittest.TestCase):
    def test_uses_the_first_accepted_variant(self):
        def attempt(context):
            if context["headers"]["X-Apple-Store-Front"] != "143469-16,29" or "4.4.0" not in context["headers"]["User-Agent"]:
                raise RuntimeError("HTTP 401")
            return "client"
        client, context = login.open_session(CONTEXT, COOKIES, attempt, pause=0)
        self.assertEqual((client, context["useAmd"]), ("client", True))

    def sign_in(self, native, legacy=None):
        legacy = legacy or mock.Mock(return_value=("old client", "old context"))
        with mock.patch.object(login, "native_login", native), mock.patch.object(login, "legacy_login", legacy), \
                mock.patch("builtins.print"):
            return login.sign_in("config", "email", "password", b"hardware"), legacy

    def test_native_login_comes_first(self):
        result, legacy = self.sign_in(mock.Mock(return_value=("client", "context")))
        self.assertEqual(result, ("client", "context"))
        legacy.assert_not_called()

    def test_falls_back_when_testflight_rejects_the_native_login(self):
        result, _ = self.sign_in(mock.Mock(side_effect=login.LoginRejected("HTTP 401 Apple error 102")))
        self.assertEqual(result, ("old client", "old context"))

    def test_wrong_password_is_not_sent_twice(self):
        legacy = mock.Mock()
        with self.assertRaisesRegex(RuntimeError, "-5000"):
            self.sign_in(mock.Mock(side_effect=RuntimeError("Native Store login rejected (Apple failure -5000)")), legacy)
        legacy.assert_not_called()

    def test_code_is_asked_until_it_has_six_digits(self):
        with mock.patch("builtins.input", side_effect=["123", "123 456"]), mock.patch("builtins.print"):
            self.assertEqual(login.ask_code(), "123456")

    def test_no_code_stops_the_login(self):
        legacy = mock.Mock()
        with mock.patch("builtins.input", return_value=""), self.assertRaisesRegex(RuntimeError, "check the Apple ID"):
            self.sign_in(lambda *_: login.ask_code(), legacy)
        legacy.assert_not_called()

    def test_native_context_is_sent_unchanged(self):
        attempt = mock.Mock(return_value="client")
        self.assertEqual(login.open_session(CONTEXT, COOKIES, attempt, variants=login.native_contexts), ("client", CONTEXT))
        attempt.assert_called_once_with(CONTEXT)

    def test_report_has_no_values_or_account_numbers(self):
        with self.assertRaises(login.LoginRejected) as caught:
            login.open_session(CONTEXT, COOKIES, mock.Mock(side_effect=RuntimeError("HTTP 401")), pause=0)
        report = str(caught.exception)
        self.assertNotIn("SECRET", report)
        self.assertNotIn("1234567890", report)
        for text in ("mz_at0-<id>", "host-only", "expired", "plain"):
            self.assertIn(text, report)
