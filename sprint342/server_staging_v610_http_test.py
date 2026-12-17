"""IFC Digital V6.10.1 - Local HTTP integration tests."""

import json
import os
import threading
import unittest

from http.server import ThreadingHTTPServer
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from sprint342 import server_staging_v69 as v69
from sprint342 import auth_service_v68_integration_test as fixtures
from sprint342.session_tokens_v68 import verify_session_v68


class HTTPV610Tests(unittest.TestCase):

    def setUp(self):
        self.fixture = fixtures.V68IntegrationTests(
            "test_01_versioned_login"
        )
        self.addCleanup(self.fixture.tearDown)
        self.fixture.setUp()

        self.secret = self.fixture.secret
        self.email = self.fixture.email
        self.password = self.fixture.password
        self.uid = self.fixture.uid


        self.start_patch(patch.dict(os.environ, {
            "IFC_SESSION_SECRET_HEX": self.secret.hex(),
            "IFC_V69_LOCAL_TEST_ONLY": "1",
        }))

        self.start_patch(patch.object(
            v69.server,
            "DATABASE_URL",
            "postgresql://ifc_test@127.0.0.1:55432/ifc_test",
        ))

        self.start_patch(patch.object(
            v69.server, "LEGACY_ENABLED", False
        ))

        self.start_patch(patch.object(
            v69.server,
            "authentication_service",
            v69.authentication_service,
        ))

        v69.configure_authentication()

        self.httpd = ThreadingHTTPServer(
            ("127.0.0.1", 0), v69.Handler
        )
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]

        self.thread = threading.Thread(
            target=self.httpd.serve_forever,
            daemon=True,
        )
        self.thread.start()
        self.addCleanup(self.stop_server)

    def start_patch(self, patcher):
        result = patcher.start()
        self.addCleanup(patcher.stop)
        return result

    def stop_server(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)

    def request(self, path, method="GET",
                payload=None, token=None):

        headers = {"Accept": "application/json"}
        data = None

        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"

        if token is not None:
            headers["Authorization"] = "Bearer " + token

        request = Request(
            f"http://127.0.0.1:{self.port}{path}",
            data=data,
            headers=headers,
            method=method,
        )

        try:
            with urlopen(request, timeout=5) as response:
                return response.status, json.loads(
                    response.read()
                )
        except HTTPError as error:
            with error:
                return error.code, json.loads(error.read())

    def login(self):
        status, body = self.request(
            "/api/v1/auth/login",
            method="POST",
            payload={
                "email": self.email,
                "password": self.password,
            },
        )
        self.assertEqual(status, 200)
        self.assertIn("token", body)
        return body["token"]

    def test_01_valid_login(self):
        token = self.login()
        claims = verify_session_v68(
            token, self.secret
        )
        self.assertEqual(claims["uid"], self.uid)
        self.assertEqual(claims["sv"], 0)

    def test_02_wrong_password(self):
        status, body = self.request(
            "/api/v1/auth/login",
            method="POST",
            payload={
                "email": self.email,
                "password": self.password + "-wrong",
            },
        )
        self.assertEqual(status, 401)
        self.assertNotIn("token", body)

    def test_03_invalid_login_request(self):
        status, body = self.request(
            "/api/v1/auth/login",
            method="POST",
            payload={"email": self.email},
        )
        self.assertEqual(status, 400)

    def test_04_missing_token(self):
        status, body = self.request("/api/v1/auth/me")
        self.assertEqual(status, 401)

    def test_05_authenticated_user(self):
        token = self.login()
        status, body = self.request(
            "/api/v1/auth/me", token=token
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["user"]["id"], self.uid)

    def test_06_modified_token(self):
        token = self.login()
        replacement = "A" if token[0] != "A" else "B"
        modified = replacement + token[1:]

        status, body = self.request(
            "/api/v1/auth/me", token=modified
        )
        self.assertEqual(status, 401)

    def test_07_logout_blocks_old_token(self):
        token = self.login()

        status, body = self.request(
            "/api/v1/auth/logout",
            method="POST",
            token=token,
        )
        self.assertEqual(status, 200)

        status, body = self.request(
            "/api/v1/auth/me", token=token
        )
        self.assertEqual(status, 401)


if __name__ == "__main__":
    unittest.main()
