"""V7.6 HTTP contract tests with isolated authentication/service doubles.

No database access. Real HTTP parsing, routing and JSON responses.
Database and browser integration will be added before enabling the V7.6 UI.
"""

import json
import threading
import unittest
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from unittest.mock import MagicMock, patch

import psycopg

from sprint342 import server_staging_v76 as v76


class V76RenameHTTPTests(unittest.TestCase):

    def setUp(self):
        self.auth = MagicMock()
        self.auth.authenticate.return_value = {"id": 1}
        self.auth.has_permission.return_value = True
        self.enterContext(patch.object(
            v76.v69, "authentication_service", return_value=self.auth,
        ))
        self.factory = self.enterContext(patch.object(
            v76, "UserManagementWriteV66",
        ))
        self.service = self.factory.return_value
        self.service.rename_internal_user.return_value = {
            "id": 42, "email": "monteur-v76@ifc.example",
            "display_name": "Test Monteur Neu", "active": False,
        }
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), v76.Handler)
        self.httpd.daemon_threads = True
        self.thread = threading.Thread(target=self.httpd.serve_forever,
                                       daemon=True)
        self.thread.start()
        self.addCleanup(self.stop_server)
        self.payload = {"user_id": 42, "display_name": "Test Monteur Neu"}

    def stop_server(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)

    def request(self, payload=None, token="fictional-v76-session",
                raw=None, path=v76.RENAME_PATH):
        conn = HTTPConnection("127.0.0.1", self.httpd.server_port, timeout=5)
        headers = {"Content-Type": "application/json"}
        if token is not None:
            headers["Authorization"] = "Bearer " + token
        body = raw if raw is not None else json.dumps(
            self.payload if payload is None else payload).encode()
        try:
            conn.request("POST", path, body=body, headers=headers)
            response = conn.getresponse()
            return response.status, json.loads(response.read())
        finally:
            conn.close()

    def test_01_missing_session(self):
        status, _ = self.request(token=None)
        self.assertEqual(status, 401)
        self.factory.assert_not_called()

    def test_02_invalid_session(self):
        self.auth.authenticate.return_value = None
        status, _ = self.request()
        self.assertEqual(status, 401)
        self.auth.has_permission.assert_not_called()
        self.factory.assert_not_called()

    def test_03_missing_permission_before_body_parsing(self):
        self.auth.has_permission.return_value = False
        status, _ = self.request(raw=b"broken-json")
        self.assertEqual(status, 403)
        self.auth.has_permission.assert_called_once_with(1, "users.manage")
        self.factory.assert_not_called()

    def test_04_unknown_or_missing_fields(self):
        for payload in ({}, {"user_id": 42}, {"display_name": "Test"},
                        {**self.payload, "active": True},
                        {**self.payload, "roles": ["admin"]},
                        {**self.payload, "password": "fictional"},
                        {**self.payload, "email": "other@ifc.example"}):
            with self.subTest(payload=payload):
                status, _ = self.request(payload=payload)
                self.assertEqual(status, 400)
        self.factory.assert_not_called()

    def test_05_malformed_json_or_non_object(self):
        for body in (b"{broken", b"[]", b"null", b'"text"'):
            with self.subTest(body=body):
                status, _ = self.request(raw=body)
                self.assertEqual(status, 400)
        self.factory.assert_not_called()

    def test_06_success_and_response_whitelist(self):
        self.service.rename_internal_user.return_value["password_hash"] = "hidden"
        status, data = self.request()
        self.assertEqual(status, 200)
        self.assertEqual(data, {"status": "ok", "user": {
            "id": 42, "email": "monteur-v76@ifc.example",
            "display_name": "Test Monteur Neu", "active": False,
        }})
        self.factory.assert_called_once_with(self.auth)
        self.service.rename_internal_user.assert_called_once_with(
            "fictional-v76-session", 42, "Test Monteur Neu")

    def test_07_validation_error(self):
        self.service.rename_internal_user.side_effect = v76.UserManagementUpdateError()
        status, _ = self.request()
        self.assertEqual(status, 400)

    def test_08_internal_user_not_found(self):
        self.service.rename_internal_user.side_effect = v76.UserManagementNotFound()
        status, data = self.request()
        self.assertEqual(status, 404)
        self.assertEqual(data["message"], "User not found")

    def test_09_session_rejected_by_service(self):
        self.service.rename_internal_user.side_effect = v76.UserManagementForbidden(
            "Invalid session")
        status, _ = self.request()
        self.assertEqual(status, 401)

    def test_10_permission_rejected_by_service(self):
        self.service.rename_internal_user.side_effect = v76.UserManagementForbidden(
            "Access denied")
        status, _ = self.request()
        self.assertEqual(status, 403)

    def test_11_service_failure_is_generic(self):
        for error in (psycopg.OperationalError("private detail"),
                      RuntimeError("private detail"), ValueError("private detail")):
            with self.subTest(error=type(error).__name__):
                self.service.rename_internal_user.side_effect = error
                status, data = self.request()
                self.assertEqual(status, 503)
                self.assertNotIn("private detail", json.dumps(data))

    def test_12_other_post_routes_are_preserved(self):
        with patch.object(v76.v73.Handler, "do_POST") as inherited:
            with patch.object(v76.v73.Handler, "send_json", create=True):
                handler = object.__new__(v76.Handler)
                for path in ("/api/v1/users", "/api/v1/auth/login",
                             "/api/v1/auth/logout", "/unknown"):
                    handler.path = path
                    handler.do_POST()
                self.assertEqual(inherited.call_count, 4)


if __name__ == "__main__":
    unittest.main()
