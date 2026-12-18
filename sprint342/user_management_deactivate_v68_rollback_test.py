"""IFC Digital V6.8 - Rollback-Test.
Nur lokale PostgreSQL-Testdatenbank.
"""

import secrets
import unittest
from unittest.mock import patch

from sprint342.auth_service_v68 import AuthenticationServiceV68
from sprint342.session_tokens_v68 import create_session_v68
from sprint342.user_management_deactivate_v68 import (
    UserManagementDeactivateV68,
)


class FailingAuditCursor:
    def __init__(self, cursor):
        self.inner = cursor

    def __enter__(self):
        self.inner.__enter__()
        return self

    def __exit__(self, *args):
        return self.inner.__exit__(*args)

    def __getattr__(self, name):
        return getattr(self.inner, name)

    def execute(self, query, params=None):
        normalized = " ".join(query.upper().split())

        if "INSERT INTO IFC_ACCESS_AUDIT" in normalized:
            raise RuntimeError("Simulated audit failure")

        return self.inner.execute(query, params)


class FailingAuditConnection:
    def __init__(self, connection):
        self.inner = connection

    def __enter__(self):
        self.inner.__enter__()
        return self

    def __exit__(self, *args):
        return self.inner.__exit__(*args)

    def __getattr__(self, name):
        return getattr(self.inner, name)

    def cursor(self):
        return FailingAuditCursor(self.inner.cursor())


class V68RollbackTests(unittest.TestCase):

    def setUp(self):
        secret = secrets.token_bytes(32)
        self.auth = AuthenticationServiceV68(
            database_url=(
                "postgresql://ifc_test@127.0.0.1:55432/ifc_test"
            ),
            session_secret=secret,
        )
        self.service = UserManagementDeactivateV68(
            self.auth
        )
        self.email = (
            "v68-rollback-" + secrets.token_hex(12)
            + "@ifc.example"
        )

        with self.auth.connect() as conn:
            db, user = conn.execute(
                "SELECT current_database(), current_user"
            ).fetchone()

            self.assertEqual(
                (db, user), ("ifc_test", "ifc_test")
            )

            admin_version = conn.execute(
                """SELECT session_version
                   FROM ifc_users
                   WHERE id = 1 AND active = TRUE"""
            ).fetchone()

            self.assertIsNotNone(admin_version)

            self.uid = conn.execute(
                """INSERT INTO ifc_users
                   (email, display_name, password_hash,
                    account_type, active)
                   VALUES (%s, %s, NULL, 'internal', TRUE)
                   RETURNING id""",
                (self.email, "V6.8 Rollback Test"),
            ).fetchone()[0]

        self.admin = create_session_v68(
            1, secret, admin_version[0]
        )
        self.user_token = create_session_v68(
            self.uid, secret, 0
        )

    def tearDown(self):
        if hasattr(self, "uid"):
            with self.auth.connect() as conn:
                conn.execute(
                    """DELETE FROM ifc_access_audit
                       WHERE target_user_id = %s
                       AND action = 'user.deactivated_v68'""",
                    (self.uid,),
                )
                conn.execute(
                    """DELETE FROM ifc_users
                       WHERE id = %s AND email = %s""",
                    (self.uid, self.email),
                )

    def test_audit_failure_rolls_back_everything(self):
        self.assertIsNotNone(
            self.auth.authenticate(self.user_token)
        )

        original_connect = self.auth.connect

        def failing_connect():
            return FailingAuditConnection(
                original_connect()
            )

        with patch.object(
            self.auth, "connect",
            side_effect=failing_connect
        ):
            with self.assertRaisesRegex(
                RuntimeError, "Simulated audit failure"
            ):
                self.service.deactivate_internal_user(
                    self.admin, self.uid
                )

        with original_connect() as conn:
            row = conn.execute(
                """SELECT active, session_version
                   FROM ifc_users
                   WHERE id = %s""",
                (self.uid,),
            ).fetchone()

            audit_count = conn.execute(
                """SELECT count(*)
                   FROM ifc_access_audit
                   WHERE target_user_id = %s
                   AND action = 'user.deactivated_v68'""",
                (self.uid,),
            ).fetchone()[0]

        self.assertEqual(row, (True, 0))
        self.assertEqual(audit_count, 0)

        self.assertIsNotNone(
            self.auth.authenticate(self.user_token)
        )


if __name__ == "__main__":
    unittest.main()
