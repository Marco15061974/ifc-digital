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


    def prepare_project(self, role="editor",
                        permission="projects.read",
                        grant=True, expired=False):

        self.project_id = "PRJ-V610-" + self.email.split("@")[0]

        with self.fixture.auth.connect() as conn:
            identity = conn.execute(
                "SELECT current_database(), current_user"
            ).fetchone()

            self.assertEqual(identity, ("ifc_test", "ifc_test"))

            if grant:
                result = conn.execute(
                    """
                    INSERT INTO ifc_user_permissions
                        (user_id, permission_id, allowed)
                    SELECT %s, id, TRUE
                    FROM ifc_permissions
                    WHERE code = %s
                    """,
                    (self.uid, permission),
                )
                self.assertEqual(result.rowcount, 1)

            conn.execute(
                """
                INSERT INTO ifc_project_access
                    (user_id, project_id, access_role,
                     granted_at, expires_at)
                VALUES (
                    %s, %s, %s,
                    NOW() - INTERVAL '2 days',
                    CASE WHEN %s
                        THEN NOW() - INTERVAL '1 day'
                        ELSE NULL
                    END
                )
                """,
                (self.uid, self.project_id, role, expired),
            )

    def project_request(self, token,
                        permission="projects.read",
                        project_id=None):

        from urllib.parse import urlencode

        query = urlencode({
            "project_id": project_id or self.project_id,
            "permission": permission,
        })

        return self.request(
            "/api/v1/project-permissions/check?" + query,
            token=token,
        )

    def test_08_project_allowed(self):
        self.prepare_project()
        status, body = self.project_request(self.login())
        self.assertEqual(status, 200)
        self.assertTrue(body["allowed"])
        self.assertEqual(body["project_id"], self.project_id)
        self.assertEqual(body["permission"], "projects.read")

    def test_09_foreign_project_denied(self):
        self.prepare_project()
        token = self.login()

        status, _ = self.project_request(token)
        self.assertEqual(status, 200)

        status, _ = self.project_request(
            token, project_id=self.project_id + "-OTHER"
        )
        self.assertEqual(status, 403)

    def test_10_missing_permission(self):
        self.prepare_project(grant=False)
        status, _ = self.project_request(self.login())
        self.assertEqual(status, 403)

    def test_11_project_role_restriction(self):
        self.prepare_project(
            role="viewer",
            permission="measurements.write",
        )
        status, _ = self.project_request(
            self.login(), permission="measurements.write"
        )
        self.assertEqual(status, 403)

    def test_12_revoked_project_access(self):
        self.prepare_project()
        token = self.login()

        status, _ = self.project_request(token)
        self.assertEqual(status, 200)

        with self.fixture.auth.connect() as conn:
            result = conn.execute(
                """
                UPDATE ifc_project_access
                SET revoked_at = NOW()
                WHERE user_id = %s AND project_id = %s
                """,
                (self.uid, self.project_id),
            )
            self.assertEqual(result.rowcount, 1)

        status, _ = self.project_request(token)
        self.assertEqual(status, 403)

    def test_13_expired_project_access(self):
        self.prepare_project(expired=True)
        status, _ = self.project_request(self.login())
        self.assertEqual(status, 403)

    def test_14_external_finance_denied(self):
        self.prepare_project(
            role="manager",
            permission="finance.read",
        )

        token = self.login()
        status, _ = self.project_request(
            token, permission="finance.read"
        )
        self.assertEqual(status, 200)

        with self.fixture.auth.connect() as conn:
            result = conn.execute(
                """
                UPDATE ifc_users
                SET account_type = 'external'
                WHERE id = %s AND email = %s
                """,
                (self.uid, self.email),
            )
            self.assertEqual(result.rowcount, 1)

        token = self.login()
        status, _ = self.project_request(
            token, permission="finance.read"
        )
        self.assertEqual(status, 403)


    def test_15_user_lifecycle(self):
        from sprint342 import (
            user_management_reactivate_v68_integration_test
            as lifecycle
        )
        from sprint342.session_tokens_v68 import create_session_v68

        auth = self.fixture.auth
        deactivate = lifecycle.UserManagementDeactivateV68(auth)
        reactivate = lifecycle.UserManagementReactivateV68(auth)

        with auth.connect() as conn:
            identity = conn.execute(
                "SELECT current_database(), current_user"
            ).fetchone()
            self.assertEqual(identity, ("ifc_test", "ifc_test"))

            admin_version = conn.execute(
                """
                SELECT session_version FROM ifc_users
                WHERE id = 1 AND active = TRUE
                """
            ).fetchone()[0]

        admin_token = create_session_v68(
            1, self.secret, admin_version
        )

        def cleanup_audit():
            with auth.connect() as conn:
                conn.execute(
                    """
                    DELETE FROM ifc_access_audit
                    WHERE target_user_id = %s
                    """,
                    (self.uid,),
                )

        self.addCleanup(cleanup_audit)

        self.prepare_project()

        old_token = self.login()

        status, _ = self.request(
            "/api/v1/auth/me", token=old_token
        )
        self.assertEqual(status, 200)

        status, _ = self.project_request(old_token)
        self.assertEqual(status, 200)

        deactivate.deactivate_internal_user(
            admin_token, self.uid
        )

        status, _ = self.request(
            "/api/v1/auth/me", token=old_token
        )
        self.assertEqual(status, 401)

        status, _ = self.project_request(old_token)
        self.assertEqual(status, 401)

        status, body = self.request(
            "/api/v1/auth/login",
            method="POST",
            payload={
                "email": self.email,
                "password": self.password,
            },
        )
        self.assertEqual(status, 401)
        self.assertNotIn("token", body)

        result = reactivate.reactivate_internal_user(
            admin_token, self.uid
        )
        self.assertTrue(result["active"])
        self.assertEqual(result["session_version"], 2)

        status, _ = self.request(
            "/api/v1/auth/me", token=old_token
        )
        self.assertEqual(status, 401)

        status, _ = self.project_request(old_token)
        self.assertEqual(status, 401)

        new_token = self.login()
        self.assertNotEqual(old_token, new_token)

        claims = verify_session_v68(
            new_token, self.secret
        )
        self.assertEqual(claims["sv"], 2)

        status, body = self.request(
            "/api/v1/auth/me", token=new_token
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["user"]["id"], self.uid)

        status, _ = self.project_request(new_token)
        self.assertEqual(status, 200)

        with auth.connect() as conn:
            count = conn.execute(
                """
                SELECT COUNT(*) FROM ifc_access_audit
                WHERE target_user_id = %s
                AND action IN (
                    'user.deactivated_v68',
                    'user.reactivated_v68'
                )
                """,
                (self.uid,),
            ).fetchone()[0]

        self.assertEqual(count, 2)


    def test_16_legacy_measurements_get(self):
        token = self.login()
        status, body = self.request(
            "/api/v1/measurements", token=token
        )
        self.assertEqual(status, 403)
        self.assertEqual(
            body["message"], "Measurements unavailable"
        )

    def test_17_legacy_measurements_post(self):
        token = self.login()
        status, body = self.request(
            "/api/v1/measurements",
            method="POST",
            token=token,
            payload={},
        )
        self.assertEqual(status, 403)
        self.assertEqual(
            body["message"], "Measurements unavailable"
        )

    def test_18_subcontractors_missing_token(self):
        status, body = self.request(
            "/api/v1/subcontractors"
        )
        self.assertEqual(status, 401)
        self.assertNotIn("subcontractors", body)

    def test_19_subcontractors_read_denied(self):
        token = self.login()
        status, body = self.request(
            "/api/v1/subcontractors", token=token
        )
        self.assertEqual(status, 403)
        self.assertNotIn("subcontractors", body)

    def test_20_subcontractors_write_denied(self):
        token = self.login()
        status, body = self.request(
            "/api/v1/subcontractors",
            method="POST",
            token=token,
            payload={
                "company_name": "IFC Security Test",
                "contact_name": "Test",
                "contact_email": "security@ifc.example",
            },
        )
        self.assertEqual(status, 403)
        self.assertNotIn("subcontractor", body)

    def test_21_legacy_api_key_rejected(self):
        import secrets

        fake_key = secrets.token_hex(32)

        with patch.object(
            v69.server, "API_TOKEN", fake_key
        ):
            self.assertFalse(v69.server.LEGACY_ENABLED)

            for method in ("GET", "POST"):
                with self.subTest(method=method):
                    status, body = self.request(
                        "/api/v1/subcontractors",
                        method=method,
                        token=fake_key,
                        payload={} if method == "POST" else None,
                    )
                    self.assertEqual(status, 401)

    def test_22_subcontractors_read_allowed(self):
        auth = self.fixture.auth

        self.assertEqual(
            v69.server.DATABASE_URL,
            "postgresql://ifc_test@127.0.0.1:55432/ifc_test"
        )

        with auth.connect() as conn:
            identity = conn.execute(
                "SELECT current_database(), current_user"
            ).fetchone()

            self.assertEqual(
                identity, ("ifc_test", "ifc_test")
            )

            result = conn.execute(
                """
                INSERT INTO ifc_user_permissions
                    (user_id, permission_id, allowed)
                SELECT %s, id, TRUE
                FROM ifc_permissions
                WHERE code = 'subcontractors.manage'
                ON CONFLICT (user_id, permission_id)
                DO UPDATE SET allowed = TRUE
                """,
                (self.uid,),
            )
            self.assertEqual(result.rowcount, 1)

        token = self.login()

        status, body = self.request(
            "/api/v1/subcontractors", token=token
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "ok")
        self.assertIsInstance(body["subcontractors"], list)


if __name__ == "__main__":
    unittest.main()
