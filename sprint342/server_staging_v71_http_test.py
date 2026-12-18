"""IFC Digital V7.1.2 - Local HTTP user API tests."""

import unittest
from unittest.mock import patch

from sprint342 import server_staging_v71 as v71
from sprint342 import server_staging_v69 as v69
from sprint342 import server_staging_v610_http_test as base


class V71HTTPTests(unittest.TestCase):

    def setUp(self):
        self.fixture = base.HTTPV610Tests(
            "test_01_valid_login"
        )

        self.addCleanup(self.fixture.doCleanups)

        with patch.object(v69, "Handler", v71.Handler):
            self.fixture.setUp()

    def test_01_missing_token(self):
        status, body = self.fixture.request(
            "/api/v1/users"
        )
        self.assertEqual(status, 401)
        self.assertNotIn("users", body)

    def test_02_invalid_token(self):
        status, body = self.fixture.request(
            "/api/v1/users",
            token="invalid-token"
        )
        self.assertEqual(status, 401)
        self.assertNotIn("users", body)

    def test_03_missing_permission(self):
        token = self.fixture.login()

        status, body = self.fixture.request(
            "/api/v1/users", token=token
        )
        self.assertEqual(status, 403)
        self.assertNotIn("users", body)

    def test_04_authorized_access(self):
        with self.fixture.fixture.auth.connect() as conn:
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
                WHERE code = 'users.manage'
                """,
                (self.fixture.uid,),
            )
            self.assertEqual(result.rowcount, 1)

        token = self.fixture.login()

        status, body = self.fixture.request(
            "/api/v1/users", token=token
        )

        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "ok")

        users = body["users"]
        self.assertIsInstance(users, list)

        self.assertIn(
            self.fixture.uid,
            [user["id"] for user in users]
        )

        for user in users:
            self.assertEqual(set(user), {
                "id", "email", "display_name",
                "account_type", "active", "roles"
            })

        status, _ = self.fixture.request(
            "/api/v1/auth/logout",
            method="POST",
            token=token
        )
        self.assertEqual(status, 200)

        status, body = self.fixture.request(
            "/api/v1/users", token=token
        )
        self.assertEqual(status, 401)
        self.assertNotIn("users", body)


if __name__ == "__main__":
    unittest.main()
