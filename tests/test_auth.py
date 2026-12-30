import json
import threading
import unittest
import urllib.error
import urllib.request
from http.cookiejar import CookieJar
from http.server import ThreadingHTTPServer
from unittest.mock import patch

from server import RequestHandler, credentials_match


class AuthenticationTests(unittest.TestCase):
    def test_credentials_are_checked_without_unicode_errors(self):
        self.assertTrue(credentials_match("alga", "alga5y6y7"))
        self.assertFalse(credentials_match("alga", "wrong"))
        self.assertFalse(credentials_match("álga", "wrong"))

    def test_dashboard_and_api_require_a_login_session(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), RequestHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)

        base_url = "http://127.0.0.1:%d" % server.server_address[1]
        opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(CookieJar())
        )

        def request(path, data=None):
            body = json.dumps(data).encode("utf-8") if data is not None else None
            request_object = urllib.request.Request(
                base_url + path,
                data=body,
                headers={"Content-Type": "application/json"} if body else {},
            )
            try:
                return opener.open(request_object, timeout=3)
            except urllib.error.HTTPError as error:
                error.read()
                error.close()
                return error

        self.assertEqual(request("/").geturl(), base_url + "/login")
        self.assertEqual(request("/api/devices").code, 401)
        self.assertEqual(
            request("/api/settings", {"poll_interval_seconds": 5}).code,
            401,
        )
        login_page = request("/login").read().decode("utf-8")
        self.assertIn("/css/login.css", login_page)
        self.assertIn("/js/login.js", login_page)
        self.assertIn("/assets/favicon.svg", login_page)
        self.assertEqual(request("/css/login.css").code, 200)
        self.assertEqual(request("/js/login.js").code, 200)
        logo = request("/assets/altech-logo.png")
        self.assertEqual(logo.headers["Content-Type"], "image/png")
        self.assertTrue(logo.read().startswith(b"\x89PNG"))
        favicon = request("/assets/favicon.svg")
        self.assertEqual(favicon.headers["Content-Type"], "image/svg+xml")
        self.assertTrue(favicon.read().startswith(b"<svg"))
        self.assertEqual(
            request("/api/login", {"username": "alga", "password": "wrong"}).code,
            401,
        )

        login_response = request(
            "/api/login",
            {"username": "alga", "password": "alga5y6y7"},
        )
        self.assertEqual(login_response.code, 200)
        self.assertIn("HttpOnly", login_response.headers["Set-Cookie"])
        with patch("server.monitor.set_poll_interval_seconds", return_value=5) as set_interval:
            settings_response = request("/api/settings", {"poll_interval_seconds": 5})
            self.assertEqual(settings_response.code, 200)
            self.assertEqual(
                json.loads(settings_response.read()),
                {"poll_interval_seconds": 5},
            )
            set_interval.assert_called_once_with(5)
        dashboard = request("/").read().decode("utf-8")
        self.assertIn("/css/styles.css", dashboard)
        self.assertIn("/js/app.js", dashboard)
        self.assertIn("/assets/favicon.svg", dashboard)
        self.assertEqual(request("/css/styles.css").code, 200)
        self.assertEqual(request("/js/app.js").code, 200)
        self.assertEqual(request("/api/devices").code, 200)
        self.assertEqual(request("/api/logout", {}).code, 200)
        self.assertEqual(request("/api/devices").code, 401)


if __name__ == "__main__":
    unittest.main()
