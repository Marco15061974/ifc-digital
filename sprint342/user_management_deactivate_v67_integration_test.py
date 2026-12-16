"""IFC Digital V6.7 - PostgreSQL Integration.
Nur lokale Testdatenbank mit fiktiven Konten.
"""

import secrets
import unittest

from auth import create_session, hash_password
from auth_service import AuthenticationError
from sprint342.auth_service_v5 import AuthenticationServiceV5
from sprint342.user_management_service import UserManagementForbidden
from sprint342.user_management_deactivate_v67 import (
    UserManagementDeactivateV67,
)


class V67IntegrationTests(unittest.TestCase):

    def setUp(self):
        secret = secrets.token_bytes(32)
        self.auth = AuthenticationServiceV5(
            database_url=(
                "postgresql://ifc_test@127.0.0.1:55432/ifc_test"
            ),
            session_secret=secret,
        )
        self.service = UserManagementDeactivateV67(self.auth)
        self.admin = create_session(1, secret)
        self.installer = create_session(2, secret)

        self.email = (
            "v67-test-" + secrets.token_hex(12)
            + "@ifc.example"
        )
        self.password = secrets.token_urlsafe(24)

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
                VALUES (%s, %s, %s, 'internal', TRUE)
                RETURNING id
                """,
                (
                    self.email,
                    "V6.7 Testkonto",
                    hash_password(self.password),
                ),
            ).fetchone()[0]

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

    def test_01_deactivation_blocks_session(self):
        token = self.auth.login(
            self.email, self.password
        )["token"]

        self.assertIsNotNone(
            self.auth.authenticate(token)
        )

        result = self.service.deactivate_internal_user(
            self.admin, self.uid
        )
        self.assertEqual(
            result, {"id": self.uid, "active": False}
        )

        self.assertIsNone(
            self.auth.authenticate(token)
        )

        with self.assertRaises(AuthenticationError):
            self.auth.login(
                self.email, self.password
            )

        with self.auth.connect() as conn:
            count = conn.execute(
                """
                SELECT count(*) FROM ifc_access_audit
                WHERE target_user_id = %s
                  AND actor_user_id = 1
                  AND action = 'user.deactivated_v67'
                """,
                (self.uid,),
            ).fetchone()[0]

        self.assertEqual(count, 1)

    def test_02_installer_cannot_deactivate(self):
        token = self.auth.login(
            self.email, self.password
        )["token"]

        with self.assertRaises(UserManagementForbidden):
            self.service.deactivate_internal_user(
                self.installer, self.uid
            )

        self.assertIsNotNone(
            self.auth.authenticate(token)
        )


if __name__ == "__main__":
    unittest.main()
