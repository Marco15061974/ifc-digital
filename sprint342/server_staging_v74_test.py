"""IFC Digital V7.4 - Local server and UI delivery tests."""

import os
import unittest
import threading
import hashlib
import base64

from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from unittest.mock import patch

from sprint342 import server_staging_v74 as v74


class V74LocalServerTests(unittest.TestCase):

    def setUp(self):
        self.enterContext(patch.dict(os.environ, {
            "IFC_V69_LOCAL_TEST_ONLY": "1",
            "PORT": "8080",
        }))

        self.enterContext(patch.object(
            v74.v69.server,
            "DATABASE_URL",
            v74.LOCAL_DATABASE,
        ))

        self.enterContext(patch.object(
            v74.v69.server,
            "LEGACY_ENABLED",
            False,
        ))

        self.enterContext(patch.object(
            v74.v4, "UI_FILE", v74.v4.UI_FILE,
        ))

        self.load_ui = self.enterContext(patch.object(
            v74.v4, "load_ui",
        ))

        self.configure = self.enterContext(patch.object(
            v74.v69, "configure_authentication",
        ))

        self.server = self.enterContext(patch.object(
            v74, "ThreadingHTTPServer",
        ))

        self.conn = (
            self.configure.return_value.connect
            .return_value.__enter__.return_value
        )

        self.conn.execute.return_value.fetchone.return_value = (
            "ifc_test", "ifc_test"
        )

    def test_01_local_mode_required(self):
        os.environ["IFC_V69_LOCAL_TEST_ONLY"] = "0"

        with self.assertRaises(RuntimeError):
            v74.main()

        self.configure.assert_not_called()
        self.server.assert_not_called()

    def test_02_foreign_database_rejected(self):
        with patch.object(
            v74.v69.server,
            "DATABASE_URL",
            "postgresql://test@example.invalid/other",
        ):
            with self.assertRaises(RuntimeError):
                v74.main()

        self.configure.assert_not_called()
        self.server.assert_not_called()

    def test_03_legacy_authentication_rejected(self):
        with patch.object(
            v74.v69.server, "LEGACY_ENABLED", True
        ):
            with self.assertRaises(RuntimeError):
                v74.main()

        self.configure.assert_not_called()
        self.server.assert_not_called()

    def test_04_invalid_ports_rejected(self):
        for port in ("0", "65536", "invalid"):
            with self.subTest(port=port):
                os.environ["PORT"] = port

                with self.assertRaises(
                    (RuntimeError, ValueError)
                ):
                    v74.main()

        self.configure.assert_not_called()
        self.server.assert_not_called()

    def test_05_valid_configuration(self):
        self.assertEqual(
            v74.validate_configuration(), 8080
        )

        self.configure.assert_not_called()

    def test_06_wrong_database_identity(self):
        self.conn.execute.return_value.fetchone.return_value = (
            "other_db", "other_user"
        )

        with self.assertRaises(RuntimeError):
            v74.main()

        self.server.assert_not_called()

    def test_07_local_binding_and_v73_handler(self):
        v74.main()

        self.server.assert_called_once_with(
            ("127.0.0.1", 8080),
            v74.v73.Handler,
        )

        self.assertEqual(v74.v4.UI_FILE, v74.UI_FILE)

        self.server.return_value.__enter__.return_value\
            .serve_forever.assert_called_once_with()


class V74UIHTTPTests(unittest.TestCase):

    def setUp(self):
        self.enterContext(patch.object(
            v74.v4, "UI_FILE", v74.UI_FILE
        ))

        self.httpd = ThreadingHTTPServer(
            ("127.0.0.1", 0),
            v74.v73.Handler,
        )

        self.thread = threading.Thread(
            target=self.httpd.serve_forever,
            daemon=True,
        )

        self.thread.start()
        self.addCleanup(self.stop_server)

    def stop_server(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)

    def request(self, method):
        conn = HTTPConnection(
            "127.0.0.1",
            self.httpd.server_address[1],
            timeout=5,
        )

        try:
            conn.request(method, "/premium")
            response = conn.getresponse()

            headers = {
                k.lower(): v
                for k, v in response.getheaders()
            }

            return response.status, headers, response.read()

        finally:
            conn.close()

    def test_08_premium_get_and_security_headers(self):
        status, headers, body = self.request("GET")

        self.assertEqual(status, 200)
        self.assertEqual(body, v74.UI_FILE.read_bytes())

        self.assertIn(b"createUserForm", body)
        self.assertIn(b"openCreateUser", body)
        self.assertIn(
            b"credentials:privateCodespaceOrigin ?",
            body,
        )
        self.assertIn(b"mode:'same-origin'", body)
        self.assertIn(b"redirect:'error'", body)


        self.assertEqual(headers["cache-control"], "no-store")
        self.assertEqual(headers["x-frame-options"], "DENY")
        self.assertEqual(
            headers["x-content-type-options"], "nosniff"
        )

        script = body.split(
            b"<script>", 1
        )[1].split(b"</script>", 1)[0]

        digest = base64.b64encode(
            hashlib.sha256(script).digest()
        ).decode("ascii")

        csp = headers["content-security-policy"]

        self.assertIn(
            f"script-src 'sha256-{digest}'", csp
        )

        self.assertIn("connect-src 'self'", csp)
        self.assertIn("form-action 'none'", csp)

    def test_09_premium_head(self):
        status, headers, body = self.request("HEAD")

        self.assertEqual(status, 200)
        self.assertEqual(body, b"")

        self.assertEqual(
            int(headers["content-length"]),
            v74.UI_FILE.stat().st_size,
        )


if __name__ == "__main__":
    unittest.main()
