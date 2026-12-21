"""IFC Digital V7.3 - HTTP user creation integration tests."""

import secrets
import unittest
from unittest.mock import patch

from auth import create_session

from sprint342 import server_staging_v73 as v73
from sprint342 import server_staging_v69 as v69
from sprint342 import server_staging_v610_http_test as base


class V73HTTPTests(unittest.TestCase):

    def setUp(self):
        self.fixture = base.HTTPV610Tests(
            "test_01_valid_login"
        )

        self.addCleanup(self.fixture.doCleanups)

        with patch.object(v69, "Handler", v73.Handler):
            self.fixture.setUp()

        self.auth = self.fixture.fixture.auth

        self.email = (
            "v73-create-"
            + secrets.token_hex(12)
            + "@ifc.example"
        )

        self.payload = {
            "email": self.email,
            "display_name": "V7.3 HTTP Test",
        }

        self.assert_target_absent()
        self.addCleanup(self.cleanup_target)

    def cleanup_target(self):
        with self.auth.connect() as conn:
            self.assertEqual(
                conn.execute(
                    "SELECT current_database(), current_user"
                ).fetchone(),
                ("ifc_test", "ifc_test"),
            )

            row = conn.execute(
                "SELECT id FROM ifc_users WHERE email = %s",
                (self.email,),
            ).fetchone()

            if row is None:
                return

            uid = row[0]

            self.assertGreater(uid, 5)
            self.assertNotEqual(uid, self.fixture.uid)

            conn.execute(
                """
                DELETE FROM ifc_access_audit
                WHERE target_user_id = %s
                AND actor_user_id = %s
                AND action = %s
                """,
                (uid, self.fixture.uid, "user.created_v65"),
            )

            conn.execute(
                """
                DELETE FROM ifc_users
                WHERE id = %s AND email = %s
                """,
                (uid, self.email),
            )

    def assert_target_absent(self):
        with self.auth.connect() as conn:
            self.assertEqual(
                conn.execute(
                    "SELECT current_database(), current_user"
                ).fetchone(),
                ("ifc_test", "ifc_test"),
            )

            count = conn.execute(
                """
                SELECT count(*) FROM ifc_users
                WHERE email = %s
                """,
                (self.email,),
            ).fetchone()[0]

            self.assertEqual(count, 0)

    def authorized_token(self):
        with self.auth.connect() as conn:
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

        return self.fixture.login()

    def create_user(self, token=None, payload=None):
        return self.fixture.request(
            "/api/v1/users",
            method="POST",
            token=token,
            payload=(
                self.payload if payload is None else payload
            ),
        )

    def test_01_missing_token(self):
        status, _ = self.create_user()
        self.assertEqual(status, 401)
        self.assert_target_absent()

    def test_02_invalid_token(self):
        status, _ = self.create_user(
            token="invalid-token"
        )
        self.assertEqual(status, 401)
        self.assert_target_absent()

    def test_03_missing_permission(self):
        token = self.fixture.login()
        status, _ = self.create_user(token)
        self.assertEqual(status, 403)
        self.assert_target_absent()

    def test_04_role_and_password_injection(self):
        token = self.authorized_token()

        for extra in (
            {"active": True},
            {"roles": ["admin"]},
            {"password": "forbidden"},
        ):
            with self.subTest(extra=extra):
                status, _ = self.create_user(
                    token,
                    {**self.payload, **extra},
                )
                self.assertEqual(status, 400)
                self.assert_target_absent()

    def test_05_invalid_input(self):
        token = self.authorized_token()

        for payload in (
            {**self.payload, "email": "invalid-address"},
            {**self.payload, "display_name": ""},
        ):
            with self.subTest(payload=payload):
                status, _ = self.create_user(token, payload)
                self.assertEqual(status, 400)
                self.assert_target_absent()

    def test_06_inactive_creation_and_audit(self):
        token = self.authorized_token()

        status, body = self.create_user(
            token,
            {
                "email": self.email.upper(),
                "display_name": "  V7.3 HTTP Test  ",
            },
        )

        self.assertEqual(status, 201)

        user = body["user"]
        uid = user["id"]

        self.assertEqual(user["email"], self.email)
        self.assertFalse(user["active"])
        self.assertEqual(user["roles"], [])
        self.assertNotIn("password_hash", user)

        with self.auth.connect() as conn:
            row = conn.execute(
                """
                SELECT email, display_name, password_hash,
                       account_type, active, session_version
                FROM ifc_users
                WHERE id = %s
                """,
                (uid,),
            ).fetchone()

            self.assertEqual(row, (
                self.email,
                "V7.3 HTTP Test",
                None,
                "internal",
                False,
                0,
            ))

            for table in (
                "ifc_user_roles",
                "ifc_user_permissions",
            ):
                count = conn.execute(
                    f"SELECT count(*) FROM {table} "
                    "WHERE user_id = %s",
                    (uid,),
                ).fetchone()[0]

                self.assertEqual(count, 0)

            audit_count = conn.execute(
                """
                SELECT count(*) FROM ifc_access_audit
                WHERE target_user_id = %s
                AND actor_user_id = %s
                AND action = %s
                """,
                (uid, self.fixture.uid, "user.created_v65"),
            ).fetchone()[0]

            self.assertEqual(audit_count, 1)

        status, body = self.fixture.request(
            "/api/v1/users", token=token
        )

        self.assertEqual(status, 200)
        self.assertTrue(
            any(row["id"] == uid for row in body["users"])
        )

        status, _ = self.fixture.request(
            "/api/v1/auth/login",
            method="POST",
            payload={
                "email": self.email,
                "password": "unused-test-password",
            },
        )

        self.assertEqual(status, 401)

    def test_07_duplicate_email(self):
        token = self.authorized_token()

        status, body = self.create_user(token)
        self.assertEqual(status, 201)

        uid = body["user"]["id"]

        status, _ = self.create_user(
            token,
            {**self.payload, "email": self.email.upper()},
        )

        self.assertEqual(status, 409)

        with self.auth.connect() as conn:
            count = conn.execute(
                """
                SELECT count(*) FROM ifc_users
                WHERE lower(email) = lower(%s)
                """,
                (self.email,),
            ).fetchone()[0]

            self.assertEqual(count, 1)

            audit = conn.execute(
                """
                SELECT count(*) FROM ifc_access_audit
                WHERE target_user_id = %s
                AND action = %s
                """,
                (uid, "user.created_v65"),
            ).fetchone()[0]

            self.assertEqual(audit, 1)

    def test_08_revoked_session(self):
        token = self.authorized_token()

        status, _ = self.fixture.request(
            "/api/v1/auth/logout",
            method="POST",
            token=token,
        )

        self.assertEqual(status, 200)

        status, _ = self.create_user(token)
        self.assertEqual(status, 401)
        self.assert_target_absent()

    def test_09_legacy_session_rejected(self):
        self.authorized_token()

        legacy_token = create_session(
            self.fixture.uid,
            self.fixture.secret,
        )

        status, _ = self.create_user(legacy_token)
        self.assertEqual(status, 401)
        self.assert_target_absent()


if __name__ == "__main__":
    unittest.main()
