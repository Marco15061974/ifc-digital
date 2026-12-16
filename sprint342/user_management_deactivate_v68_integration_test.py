"""IFC Digital V6.8 - Deaktivierung und Sitzungen.
Ausschliesslich lokale PostgreSQL-Testdatenbank.
"""

import secrets
import unittest

from auth import hash_password
from auth_service import AuthenticationError
from sprint342.auth_service_v68 import AuthenticationServiceV68
from sprint342.session_tokens_v68 import create_session_v68
from sprint342.user_management_service import UserManagementForbidden
from sprint342.user_management_deactivate_v68 import (
    UserManagementDeactivateV68,
)


class V68DeactivationTests(unittest.TestCase):

    def setUp(self):
        secret = secrets.token_bytes(32)
        self.auth = AuthenticationServiceV68(
            database_url=(
                "postgresql://ifc_test@127.0.0.1:55432/ifc_test"
            ),
            session_secret=secret,
        )
        self.service = UserManagementDeactivateV68(self.auth)
        self.email = (
            "v68-deactivate-" + secrets.token_hex(12)
            + "@ifc.example"
        )
        self.password = secrets.token_urlsafe(24)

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
                   VALUES (%s, %s, %s, 'internal', TRUE)
                   RETURNING id""",
                (
                    self.email,
                    "V6.8 Testkonto",
                    hash_password(self.password),
                ),
            ).fetchone()[0]

        self.admin = create_session_v68(
            1, secret, admin_version[0]
        )
        self.assertIsNotNone(
            self.auth.authenticate(self.admin)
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

    def user_status(self):
        with self.auth.connect() as conn:
            return conn.execute(
                """SELECT active, session_version
                   FROM ifc_users WHERE id = %s""",
                (self.uid,),
            ).fetchone()

    def test_01_deactivation_invalidates_old_session(self):
        old_token = self.auth.login(
            self.email, self.password
        )["token"]

        self.assertIsNotNone(
            self.auth.authenticate(old_token)
        )

        result = self.service.deactivate_internal_user(
            self.admin, self.uid
        )

        self.assertEqual(result["active"], False)
        self.assertEqual(result["session_version"], 1)
        self.assertEqual(self.user_status(), (False, 1))
        self.assertIsNone(
            self.auth.authenticate(old_token)
        )

        with self.auth.connect() as conn:
            audit_count = conn.execute(
                """SELECT count(*) FROM ifc_access_audit
                   WHERE target_user_id = %s
                   AND actor_user_id = 1
                   AND action = 'user.deactivated_v68'""",
                (self.uid,),
            ).fetchone()[0]

        self.assertEqual(audit_count, 1)

    def test_02_old_token_blocked_after_reactivation(self):
        old_token = self.auth.login(
            self.email, self.password
        )["token"]

        self.service.deactivate_internal_user(
            self.admin, self.uid
        )

        with self.assertRaises(AuthenticationError):
            self.auth.login(self.email, self.password)

        # Nur Testsimulation, noch kein V6.8-Aktivierungsdienst.
        with self.auth.connect() as conn:
            conn.execute(
                """UPDATE ifc_users
                   SET active = TRUE
                   WHERE id = %s""",
                (self.uid,),
            )

        self.assertIsNone(
            self.auth.authenticate(old_token)
        )

        new_token = self.auth.login(
            self.email, self.password
        )["token"]

        self.assertIsNotNone(
            self.auth.authenticate(new_token)
        )
        self.assertEqual(self.user_status(), (True, 1))

    def test_03_unauthorized_and_self_denied(self):
        user_token = self.auth.login(
            self.email, self.password
        )["token"]

        with self.assertRaises(UserManagementForbidden):
            self.service.deactivate_internal_user(
                user_token, self.uid
            )

        with self.assertRaises(UserManagementForbidden):
            self.service.deactivate_internal_user(
                self.admin, 1
            )

        self.assertEqual(self.user_status(), (True, 0))


if __name__ == "__main__":
    unittest.main()
