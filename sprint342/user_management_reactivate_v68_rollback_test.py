"""IFC Digital V6.8 - Reaktivierung Rollback.
Nur lokale Testdatenbank mit fiktiven Benutzern.
"""

import secrets
import unittest
from unittest.mock import patch

from auth import hash_password
from sprint342.auth_service_v68 import AuthenticationServiceV68
from sprint342.session_tokens_v68 import create_session_v68
from sprint342.user_management_reactivate_v68 import (
    UserManagementReactivateV68,
)
from sprint342.user_management_deactivate_v68_rollback_test import (
    FailingAuditConnection,
)


class V68ReactivationRollbackTests(unittest.TestCase):

    def setUp(self):
        secret = secrets.token_bytes(32)
        self.auth = AuthenticationServiceV68(
            database_url=(
                "postgresql://ifc_test@127.0.0.1:55432/ifc_test"
            ),
            session_secret=secret,
        )
        self.service = UserManagementReactivateV68(
            self.auth
        )
        self.email = (
            "v68-reactivate-rollback-"
            + secrets.token_hex(12)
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
                """
                INSERT INTO ifc_users
                (email, display_name, password_hash,
                 account_type, active, session_version)
                VALUES (%s, %s, %s, 'internal', FALSE, 1)
                RETURNING id
                """,
                (
                    self.email,
                    "V6.8 Rollback Test",
                    hash_password(secrets.token_urlsafe(24)),
                ),
            ).fetchone()[0]

        self.admin = create_session_v68(
            1, secret, admin_version[0]
        )

    def tearDown(self):
        if hasattr(self, "uid"):
            with self.auth.connect() as conn:
                conn.execute(
                    """DELETE FROM ifc_access_audit
                       WHERE target_user_id = %s""",
                    (self.uid,),
                )
                conn.execute(
                    """DELETE FROM ifc_users
                       WHERE id = %s AND email = %s""",
                    (self.uid, self.email),
                )

    def test_audit_failure_rolls_back_reactivation(self):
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
                self.service.reactivate_internal_user(
                    self.admin, self.uid
                )

        with original_connect() as conn:
            row = conn.execute(
                """SELECT active, session_version
                   FROM ifc_users
                   WHERE id = %s""",
                (self.uid,),
            ).fetchone()

            count = conn.execute(
                """SELECT count(*)
                   FROM ifc_access_audit
                   WHERE target_user_id = %s
                     AND action = 'user.reactivated_v68'""",
                (self.uid,),
            ).fetchone()[0]

        self.assertEqual(row, (False, 1))
        self.assertEqual(count, 0)


if __name__ == "__main__":
    unittest.main()
