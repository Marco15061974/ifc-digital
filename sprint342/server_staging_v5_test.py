"""IFC Digital - Staging V5 HTTP security tests.

Sprint 342.
Run only against the isolated GitHub test database.
"""

import os
import sys
import json
import secrets
import threading
import unittest

from pathlib import Path
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from unittest.mock import patch

import psycopg


HERE = Path(__file__).resolve().parent
ROOT = HERE.parent

sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

from auth import create_session
import server_staging_v5 as v5


TEST_DATABASE_URL = (
    "postgresql://ifc_test:ifc_test_only"
    "@127.0.0.1:5432/ifc_session_test"
)


class StagingV5HTTPTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        if os.environ.get("GITHUB_ACTIONS") != "true":
            raise RuntimeError(
                "ABORT: GitHub Actions required"
            )

        if os.environ.get("DATABASE_URL") != TEST_DATABASE_URL:
            raise RuntimeError(
                "ABORT: Isolated test database required"
            )

        if v5.server.DATABASE_URL != TEST_DATABASE_URL:
            raise RuntimeError(
                "ABORT: Wrong server database"
            )

        if v5.server.LEGACY_ENABLED:
            raise RuntimeError(
                "ABORT: Legacy API enabled"
            )

        cls.secret = secrets.token_bytes(32)

        with psycopg.connect(
            TEST_DATABASE_URL,
            connect_timeout=10,
        ) as conn:
            database = conn.execute(
                "SELECT current_database()"
            ).fetchone()[0]

            if database != "ifc_session_test":
                raise RuntimeError(
                    "ABORT: Wrong database"
                )

            table = conn.execute(
                "SELECT to_regclass(%s)",
                ("public.ifc_session_revocations",),
            ).fetchone()[0]

            if table is None:
                raise RuntimeError(
                    "ABORT: Migration 004 missing"
                )

        env_patch = patch.dict(
            os.environ,
            {
                "IFC_SESSION_SECRET_HEX":
                    cls.secret.hex(),
            },
        )

        env_patch.start()
        cls.addClassCleanup(env_patch.stop)

        original = v5.server.authentication_service

        cls.addClassCleanup(
            setattr,
            v5.server,
            "authentication_service",
            original,
        )

        v5.configure_authentication()

        cls.httpd = ThreadingHTTPServer(
            ("127.0.0.1", 0),
            v5.Handler,
        )

        cls.addClassCleanup(
            cls.httpd.server_close
        )

        cls.port = cls.httpd.server_address[1]

        cls.thread = threading.Thread(
            target=cls.httpd.serve_forever,
            daemon=True,
        )

        cls.thread.start()

        cls.addClassCleanup(
            cls.stop_http_server
        )

    @classmethod
    def stop_http_server(cls):
        cls.httpd.shutdown()
        cls.thread.join(timeout=10)

    def setUp(self):
        self.email = (
            "v5-http-"
            + secrets.token_hex(12)
            + "@ifc-digital.test"
        )

        with psycopg.connect(
            TEST_DATABASE_URL,
            connect_timeout=10,
        ) as conn:
            self.user_id = conn.execute(
                """
                INSERT INTO public.ifc_users
                    (email, display_name, active)
                VALUES (%s, %s, TRUE)
                RETURNING id
                """,
                (self.email, "IFC V5 HTTP Test"),
            ).fetchone()[0]

        self.addCleanup(
            self.delete_test_user
        )

        self.token = create_session(
            self.user_id,
            self.secret,
            ttl_seconds=3600,
        )

    def delete_test_user(self):
        with psycopg.connect(
            TEST_DATABASE_URL,
            connect_timeout=10,
        ) as conn:
            conn.execute(
                """
                DELETE FROM public.ifc_users
                WHERE id = %s AND email = %s
                """,
                (self.user_id, self.email),
            )

    def request(
        self,
        method,
        path,
        token=None,
        data=None,
    ):
        headers = {}

        if token is not None:
            headers["Authorization"] = (
                "Bearer " + token
            )

        body = None

        if data is not None:
            body = json.dumps(data).encode("utf-8")
            headers["Content-Type"] = (
                "application/json"
            )

        conn = HTTPConnection(
            "127.0.0.1",
            self.port,
            timeout=10,
        )

        try:
            conn.request(
                method,
                path,
                body=body,
                headers=headers,
            )

            response = conn.getresponse()

            status = response.status
            payload = response.read()

            return status, payload

        finally:
            conn.close()

    def logout(self, token):
        return self.request(
            "POST",
            "/api/v1/auth/logout",
            token,
        )

    def me(self, token=None):
        return self.request(
            "GET",
            "/api/v1/auth/me",
            token,
        )

    def test_01_health_available(self):
        status, _ = self.request(
            "GET", "/health"
        )
        self.assertEqual(status, 200)

    def test_02_valid_session_accepted(self):
        status, body = self.me(self.token)

        self.assertEqual(status, 200)

        data = json.loads(body)

        self.assertEqual(
            data["user"]["id"],
            self.user_id,
        )

    def test_03_missing_token_rejected(self):
        status, _ = self.me()
        self.assertEqual(status, 401)

    def test_04_invalid_token_rejected(self):
        status, _ = self.me("invalid")
        self.assertEqual(status, 401)

    def test_05_logout_successful(self):
        status, body = self.logout(self.token)

        self.assertEqual(status, 200)
        self.assertEqual(
            json.loads(body)["status"],
            "ok",
        )

    def test_06_old_token_rejected(self):
        self.assertEqual(
            self.me(self.token)[0], 200
        )

        self.assertEqual(
            self.logout(self.token)[0], 200
        )

        self.assertEqual(
            self.me(self.token)[0], 401
        )

    def test_07_other_session_unaffected(self):
        other_token = create_session(
            self.user_id,
            self.secret,
            ttl_seconds=3600,
        )

        self.assertEqual(
            self.logout(self.token)[0], 200
        )

        self.assertEqual(
            self.me(other_token)[0], 200
        )

        self.assertEqual(
            self.me(self.token)[0], 401
        )

    def test_08_revocation_persisted(self):
        self.assertEqual(
            self.logout(self.token)[0], 200
        )

        with psycopg.connect(
            TEST_DATABASE_URL,
            connect_timeout=10,
        ) as conn:
            count = conn.execute(
                """
                SELECT COUNT(*)
                FROM public.ifc_session_revocations
                WHERE user_id = %s
                AND expires_at > NOW()
                """,
                (self.user_id,),
            ).fetchone()[0]

        self.assertEqual(count, 1)

    def test_09_invalid_logout_rejected(self):
        self.assertEqual(
            self.logout("invalid")[0], 401
        )

        self.assertEqual(
            self.me(self.token)[0], 200
        )

    def test_10_missing_logout_token(self):
        self.assertEqual(
            self.logout(None)[0], 401
        )

    def test_11_expired_session_rejected(self):
        token = create_session(
            self.user_id,
            self.secret,
            ttl_seconds=60,
            now=1000,
        )

        self.assertEqual(
            self.me(token)[0], 401
        )

    def test_12_wrong_signature_rejected(self):
        token = create_session(
            self.user_id,
            secrets.token_bytes(32),
            ttl_seconds=3600,
        )

        self.assertEqual(
            self.me(token)[0], 401
        )

    def test_13_inactive_user_rejected(self):
        with psycopg.connect(
            TEST_DATABASE_URL,
            connect_timeout=10,
        ) as conn:
            conn.execute(
                """
                UPDATE public.ifc_users
                SET active = FALSE
                WHERE id = %s
                """,
                (self.user_id,),
            )

        self.assertEqual(
            self.me(self.token)[0], 401
        )

    def test_14_protected_routes_after_logout(self):
        self.assertEqual(
            self.logout(self.token)[0], 200
        )

        routes = [
            ("GET", "/api/v1/auth/me"),
            ("GET", "/api/v1/test-project"),
            ("GET", "/api/v1/subcontractors"),
            ("POST", "/api/v1/subcontractors"),
            (
                "GET",
                "/api/v1/project-assignments"
                "?project_id=PRJ-0041",
            ),
            (
                "POST",
                "/api/v1/project-assignments",
            ),
            (
                "POST",
                "/api/v1/project-assignments/revoke",
            ),
            (
                "GET",
                "/api/v1/project-permissions/check"
                "?project_id=PRJ-0041"
                "&permission=projects.read",
            ),
        ]

        for method, path in routes:
            with self.subTest(
                method=method,
                path=path,
            ):
                status, _ = self.request(
                    method,
                    path,
                    self.token,
                    {} if method == "POST" else None,
                )

                self.assertEqual(status, 401)

    def test_15_measurements_read_disabled(self):
        self.assertEqual(
            self.request(
                "GET",
                "/api/v1/measurements",
                self.token,
            )[0],
            403,
        )

    def test_16_measurements_write_disabled(self):
        self.assertEqual(
            self.request(
                "POST",
                "/api/v1/measurements",
                self.token,
                {},
            )[0],
            403,
        )

    def test_17_auth_database_failure(self):
        with patch.object(
            v5.AuthenticationServiceV5,
            "authenticate",
            side_effect=psycopg.OperationalError(
                "Simulated database failure"
            ),
        ):
            self.assertEqual(
                self.me(self.token)[0], 503
            )

    def test_18_logout_database_failure(self):
        with patch.object(
            v5.AuthenticationServiceV5,
            "logout",
            side_effect=psycopg.OperationalError(
                "Simulated database failure"
            ),
        ):
            self.assertEqual(
                self.logout(self.token)[0], 503
            )

    def test_19_legacy_token_forbidden(self):
        with patch.object(
            v5.server,
            "LEGACY_ENABLED",
            True,
        ):
            with self.assertRaises(RuntimeError):
                v5.configure_authentication()


if __name__ == "__main__":
    unittest.main(verbosity=2)
