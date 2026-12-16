"""IFC Digital V6.7 - Rollback-Integrationstest.
Nur lokale Testdatenbank mit fiktiven Benutzern.
"""

import secrets
import unittest
from unittest.mock import patch

from auth import create_session
from sprint342.auth_service_v5 import AuthenticationServiceV5
from sprint342.user_management_deactivate_v67 import (
    UserManagementDeactivateV67,
)


class FailingAuditCursor:
    def __init__(self, cursor):
        self.cursor = cursor

    def __enter__(self):
        self.cursor.__enter__()
        return self

    def __exit__(self, *args):
        return self.cursor.__exit__(*args)

    def __getattr__(self, name):
        return getattr(self.cursor, name)

    def execute(self, query, params=None):
        normalized = " ".join(query.upper().split())
        if "INSERT INTO IFC_ACCESS_AUDIT" in normalized:
            raise RuntimeError("Simulated audit failure")
        return self.cursor.execute(query, params)


class FailingAuditConnection:
    def __init__(self, connection):
        self.connection = connection

    def __enter__(self):
        self.connection.__enter__()
        return self

    def __exit__(self, *args):
        return self.connection.__exit__(*args)

    def cursor(self):
        return FailingAuditCursor(self.connection.cursor())


class V67RollbackTests(unittest.TestCase):

    def setUp(self):
        secret = secrets.token_bytes(32)
        self.auth = AuthenticationServiceV5(
            database_url=(
                "postgresql://ifc_test@127.0.0.1:55432/ifc_test"
            ),
            session_secret=secret,
        )
        self.service = UserManagementDeactivateV67(
            self.auth
        )
        self.admin = create_session(1, secret)
        self.email = (
            "v67-rollback-" + secrets.token_hex(12)
            + "@ifc.example"
        )

        with self.auth.connect() as conn:
            db_name = conn.execute(
                "SELECT current_database()"
            ).fetchone()[0]
            self.assertEqual(db_name, "ifc_test")

            self.uid = conn.execute(
                """
                INSERT INTO ifc_users
                (email, display_name, password_hash,
                 account_type, active)
                VALUES (%s, %s, NULL, 'internal', TRUE)
                RETURNING id
                """,
                (self.email, "V6.7 Rollback Test"),
            ).fetchone()[0]

        self.user_token = create_session(
            self.uid, secret
        )

    def tearDown(self):
        with self.auth.connect() as conn:
            conn.execute(
                """
                DELETE FROM ifc_access_audit
                WHERE target_user_id = %s
                  AND action = 'user.deactivated_v67'
                """,
                (self.uid,),
            )
            conn.execute(
                """
                DELETE FROM ifc_users
                WHERE id = %s AND email = %s
                """,
                (self.uid, self.email),
            )

    def test_audit_failure_rolls_back_deactivation(self):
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
                """
                SELECT active FROM ifc_users
                WHERE id = %s AND email = %s
                """,
                (self.uid, self.email),
            ).fetchone()

            audit_count = conn.execute(
                """
                SELECT count(*) FROM ifc_access_audit
                WHERE target_user_id = %s
                  AND action = 'user.deactivated_v67'
                """,
                (self.uid,),
            ).fetchone()[0]

        self.assertEqual(row, (True,))
        self.assertEqual(audit_count, 0)
        self.assertIsNotNone(
            self.auth.authenticate(self.user_token)
        )


if __name__ == "__main__":
    unittest.main()
